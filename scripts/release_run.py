"""Supervise a qualified release without an interactive terminal."""

import argparse
from collections import Counter
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import yaml

from promote_release_image import qualification
from release_rehearsal import LABS as INSTANCES
from release_image import RC_TAG, STABLE_TAG
from verify_release_image import native_manifest_digest

REPOSITORY = "flowcool/ghostfolio-ibkr-sync"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
PHASES = ("candidate", "labs", "attestation", "stable")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def make_plan(commit, candidate, previous_tag, previous_digest):
    rc = RC_TAG.fullmatch(candidate)
    previous = STABLE_TAG.fullmatch(previous_tag)
    require(COMMIT.fullmatch(commit) and rc and previous and DIGEST.fullmatch(previous_digest),
            "Use a full commit, exact RC and stable tags and a rollback digest")
    require(tuple(map(int, rc.groups()[:3])) > tuple(map(int, previous.groups())),
            "The release must be newer than the previous stable release")
    return {
        "schema": 1,
        "repository": REPOSITORY,
        "commit": commit,
        "candidate": candidate,
        "stable": candidate.split("-rc.", 1)[0],
        "previous_tag": previous_tag,
        "previous_digest": previous_digest,
    }


def verify_main_commit(commit):
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["git", "-C", str(root), "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main"],
        capture_output=True, timeout=15,
    )
    if result.returncode == 1:
        raise ValueError("The release commit is not on locally fetched origin/main")
    if result.returncode:
        raise ValueError("Could not verify the release commit against locally fetched origin/main")


def plan_from_file(path):
    raw = path.read_bytes()
    data = json.loads(raw)
    expected = make_plan(*(data[key] for key in ("commit", "candidate", "previous_tag", "previous_digest")))
    require(data == expected, "The release plan differs from the supported plan")
    return expected, hashlib.sha256(raw).hexdigest()


def live_eligibility():
    # The canonical Infra runner accepts a nonempty operation reference. The
    # runbook's Beads declaration and Docker inspection do not acquire a lease.
    raise ValueError("Live start requires a shared atomic lab reservation enforced by all lab writers")


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    """Commit a complete record before a dependent action can start."""
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
            descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def worker_lock(directory):
    with (directory / "worker.lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("A supervisor already owns this run") from error
        yield


def initialize(directory, plan):
    directory.mkdir(mode=0o700)
    (directory / "synthetic-services").mkdir(mode=0o700)
    operation_ref = f"rehearsal-{os.urandom(8).hex()}"
    save(directory / "state.json", {
        "mode": "rehearsal", "plan": plan, "status": "ready", "completed": [],
        "pending": None, "operation_ref": operation_ref,
        "reservation": operation_ref, "lab_evidence": "labs",
    })


def checked_build(observed, tag, plan):
    require(observed.get("tag") == tag and observed.get("commit") == plan["commit"]
            and observed.get("workflow") == "release-image.yml" and observed.get("event") == "release"
            and observed.get("conclusion") == "success"
            and type(observed.get("run_id")) is int and observed["run_id"] > 0,
            f"Missing successful release workflow for {tag} and its pinned commit")


def verify_correction_results(result):
    burst = result["burst_scenarios"]
    for scenario, accounts in (("burst", 1), ("multi-account", 2)):
        row = burst[scenario]
        require(row["status"] == "PASS" and row["accounts"] == accounts and row["first_run_puts"] == 30
                and row["gap_min_seconds"] >= 28 and 0 <= row["chain_max_seconds"] <= 28 / 1.5
                and row["repeat_writes"] == 0, f"Incomplete correction proof for {scenario}")
    row = burst["uncertainty"]
    require(row["status"] == "PASS" and row["attempted_puts"] == 16 and row["confirmed_before_stop"] == 15
            and row["recovered_without_resend"] is True and row["further_puts_after_uncertainty"] == 0
            and row["repeat_writes"] == 0, "Incomplete uncertainty recovery proof")


def lab_attestation(directory, state, observed):
    plan = state["plan"]
    image = "ghcr.io/" + plan["repository"] + "@" + state["candidate_digest"]
    labs_path = directory / state["lab_evidence"]
    cleanup = read(labs_path / "cleanup-result.json")
    require(cleanup.get("status") == "PASS" and cleanup.get("scenario_failure") is False
            and set(cleanup.get("instances", [])) == set(INSTANCES.values())
            and set(observed.get("stopped", [])) == set(INSTANCES.values())
            and observed.get("lease") == state["reservation"], "Both exact stopped lab results are required")
    labs = {}
    for key, instance in INSTANCES.items():
        raw = (labs_path / instance / "result.json").read_bytes()
        result = json.loads(raw)
        baseline = result.get("original_activities_preserved")
        require(result.get("status") == "PASS" and result.get("instance") == instance
                and result.get("image") == image and result.get("revision") == plan["commit"]
                and result.get("broker_requests") == 0 and result.get("operation_ref") == state["operation_ref"]
                and type(baseline) is int and (baseline == 0 if key == "empty" else baseline > 0),
                f"{key} lab proof differs from the release plan")
        verify_correction_results(result)
        labs[key] = {"status": "PASS", "cleanup": "stopped", "evidence_sha256": hashlib.sha256(raw).hexdigest()}
    return qualification({
        "schema": 1, "repository": plan["repository"], "rc_tag": plan["candidate"],
        "commit": plan["commit"], "digest": state["candidate_digest"],
        "native": state["native"], "labs": labs,
    }, plan["repository"], plan["candidate"], plan["commit"])


def verify_phase(directory, state, phase, observation, expected):
    plan = state["plan"]
    if phase == "candidate":
        checked_build(observation, plan["candidate"], plan)
        raw = (directory / "synthetic-services/release-manifest.json").read_bytes()
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        index = json.loads(raw)
        native = {arch: native_manifest_digest(index, arch) for arch in ("amd64", "arm64")}
        require(observation["digest"] == digest and observation["native"] == native
                and len(set(native.values())) == 2, "Invalid candidate digest or native architectures")
        require(observation.get("signature") == {"tag": plan["candidate"], "digest": digest,
                                                 "status": "synthetic-pass"},
                "Missing bound rehearsal signature proof")
        return {"candidate_digest": digest, "native": native, "candidate_run": observation["run_id"]}
    if phase == "labs":
        return {"attestation": lab_attestation(directory, state, observation)}
    if phase == "attestation":
        require(observation == expected, "Published qualification differs from retained lab proof")
        return {}
    checked_build(observation, plan["stable"], plan)
    require(observation["latest_tag"] == plan["stable"]
            and observation["stable_digest"] == observation["latest_digest"] == state["candidate_digest"],
            "Stable and latest differ from the qualified candidate")
    return {"stable_digest": observation["stable_digest"], "latest_digest": observation["latest_digest"],
            "stable_run": observation["run_id"]}


def read_lab_recovery(directory, state):
    """Read only the exact identities and journals recorded by the lab harness."""
    require(state.get("mode") == "rehearsal" and state.get("lab_evidence") == "labs",
            "Reconciliation requires this runner's rehearsal state")
    image = "ghcr.io/" + state["plan"]["repository"] + "@" + state["candidate_digest"]
    labs_path = directory / "labs"
    service = directory / "synthetic-services"
    reservation = read(service / "reservation.json")
    require(reservation.get("owner") == state["reservation"], "Reservation owner differs from the lab intent")
    output = {"reservation": "held" if reservation["status"] == "active" else "released",
              "pending": state["pending"], "one_shots": []}
    for instance in INSTANCES.values():
        for intent in sorted((labs_path / instance).rglob("*-intent.json")):
            data = read(intent)
            name = data.get("container")
            require(isinstance(name, str) and re.fullmatch(r"ibkr-corporate-[0-9a-f]{32}", name)
                    and re.fullmatch(r"[0-9a-f]{64}", data.get("request_sha256", "")),
                    "Exact one-shot identity is missing or malformed")
            journal_path = intent.parent / "state/review.yaml.journal.yaml"
            journal = None
            if journal_path.is_file():
                document = yaml.safe_load(journal_path.read_bytes())
                entries = document["entries"]
                journal = dict(Counter(entry.get("state", entry.get("status", "unknown"))
                                       for entry in entries.values()))
            evidence = [service / "containers" / (candidate + ".json")
                        for candidate in (name, name + "-retained")]
            evidence = [read(item) for item in evidence if item.is_file()]
            require(len(evidence) <= 1, "Several containers match the recorded one-shot")
            container = evidence[0] if evidence else None
            result = intent.with_name(intent.name.removesuffix("-intent.json") + "-container.json")
            if container is not None:
                require(re.fullmatch(r"[0-9a-f]{64}", container["id"])
                        and container["name"] in (name, name + "-retained")
                        and container["lab"] == instance and container["image"] == image
                        and isinstance(container["running"], bool), "One-shot container identity differs")
                identity, running = container["id"], container["running"]
            elif result.is_file():
                retained = read(result)
                require(re.fullmatch(r"[0-9a-f]{64}", retained["id"]) and retained["running"] is False
                        and retained["requested_image"] == image, "Retained container proof differs")
                identity, running = retained["id"], False
            else:
                identity, running = None, None
            output["one_shots"].append({
                "lab": instance, "name": name, "id": identity, "running": running, "journal": journal,
                "intent": str(intent.relative_to(directory)),
                "journal_path": str(journal_path.relative_to(directory)) if journal is not None else None,
            })
    return output


def verify_no_unresolved_one_shots(directory, state):
    recovery = read_lab_recovery(directory, state)
    require(all(row["running"] is False
                and (row["journal"] is None or set(row["journal"]) <= {"confirmed"})
                for row in recovery["one_shots"]), "One-shot requires read-only reconciliation and stopped proof")


def release_rehearsal_reservation(service, state):
    path = service / "reservation.json"
    current = read(path)
    require(current.get("owner") == state["reservation"] and current.get("status") in ("active", "released"),
            "Lab reservation changed")
    if current["status"] == "active":
        save(path, {"owner": state["reservation"], "status": "released"})


def supervise(directory):
    """Apply the state transitions against the isolated rehearsal services."""
    from release_rehearsal import reserve, write_observation

    path = directory / "state.json"
    with worker_lock(directory):
        state = read(path)
        require(state.get("mode") == "rehearsal", "Rehearsal cannot use live release state")
        completed = state["completed"]
        require(completed == list(PHASES[:len(completed)]), "Completed phases are out of sequence")
        remaining = PHASES[len(completed):]
        require(state["pending"] is None or remaining and state["pending"] == remaining[0],
                "Pending action does not match the next release phase")
        service = directory / "synthetic-services"
        for phase in PHASES:
            proof = service / (phase + ".json")
            expected = state.get("attestation") if phase == "attestation" else None
            try:
                if phase in state["completed"]:
                    recovered = verify_phase(directory, state, phase, read(proof), expected)
                    require(all(state.get(key) == value for key, value in recovered.items()),
                            f"Retained {phase} evidence drifted")
                    continue
                if state["pending"] == phase:
                    require(proof.is_file(), f"{phase} needs read-only reconciliation before any further action")
                else:
                    require(state["pending"] is None, "Release state has an unexpected pending action")
                    require(not proof.exists(), f"{phase} observation has no matching intent")
                    state.update(pending=phase, status="running")
                    save(path, state)
                    print(f"{phase} started", flush=True)
                    if phase == "labs":
                        reserve(directory, state)
                        ownership = read(service / "reservation.json")
                        require(ownership == {"owner": state["reservation"], "status": "active"},
                                "Lab ownership changed before launch")
                    if phase == "attestation":
                        save(directory / "lab-qualification.json", expected)
                    write_observation(directory, phase, state, expected, save)
                state.update(verify_phase(directory, state, phase, read(proof), expected))
                if phase == "labs":
                    verify_no_unresolved_one_shots(directory, state)
                    release_rehearsal_reservation(service, state)
                state["completed"].append(phase)
                state.update(pending=None, status="running")
                state.pop("hold_reason", None)
                save(path, state)
                print(f"{phase} verified", flush=True)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, yaml.YAMLError) as error:
                state.update(status="held", hold_reason=str(error))
                save(path, state)
                raise
        state["status"] = "complete"
        state.pop("hold_reason", None)
        save(path, state)
        print("rehearsal complete", flush=True)


def release_status(directory, state):
    if state["status"] != "running":
        return state
    with (directory / "worker.lock").open("r") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return state
    return dict(state, status="interrupted")


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan")
    for option in ("commit", "candidate", "previous-tag", "previous-digest"):
        plan.add_argument("--" + option, required=True)
    start = commands.add_parser("start")
    start.add_argument("plan", type=Path)
    start.add_argument("directory", type=Path)
    start.add_argument("--approval", required=True)
    start.add_argument("--plan-sha256", required=True)
    rehearsal = commands.add_parser("rehearse")
    rehearsal.add_argument("plan", type=Path)
    rehearsal.add_argument("directory", type=Path)
    rehearsal.add_argument("--detached", action="store_true")
    for action in ("status", "resume", "reconcile"):
        commands.add_parser(action).add_argument("directory", type=Path)
    return parser.parse_args(argv)


def main(argv=None):
    args = arguments(argv)
    try:
        if args.command == "plan":
            plan = make_plan(args.commit, args.candidate, args.previous_tag, args.previous_digest)
            verify_main_commit(plan["commit"])
            print(json.dumps(plan, indent=2))
        elif args.command == "rehearse":
            plan, _ = plan_from_file(args.plan)
            directory = args.directory.absolute()
            initialize(directory, plan)
            if args.detached:
                unit = read(directory / "state.json")["operation_ref"]
                subprocess.run([
                    "systemd-run", "--user", "--collect", "--unit", unit,
                    sys.executable, str(Path(__file__).resolve()), "resume", str(directory),
                ], check=True, timeout=30)
                print(unit)
            else:
                supervise(directory)
        elif args.command == "resume":
            supervise(args.directory)
        elif args.command in ("status", "reconcile"):
            state = read(args.directory / "state.json")
            if args.command == "status":
                result = release_status(args.directory, state)
            else:
                result = read_lab_recovery(args.directory, state)
            print(json.dumps(result, sort_keys=True))
        else:
            plan, digest = plan_from_file(args.plan)
            require(digest == args.plan_sha256 and args.approval.strip(), "Approval must bind the exact plan hash")
            verify_main_commit(plan["commit"])
            live_eligibility()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, yaml.YAMLError) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
