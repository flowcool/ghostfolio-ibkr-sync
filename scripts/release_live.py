"""Publish an authorized release through GitHub and the versioned lab harness."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from promote_release_image import candidate_qualification, same_digest, verify_candidate
from release_image import RC_TAG
from release_labs import (acquire_lease, check_runner_binding, git_text, lab_command, lease_status,
                          owned_lease, release_lease, run_qualification, verify_infra,
                          verify_qualification_evidence)
from release_rehearsal import LABS


def gh_json(*arguments):
    return json.loads(subprocess.check_output(["gh", *arguments], timeout=90))


def verify_product(state):
    plan = state["plan"]
    root = Path(state["product_checkout"])
    origin = "https://github.com/" + plan["repository"] + ".git"
    if (Path(git_text(root, "rev-parse", "--show-toplevel")) != root
            or git_text(root, "remote", "get-url", "origin") != origin
            or git_text(root, "rev-parse", "HEAD") != plan["commit"]
            or git_text(root, "status", "--porcelain")
            or not Path(state["product_python"]).is_file()):
        raise RuntimeError("Product checkout or interpreter differs from the release plan")


def verify_inputs(state):
    verify_product(state)
    verify_infra(Path(state["infra_checkout"]), state["plan"]["infra_commit"], require_evidence_verifier=True)
    missing = [command for command in ("gh", "docker", "cosign") if shutil.which(command) is None]
    if missing:
        raise RuntimeError("Missing release tools: " + ", ".join(missing))


def require_main(plan):
    endpoint = f"repos/{plan['repository']}"
    comparison = gh_json("api", f"{endpoint}/compare/{plan['commit']}...main",
                         "--jq", "{status, merge_base_commit: {sha: .merge_base_commit.sha}}")
    if (comparison.get("status") not in {"ahead", "identical"}
            or comparison.get("merge_base_commit", {}).get("sha") != plan["commit"]):
        raise RuntimeError("The reviewed release commit is no longer on remote main")


def verify_release_access(plan):
    repo = gh_json("api", f"repos/{plan['repository']}", "--jq", "{full_name, permissions}")
    if repo.get("full_name") != plan["repository"] or repo.get("permissions", {}).get("push") is not True:
        raise RuntimeError("The maintainer account lacks write access to the approved repository")


def release_refs(state):
    plan = state["plan"]
    output = git_text(Path(state["product_checkout"]), "ls-remote", "--tags", "origin",
                      "refs/tags/" + plan["stable"], "refs/tags/" + plan["stable"] + "^{}",
                      "refs/tags/" + plan["stable"] + "-rc.*", "refs/tags/" + plan["previous_tag"],
                      "refs/tags/" + plan["previous_tag"] + "^{}")
    refs = {}
    for line in output.splitlines():
        revision, ref = line.split()
        if not re.fullmatch(r"[0-9a-f]{40}", revision) or not ref.startswith("refs/tags/"):
            raise RuntimeError("Unexpected remote tag result")
        refs[ref.removeprefix("refs/tags/")] = revision
    return refs


def latest_release(plan):
    return gh_json("api", f"repos/{plan['repository']}/releases/latest", "--jq", "{tag_name}").get("tag_name")


def verify_previous(plan):
    if latest_release(plan) != plan["previous_tag"]:
        raise RuntimeError("The current stable release differs from the approved rollback release")
    same_digest(f"ghcr.io/{plan['repository']}:{plan['previous_tag'][1:]}", plan["previous_digest"])
    same_digest(f"ghcr.io/{plan['repository']}:latest", plan["previous_digest"])


def verify_candidate_tag_order(plan, refs):
    candidates = [tag for tag in refs if RC_TAG.fullmatch(tag)]
    if candidates and max(candidates, key=lambda tag: int(RC_TAG.fullmatch(tag).group(4))) != plan["candidate"]:
        raise RuntimeError("The approved candidate is not the highest release candidate tag")


def observe_build(state, tag, prerelease):
    plan = state["plan"]
    refs = release_refs(state)
    if refs.get(tag + "^{}", refs.get(tag)) != plan["commit"]:
        raise RuntimeError("The release tag does not resolve to the approved commit")
    record = gh_json("api", f"repos/{plan['repository']}/releases/tags/{tag}",
                     "--jq", "{tag_name, draft, prerelease, published_at}")
    if (record.get("tag_name") != tag or record.get("draft") is not False
            or record.get("prerelease") is not prerelease or not record.get("published_at")):
        raise RuntimeError("GitHub release metadata differs from the approved phase")
    until = time.monotonic() + 3600
    while True:
        runs = gh_json("run", "list", "-R", plan["repository"], "--workflow", "release-image.yml",
                       "--event", "release", "--branch", tag, "--commit", plan["commit"], "--limit", "3",
                       "--json", "databaseId,event,headBranch,headSha,status,conclusion")
        if (len(runs) > 1 or any(run.get("event") != "release" or run.get("headBranch") != tag
                                  or run.get("headSha") != plan["commit"] for run in runs)):
            raise RuntimeError("Ambiguous workflow runs for the approved release")
        if runs and runs[0]["status"] == "completed":
            run = runs[0]
            if run["conclusion"] != "success" or type(run["databaseId"]) is not int:
                raise RuntimeError("The approved release workflow failed")
            return run["databaseId"]
        if time.monotonic() >= until:
            raise RuntimeError("The release workflow still needs read-only reconciliation")
        time.sleep(20)


def verify_labs(directory, state, lab_attestation, *, released=False):
    check_runner_binding(directory, state)
    lease_id = state["reservation"]
    if not released:
        lease_id = owned_lease(directory, state)
        for instance in LABS.values():
            lab_command(directory, state, "verify-stopped", instance=instance)
    verify_qualification_evidence(directory, state)
    return lab_attestation(directory, state, {"lease": lease_id, "stopped": list(LABS.values())})


def candidate_proof(state):
    plan = state["plan"]
    run = observe_build(state, plan["candidate"], True)
    _, digest, native = verify_candidate(plan["repository"], plan["candidate"], plan["commit"],
                                         digest=state.get("candidate_digest"), native=state.get("native"))
    return {"candidate_run": run, "candidate_digest": digest, "native": native}


def stable_proof(state):
    plan = state["plan"]
    run = observe_build(state, plan["stable"], False)
    if latest_release(plan) != plan["stable"]:
        raise RuntimeError("GitHub latest differs from the approved stable release")
    digest = state["candidate_digest"]
    same_digest(f"ghcr.io/{plan['repository']}:{plan['stable'][1:]}", digest)
    same_digest(f"ghcr.io/{plan['repository']}:latest", digest)
    return {"stable_run": run, "stable_digest": digest, "latest_digest": digest}


def verify_attestation(state):
    plan = state["plan"]
    if candidate_qualification(plan["repository"], plan["candidate"], plan["commit"]) != state["attestation"]:
        raise RuntimeError("Published qualification differs from the retained lab proof")


def live_action(directory, state, phase, save, lab_attestation):
    plan = state["plan"]
    verify_inputs(state)
    owned_lease(directory, state)
    require_main(plan)
    verify_previous(plan)
    refs = release_refs(state)
    if phase != "candidate":
        verify_candidate_tag_order(plan, refs)
    if phase == "candidate":
        if plan["stable"] in refs or plan["candidate"] in refs:
            raise RuntimeError("An approved release tag already exists; reconcile before making a write")
        candidates = [tag for tag in refs if RC_TAG.fullmatch(tag)]
        if any(int(RC_TAG.fullmatch(tag).group(4)) >= int(RC_TAG.fullmatch(plan["candidate"]).group(4))
               for tag in candidates):
            raise RuntimeError("A newer candidate already exists")
        create_release(state, plan["candidate"], "--prerelease", "--latest=false")
    elif phase == "labs":
        run_qualification(directory, state)
    elif phase == "attestation":
        path = directory / "lab-qualification.json"
        save(path, state["attestation"])
        subprocess.run(["gh", "release", "upload", plan["candidate"], str(path), "-R", plan["repository"]],
                       check=True, timeout=120)
    else:
        if plan["stable"] in refs:
            raise RuntimeError("An approved stable tag already exists; reconcile before making a write")
        validate_retained(directory, state, lab_attestation)
        verify_previous(plan)
        create_release(state, plan["stable"], "--latest")


def create_release(state, tag, *flags):
    plan = state["plan"]
    subprocess.run(["gh", "api", f"repos/{plan['repository']}/git/refs", "-f", "ref=refs/tags/" + tag,
                    "-f", "sha=" + plan["commit"]], check=True, stdout=subprocess.DEVNULL, timeout=90)
    if release_refs(state).get(tag) != plan["commit"]:
        raise RuntimeError("The newly created release tag differs from the approved commit")
    subprocess.run(["gh", "release", "create", tag, "--verify-tag", "--generate-notes",
                    "--notes-start-tag", plan["previous_tag"], *flags, "-R", plan["repository"]],
                   check=True, timeout=120)


def verify_phase(directory, state, phase, lab_attestation):
    if phase == "candidate":
        return candidate_proof(state)
    if phase == "labs":
        return {"attestation": verify_labs(directory, state, lab_attestation, released=state["pending"] == "lease-release")}
    if phase == "attestation":
        verify_attestation(state)
        return {}
    return stable_proof(state)


def validate_retained(directory, state, lab_attestation):
    for phase in state["completed"]:
        proof = verify_phase(directory, state, phase, lab_attestation)
        if any(state.get(key) != value for key, value in proof.items()):
            raise RuntimeError(f"Retained {phase} evidence drifted")


def supervise(directory, state, phases, save, lab_attestation):
    path = directory / "state.json"
    completed = state["completed"]
    try:
        if state["status"] == "complete":
            return
        if completed != list(phases[:len(completed)]):
            raise RuntimeError("Completed phases are out of sequence")
        allowed = {None, "lease"} if not completed else {None}
        allowed.add(phases[len(completed)] if len(completed) < len(phases) else "lease-release")
        if state["pending"] not in allowed:
            raise RuntimeError("Pending action does not match the next release phase")
        verify_inputs(state)
        if state["reservation"] is None:
            if state["pending"] == "lease":
                state["reservation"] = owned_lease(directory, state)
            elif state["pending"] is None:
                verify_release_access(state["plan"])
                require_main(state["plan"])
                verify_previous(state["plan"])
                state.update(pending="lease", status="running")
                save(path, state)
                state["reservation"] = acquire_lease(directory, state)
            else:
                raise RuntimeError("A release phase lacks its proven lab reservation")
            state["pending"] = None
            save(path, state)
        if state["pending"] != "lease-release":
            owned_lease(directory, state)
        validate_retained(directory, state, lab_attestation)
        for phase in phases[len(completed):]:
            if state["pending"] is None:
                state.update(pending=phase, status="running")
                save(path, state)
                print(f"{phase} started", flush=True)
                live_action(directory, state, phase, save, lab_attestation)
            elif state["pending"] != phase:
                raise RuntimeError("Pending action does not match the next release phase")
            state.update(verify_phase(directory, state, phase, lab_attestation))
            completed.append(phase)
            state.update(pending=None, status="running")
            state.pop("hold_reason", None)
            save(path, state)
            print(f"{phase} verified", flush=True)
        if state["pending"] == "lease-release":
            if any(row.get("lease") != "absent" for row in lease_status(directory, state)):
                raise RuntimeError("Lease release needs read-only reconciliation before any further action")
        else:
            state["pending"] = "lease-release"
            save(path, state)
            release_lease(directory, state)
        state.update(pending=None, status="complete")
        state.pop("hold_reason", None)
        save(path, state)
        print("release complete", flush=True)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as error:
        state.update(status="held", hold_reason=str(error))
        save(path, state)
        raise
