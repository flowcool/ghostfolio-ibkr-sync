"""Use the versioned Infra lease and qualification harness for a release."""

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import yaml

from release_rehearsal import LABS

LEASE_CONTRACT = "d962e1eb45566966aa4b9776684363f98de54f7d"
EVIDENCE_VERIFIER_CONTRACT = "796a293aded2174fd1d1d7a3ae4bc872743378c4"
LAB_STACKS = Path("stacks/a")
LAB_SCRIPT = Path("ghostfolio/scripts/lab.py")
QUALIFICATION_SCRIPT = Path("scripts/ghostfolio/qualify_ibkr_corrections.py")
GIT_ORIGIN = "https://github.com/flowcool/mylittlemess.git"


def git_text(root, *arguments):
    return subprocess.check_output(["git", "-C", str(root), *arguments], text=True, timeout=15).strip()


def verify_infra(root, revision, *, require_evidence_verifier=False):
    if (root.name != "repo" or Path(git_text(root, "rev-parse", "--show-toplevel")) != root
            or git_text(root, "remote", "get-url", "origin") != GIT_ORIGIN
            or git_text(root, "rev-parse", "HEAD") != revision
            or git_text(root, "status", "--porcelain")):
        raise RuntimeError("Infra checkout differs from the clean pinned canonical repository")
    checks = [
        (LEASE_CONTRACT, revision, "Pinned Infra revision must include the shared lease contract"),
        (revision, "refs/remotes/origin/main", "Pinned Infra revision must be on main"),
    ]
    if require_evidence_verifier:
        checks.append((EVIDENCE_VERIFIER_CONTRACT, revision, "Pinned Infra revision must include the evidence verifier"))
    for ancestor, descendant, error in checks:
        result = subprocess.run(
            ["git", "-C", str(root), "merge-base", "--is-ancestor", ancestor, descendant],
            capture_output=True, timeout=15,
        )
        if result.returncode:
            raise RuntimeError(error)
    entrypoints = (LAB_STACKS / instance.removeprefix("a-") / LAB_SCRIPT for instance in LABS.values())
    for relative in (*entrypoints, QUALIFICATION_SCRIPT):
        path = root / relative
        if not path.is_file() or path.resolve() != path:
            raise RuntimeError("Pinned Infra script path is missing or redirected")


def lab_command(directory, state, command, *args, instance=None):
    root = Path(state["infra_checkout"])
    verify_infra(root, state["plan"]["infra_commit"])
    stack = root / LAB_STACKS / (instance or LABS["empty"]).removeprefix("a-")
    if instance is not None:
        if instance not in LABS.values():
            raise RuntimeError("The command must target a canonical lab")
        args = ("--instance", instance, *args)
    env = os.environ.copy()
    env.pop("LAB_LEASE_ROOT", None)
    env.pop("LAB_LEASE_TOKEN_FILE", None)
    if command != "lease-status":
        env["LAB_LEASE_TOKEN_FILE"] = str(directory / "lease-token")
    result = subprocess.run(
        [sys.executable, str(stack / LAB_SCRIPT), command, *args],
        cwd=stack, env=env, capture_output=True, text=True, timeout=180,
    )
    if result.returncode == 3:
        raise RuntimeError("One or both shared Ghostfolio labs have another owner")
    if result.returncode == 4:
        raise RuntimeError("An expected shared Ghostfolio lab lease is missing")
    if result.returncode:
        raise RuntimeError(f"Infra lab command {command} failed with status {result.returncode}")
    return result.stdout


def lease_status(directory, state):
    records = [json.loads(line) for line in
               lab_command(directory, state, "lease-status", "--lease-labs", "both").splitlines()]
    if len(records) != 2 or {row.get("instance") for row in records} != set(LABS.values()):
        raise RuntimeError("Both shared Ghostfolio lab lease records are required")
    return records


def owned_lease(directory, state):
    lab_command(directory, state, "lease-check", "--lease-labs", "both")
    records = lease_status(directory, state)
    identities = {row.get("lease_id") for row in records}
    if (len(identities) != 1
            or any(not isinstance(lease_id, str) or not re.fullmatch(r"[0-9a-f]{16}", lease_id)
                   for lease_id in identities)
            or any(row.get("operation_ref") != state["operation_ref"]
                   or set(row.get("instances", [])) != set(LABS.values()) for row in records)):
        raise RuntimeError("The two leases do not match the release operation")
    lease_id = identities.pop()
    if state.get("reservation") is not None and state["reservation"] != lease_id:
        raise RuntimeError("The lease identity has changed since admission")
    return lease_id


def acquire_lease(directory, state):
    lab_command(directory, state, "lease-acquire", "--lease-labs", "both",
                "--operation-ref", state["operation_ref"], "--lease-token-file", str(directory / "lease-token"))
    return owned_lease(directory, state)


def release_lease(directory, state):
    owned_lease(directory, state)
    lab_command(directory, state, "lease-release", "--lease-labs", "both")


def qualification_image(state):
    return "ghcr.io/" + state["plan"]["repository"] + "@" + state["candidate_digest"]


def check_runner_binding(directory, state):
    root = Path(state["infra_checkout"])
    verify_infra(root, state["plan"]["infra_commit"])
    binding = json.loads((directory / state["lab_evidence"] / "runner-binding.json").read_bytes())
    if binding != {
            "infra_revision": state["plan"]["infra_commit"],
            "script_sha256": hashlib.sha256((root / QUALIFICATION_SCRIPT).read_bytes()).hexdigest(),
            "image": qualification_image(state),
            "mode": state["plan"].get("lab_mode", "full"),
    }:
        raise RuntimeError("Qualification runner binding differs from the release plan")


def qualification_command(directory, state):
    return [
        sys.executable, str(Path(state["infra_checkout"]) / QUALIFICATION_SCRIPT),
        "--qualification-image", qualification_image(state),
        "--output", str(directory / state["lab_evidence"]),
        "--mode", state["plan"].get("lab_mode", "full"),
    ]


def run_qualification(directory, state):
    owned_lease(directory, state)
    env = os.environ.copy()
    env.pop("LAB_LEASE_ROOT", None)
    env["LAB_LEASE_TOKEN_FILE"] = str(directory / "lease-token")
    subprocess.run(
        [*qualification_command(directory, state),
         "--product-checkout", state["product_checkout"], "--product-python", state["product_python"],
         "--operation-ref", state["operation_ref"]],
        cwd=state["infra_checkout"], env=env, check=True, timeout=10800,
    )


def verify_qualification_evidence(directory, state):
    mode = state["plan"].get("lab_mode", "full")
    result = subprocess.run(
        [*qualification_command(directory, state), "--verify-evidence"],
        cwd=state["infra_checkout"], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise RuntimeError(f"Qualification evidence verifier failed for {mode} with status {result.returncode}")
    try:
        verdict = json.loads(result.stdout)
    except ValueError as error:
        raise RuntimeError("Qualification evidence verifier returned invalid JSON") from error
    if (not isinstance(verdict, dict) or verdict.get("accepted") is not True
            or verdict.get("mode") != mode or verdict.get("reasons") != []):
        raise RuntimeError(f"Qualification evidence was not accepted for {mode}")


def docker_output(*arguments):
    return subprocess.check_output(["docker", "--host", "unix:///var/run/docker.sock", *arguments],
                                   text=True, timeout=60)


def one_shot(container, instance, image):
    ids = []
    for name in (container, container + "-retained"):
        ids.extend(docker_output("ps", "-aq", "--no-trunc", "--filter", "name=^/" + name + "$").split())
    if not ids:
        return None
    if len(ids) != 1 or not re.fullmatch(r"[0-9a-f]{64}", ids[0]):
        raise RuntimeError("Exact one-shot container identity is ambiguous")
    metadata = json.loads(docker_output("inspect", "--type", "container", ids[0]))[0]
    if (metadata["Id"] != ids[0] or metadata["Name"] not in ("/" + container, "/" + container + "-retained")
            or metadata["Config"]["Image"] != image
            or metadata["Config"]["Labels"].get("ghostfolio-lab.oneshot") != instance
            or type(metadata["State"]["Running"]) is not bool):
        raise RuntimeError("One-shot container identity differs from retained intent")
    return {"id": ids[0], "running": metadata["State"]["Running"]}


def recover(directory, state):
    """Reconcile the recorded names and journals without resending lab work."""
    records = lease_status(directory, state)
    if any(row.get("lease") != "absent" and row.get("operation_ref") != state["operation_ref"] for row in records):
        return {"pending": state["pending"], "leases": records, "one_shots": []}
    one_shots = []
    labs_path = directory / "labs"
    if labs_path.exists() and not state.get("candidate_digest"):
        raise RuntimeError("Lab evidence lacks a pinned candidate")
    image = "ghcr.io/" + state["plan"]["repository"] + "@" + state.get("candidate_digest", "")
    for instance in LABS.values():
        for intent in sorted((labs_path / instance).rglob("*-intent.json")):
            if intent.resolve() != intent:
                raise RuntimeError("Qualification intent path is redirected")
            row = json.loads(intent.read_bytes())
            name, digest = row["container"], row["request_sha256"]
            if not re.fullmatch(r"ibkr-corporate-[0-9a-f]{32}", name) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise RuntimeError("Exact one-shot intent is missing or malformed")
            container = one_shot(name, instance, image)
            retained = intent.with_name(intent.name.removesuffix("-intent.json") + "-container.json")
            if container is None and retained.is_file():
                proof = json.loads(retained.read_bytes())
                if (not re.fullmatch(r"[0-9a-f]{64}", proof["id"]) or proof["running"] is not False
                        or proof["requested_image"] != image):
                    raise RuntimeError("Retained stopped container identity differs")
                container = {"id": proof["id"], "running": False}
            journal_path = intent.parent / "state/review.yaml.journal.yaml"
            journal = None
            if journal_path.is_file():
                entries = yaml.safe_load(journal_path.read_bytes())["entries"]
                journal = dict(Counter(entry["status"] for entry in entries.values()))
            one_shots.append({
                "lab": instance, "name": name, "intent": str(intent.relative_to(directory)),
                "container": container, "journal": journal,
                "journal_path": str(journal_path.relative_to(directory)) if journal is not None else None,
            })
    return {"pending": state["pending"], "leases": records, "one_shots": one_shots}
