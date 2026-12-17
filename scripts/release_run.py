"""Supervise a qualified release without an interactive terminal.

Superseded by the shared release runner in Infra (docs/releasing.md#shared-release-runner).
"""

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
REGRESSION_FIELDS = ("prior_full_revision", "prior_full_digest", "prior_full_evidence_ref", "scope_decision_ref")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def make_plan(commit, candidate, previous_tag, previous_digest, infra_commit=None, *,
              lab_mode="full", prior_full_revision=None, prior_full_digest=None,
              prior_full_evidence_ref=None, scope_decision_ref=None):
    rc = RC_TAG.fullmatch(candidate)
    previous = STABLE_TAG.fullmatch(previous_tag)
    require(COMMIT.fullmatch(commit) and rc and previous and DIGEST.fullmatch(previous_digest),
            "Use a full commit, exact RC and stable tags and a rollback digest")
    require(tuple(map(int, rc.groups()[:3])) > tuple(map(int, previous.groups())),
            "The release must be newer than the previous stable release")
    require(lab_mode in ("full", "regression"), "Lab mode must be full or regression")
    regression = {
        "prior_full_revision": prior_full_revision,
        "prior_full_digest": prior_full_digest,
        "prior_full_evidence_ref": prior_full_evidence_ref,
        "scope_decision_ref": scope_decision_ref,
    }
    plan = {
        "schema": 1,
        "repository": REPOSITORY,
        "commit": commit,
        "candidate": candidate,
        "stable": candidate.split("-rc.", 1)[0],
        "previous_tag": previous_tag,
        "previous_digest": previous_digest,
        "lab_mode": lab_mode,
    }
    if infra_commit is not None:
        require(COMMIT.fullmatch(infra_commit), "Use a full Infra commit for a live release")
        plan["infra_commit"] = infra_commit
    if lab_mode == "regression":
        require(infra_commit is not None
                and isinstance(prior_full_revision, str) and COMMIT.fullmatch(prior_full_revision)
                and isinstance(prior_full_digest, str) and DIGEST.fullmatch(prior_full_digest)
                and all(isinstance(ref, str) and ref.strip() and ref.isprintable()
                        for ref in (prior_full_evidence_ref, scope_decision_ref)),
                "Regression requires a pinned Infra commit, prior full revision and digest, "
                "an evidence reference and a scope decision reference")
        plan.update(regression)
    else:
        require(all(value is None for value in regression.values()),
                "Prior full proof and scope decision references only apply to regression")
    return plan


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
    expected = make_plan(*(data[key] for key in ("commit", "candidate", "previous_tag", "previous_digest")),
                         infra_commit=data.get("infra_commit"), lab_mode=data.get("lab_mode", "full"),
                         **{key: data.get(key) for key in REGRESSION_FIELDS})
    if "lab_mode" not in data:
        del expected["lab_mode"]
    require(data == expected, "The release plan differs from the supported plan")
    return expected, hashlib.sha256(raw).hexdigest()


def start_live(args, plan, digest):
    from release_live import verify_inputs

    require(plan.get("infra_commit") and args.infra_checkout and args.product_checkout and args.product_python,
            "Live start requires a pinned Infra and product checkout for the shared atomic lab reservation")
    require(args.operation_ref and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", args.operation_ref),
            "Live start requires the release operation reference")
    paths = {field: str(getattr(args, field).resolve()) for field in ("infra_checkout", "product_checkout")}
    paths["product_python"] = str(args.product_python.absolute())
    directory = args.directory.resolve()
    require(not any(directory.is_relative_to(Path(checkout)) for checkout in (
        paths["infra_checkout"], paths["product_checkout"], Path(__file__).resolve().parents[1])),
        "Keep the live release run outside all source checkouts")
    state = {
        "mode": "live", "plan": plan, "plan_sha256": digest, "approval": args.approval.strip(),
        "status": "ready", "completed": [], "pending": None, "reservation": None,
        "operation_ref": args.operation_ref, "lab_evidence": "labs",
        "worker_commit": worker_commit(), **paths,
    }
    verify_inputs(state)
    raw_plan = args.plan.read_bytes()
    require(hashlib.sha256(raw_plan).hexdigest() == digest, "The approved release plan changed")
    directory.mkdir(mode=0o700)
    plan_path = directory / "approved-plan.json"
    with os.fdopen(os.open(plan_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        stream.write(raw_plan)
        stream.flush()
        os.fsync(stream.fileno())
    save(directory / "state.json", state)
    unit = "ghostfolio-release-" + args.operation_ref
    launch(directory, unit)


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
        if plan.get("lab_mode", "full") == "full":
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


def launch(directory, unit):
    subprocess.run([
        "systemd-run", "--user", "--collect", "--unit", unit,
        sys.executable, str(Path(__file__).resolve()), "resume", str(directory),
    ], check=True, timeout=30)
    print(unit)


def worker_commit():
    root = Path(__file__).resolve().parents[1]
    revision = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True, timeout=15).strip()
    status = subprocess.check_output(["git", "-C", str(root), "status", "--porcelain"],
                                     text=True, timeout=15)
    require(not status and COMMIT.fullmatch(revision), "Use a clean committed release worker checkout")
    return revision


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan")
    for option in ("commit", "candidate", "previous-tag", "previous-digest"):
        plan.add_argument("--" + option, required=True)
    plan.add_argument("--infra-commit")
    plan.add_argument("--lab-mode", choices=("full", "regression"), default="full")
    for field in REGRESSION_FIELDS:
        plan.add_argument("--" + field.replace("_", "-"))
    start = commands.add_parser("start")
    start.add_argument("plan", type=Path)
    start.add_argument("directory", type=Path)
    start.add_argument("--approval", required=True)
    start.add_argument("--plan-sha256", required=True)
    for option in ("infra-checkout", "product-checkout", "product-python"):
        start.add_argument("--" + option, type=Path)
    start.add_argument("--operation-ref")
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
            plan = make_plan(args.commit, args.candidate, args.previous_tag, args.previous_digest, args.infra_commit,
                             lab_mode=args.lab_mode, **{key: getattr(args, key) for key in REGRESSION_FIELDS})
            verify_main_commit(plan["commit"])
            print(json.dumps(plan, indent=2))
        elif args.command == "rehearse":
            plan, _ = plan_from_file(args.plan)
            require(plan.get("lab_mode", "full") == "full", "Rehearsal only supports full qualification plans")
            directory = args.directory.absolute()
            initialize(directory, plan)
            if args.detached:
                unit = read(directory / "state.json")["operation_ref"]
                launch(directory, unit)
            else:
                supervise(directory)
        elif args.command == "resume":
            directory = args.directory.resolve()
            if read(directory / "state.json").get("mode") == "live":
                from release_live import supervise as supervise_live

                with worker_lock(directory):
                    state = read(directory / "state.json")
                    require(worker_commit() == state["worker_commit"], "Release worker checkout changed")
                    plan, digest = plan_from_file(directory / "approved-plan.json")
                    require(plan == state["plan"] and digest == state["plan_sha256"],
                            "Retained release state differs from the approved plan")
                    supervise_live(directory, state, PHASES, save, lab_attestation)
            else:
                supervise(directory)
        elif args.command in ("status", "reconcile"):
            state = read(args.directory / "state.json")
            if args.command == "status":
                result = release_status(args.directory, state)
            elif state.get("mode") == "live":
                from release_labs import recover

                result = recover(args.directory.resolve(), state)
            else:
                result = read_lab_recovery(args.directory, state)
            print(json.dumps(result, sort_keys=True))
        else:
            plan, digest = plan_from_file(args.plan)
            require(digest == args.plan_sha256 and args.approval.strip(), "Approval must bind the exact plan hash")
            verify_main_commit(plan["commit"])
            start_live(args, plan, digest)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, yaml.YAMLError) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
