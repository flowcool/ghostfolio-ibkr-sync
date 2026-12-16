"""Exercise the release command with isolated synthetic services."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts/release_run.py"
COMMIT = "a" * 40
PREVIOUS = "sha256:" + "b" * 64
REGRESSION_OPTIONS = {
    "infra_commit": "c" * 40,
    "lab_mode": "regression",
    "prior_full_revision": "f" * 40,
    "prior_full_digest": PREVIOUS,
    "prior_full_evidence_ref": "retained-full-proof",
    "scope_decision_ref": "reviewed-scope",
}


@pytest.fixture(autouse=True)
def fake_local_git(tmp_path, monkeypatch):
    git = tmp_path / "git"
    git.write_text(
        '#!/bin/sh\n'
        '[ "$1" = "-C" ] && [ "$3" = "merge-base" ] && [ "$4" = "--is-ancestor" ] || exit 128\n'
        f'[ "$5" = "{COMMIT}" ] && [ "$6" = "refs/remotes/origin/main" ]\n'
    )
    git.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])


def command(*args):
    return subprocess.run([sys.executable, SCRIPT, *map(str, args)], capture_output=True, text=True, timeout=10)


def plan_args():
    return ["plan", "--commit", COMMIT, "--candidate", "v4.3.12-rc.1",
            "--previous-tag", "v4.3.11", "--previous-digest", PREVIOUS]


def test_authorization_live_refuses_before_creating_state(tmp_path):
    planned = command(*plan_args())
    assert planned.returncode == 0, planned.stderr
    plan = json.loads(planned.stdout)
    assert (plan["repository"], plan["stable"], plan["commit"], plan["previous_digest"]) == (
        "flowcool/ghostfolio-ibkr-sync", "v4.3.12", COMMIT, PREVIOUS
    )
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(planned.stdout)
    run = tmp_path / "run"
    start = command("start", plan_file, run, "--approval", "operator-approved-test",
                    "--plan-sha256", hashlib.sha256(plan_file.read_bytes()).hexdigest())
    assert start.returncode != 0
    assert "atomic lab reservation" in start.stderr
    assert not run.exists()


def test_authorization_rejects_bad_tag_order():
    args = plan_args()
    args[args.index("v4.3.11")] = "v4.3.12"
    result = command(*args)
    assert result.returncode != 0
    assert "newer" in result.stderr
    args = plan_args()
    args[args.index(COMMIT)] = "b" * 40
    result = command(*args)
    assert result.returncode != 0
    assert "not on locally fetched origin/main" in result.stderr


def test_qualification_plan_records_selection_and_binds_references(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import release_run as release

    path = tmp_path / "plan.json"
    default = command(*plan_args())
    assert default.returncode == 0, default.stderr
    legacy = json.loads(default.stdout)
    assert legacy.pop("lab_mode") == "full"
    path.write_text(json.dumps(legacy))
    assert release.plan_from_file(path) == (legacy, hashlib.sha256(path.read_bytes()).hexdigest())

    options = [item for name, value in REGRESSION_OPTIONS.items()
               for item in ("--" + name.replace("_", "-"), value)]
    selected = command(*plan_args(), *options)
    assert selected.returncode == 0, selected.stderr
    path.write_text(selected.stdout)
    plan, approved_hash = release.plan_from_file(path)
    assert approved_hash == hashlib.sha256(selected.stdout.encode()).hexdigest()
    assert {name: plan[name] for name in REGRESSION_OPTIONS} == REGRESSION_OPTIONS
    for field in ("prior_full_evidence_ref", "scope_decision_ref"):
        path.write_text(json.dumps({**plan, field: "another-record"}, indent=2) + "\n")
        assert release.plan_from_file(path)[1] != approved_hash

    plan.pop("lab_mode")
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="only apply to regression"):
        release.plan_from_file(path)


@pytest.mark.parametrize("field,value", [
    ("infra_commit", None),
    ("prior_full_revision", None),
    ("prior_full_revision", "main"),
    ("prior_full_digest", None),
    ("prior_full_digest", "latest"),
    ("prior_full_evidence_ref", None),
    ("scope_decision_ref", " "),
])
def test_qualification_plan_rejects_missing_or_invalid_regression_input(field, value):
    options = {**REGRESSION_OPTIONS, field: value}
    arguments = [item for name, value in options.items() if value is not None
                 for item in ("--" + name.replace("_", "-"), value)]
    result = command(*plan_args(), *arguments)
    assert result.returncode == 2
    assert "Regression requires" in result.stderr
    assert not result.stdout


def run_plan(tmp_path):
    planned = command(*plan_args())
    assert planned.returncode == 0, planned.stderr
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(planned.stdout)
    return plan_file, tmp_path / "run"


def test_qualified_promotion_uses_exact_candidate(tmp_path):
    plan_file, directory = run_plan(tmp_path)
    result = command("rehearse", plan_file, directory)
    assert result.returncode == 0, result.stderr
    status = json.loads(command("status", directory).stdout)
    assert status["mode"] == "rehearsal" and status["status"] == "complete"
    evidence = json.loads((directory / "lab-qualification.json").read_bytes())
    assert set(evidence["labs"]) == {"empty", "golden"}
    assert all(lab["cleanup"] == "stopped" for lab in evidence["labs"].values())
    assert status["candidate_digest"] == status["stable_digest"] == status["latest_digest"] == evidence["digest"]
    assert status["completed"] == ["candidate", "labs", "attestation", "stable"]


def test_recovery_supervisor_death_keeps_one_shot_reservation(tmp_path):
    import time

    plan, directory = run_plan(tmp_path)
    stand_in = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    code = """
from pathlib import Path
import sys
import time
sys.path.insert(0, sys.argv[1])
import release_rehearsal as fake
import release_run as release
original = fake.write_observation
def interrupt(directory, phase, state, expected, save):
    if phase != "labs":
        original(directory, phase, state, expected, save)
        return
    lab = directory / "labs" / "a-ghostfolio-lab" / "burst"
    (lab / "state").mkdir(parents=True)
    name = "ibkr-corporate-" + "a" * 32
    save(lab / "burst-first-intent.json", {
        "container": name, "request_sha256": "b" * 64, "status": "pending"
    })
    save(lab / "state/review.yaml.journal.yaml", {
        "entries": {"one": {"state": "confirmed"}, "two": {"state": "pending"}}
    })
    directory = directory / "synthetic-services" / "containers"
    directory.mkdir()
    save(directory / (name + ".json"), {
        "id": "c" * 64, "name": name, "lab": "a-ghostfolio-lab",
        "image": "ghcr.io/flowcool/ghostfolio-ibkr-sync@" + state["candidate_digest"],
        "running": True, "pid": int(sys.argv[4])
    })
    time.sleep(60)
fake.write_observation = interrupt
plan, _ = release.plan_from_file(Path(sys.argv[2]))
directory = Path(sys.argv[3])
release.initialize(directory, plan)
release.supervise(directory)
"""
    supervisor = subprocess.Popen([sys.executable, "-c", code, SCRIPT.parent, plan, directory, str(stand_in.pid)])
    try:
        marker = directory / "synthetic-services/containers" / ("ibkr-corporate-" + "a" * 32 + ".json")
        deadline = time.monotonic() + 10
        while not marker.is_file() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert marker.is_file()
        supervisor.kill()
        supervisor.wait(timeout=5)
        assert stand_in.poll() is None

        def state_files():
            return {p.relative_to(directory): p.read_bytes() for p in directory.rglob("*") if p.is_file()}

        before = state_files()
        assert json.loads(command("status", directory).stdout)["status"] == "interrupted"
        result = command("reconcile", directory)
        assert result.returncode == 0, result.stderr
        assert state_files() == before
        summary = json.loads(result.stdout)
        assert summary["reservation"] == "held" and summary["pending"] == "labs"
        assert summary["one_shots"][0]["id"] == "c" * 64
        assert summary["one_shots"][0]["running"] is True
        assert summary["one_shots"][0]["journal"] == {"confirmed": 1, "pending": 1}
        resumed = command("resume", directory)
        assert resumed.returncode != 0 and "reconciliation" in resumed.stderr
        assert not (directory / "synthetic-services/stable.json").exists()
        assert json.loads((directory / "synthetic-services/reservation.json").read_bytes())["status"] == "active"
        assert stand_in.poll() is None
    finally:
        if supervisor.poll() is None:
            supervisor.kill()
            supervisor.wait(timeout=5)
        stand_in.terminate()
        stand_in.wait(timeout=5)


@pytest.mark.parametrize("observation", ["absent", "partial", "exact"])
def test_recovery_stable_response_uses_readback_without_resend(tmp_path, observation):
    plan, directory = run_plan(tmp_path)
    assert command("rehearse", plan, directory).returncode == 0
    status_path = directory / "state.json"
    state = json.loads(status_path.read_bytes())
    state["completed"].remove("stable")
    for key in ("stable_digest", "latest_digest", "stable_run"):
        del state[key]
    state.update(status="running", pending="stable")
    status_path.write_text(json.dumps(state))
    path = directory / "synthetic-services/stable.json"
    if observation == "absent":
        path.unlink()
    elif observation == "partial":
        body = json.loads(path.read_bytes())
        body.update(latest_tag="v4.3.11", latest_digest=PREVIOUS)
        path.write_text(json.dumps(body))
    evidence = path.read_bytes() if path.exists() else None
    outcome = command("resume", directory)
    status = json.loads(command("status", directory).stdout)
    assert (path.read_bytes() if path.exists() else None) == evidence
    if observation == "exact":
        assert outcome.returncode == 0 and status["status"] == "complete"
    else:
        assert outcome.returncode != 0 and status["status"] == "held"
        assert status["pending"] == "stable"
        assert "stable" not in status["completed"]


@pytest.mark.parametrize("file", ["cleanup-result.json", "a-ghostfolio-lab-golden/result.json"])
def test_qualified_promotion_refuses_invalid_retained_lab_evidence(tmp_path, file):
    plan, directory = run_plan(tmp_path)
    assert command("rehearse", plan, directory).returncode == 0
    path = directory / "labs" / file
    result = json.loads(path.read_bytes())
    result["status"] = "FAIL"
    path.write_text(json.dumps(result))
    outcome = command("resume", directory)
    assert outcome.returncode != 0
    assert json.loads(command("status", directory).stdout)["status"] == "held"


@pytest.mark.parametrize("phase", ["candidate", "labs", "attestation"])
def test_qualified_promotion_failed_gate_cannot_write_stable(tmp_path, monkeypatch, phase):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import release_rehearsal as fake
    import release_run as release

    plan_path, directory = run_plan(tmp_path)
    plan, _ = release.plan_from_file(plan_path)
    release.initialize(directory, plan)
    original = fake.write_observation

    def corrupt(directory, step, state, expected, save):
        original(directory, step, state, expected, save)
        if step == phase:
            names = {
                "candidate": "synthetic-services/candidate.json",
                "labs": "labs/a-ghostfolio-lab-golden/result.json",
                "attestation": "synthetic-services/attestation.json",
            }
            path = directory / names[step]
            result = json.loads(path.read_bytes())
            key = {"candidate": "signature", "labs": "burst_scenarios", "attestation": "digest"}[step]
            result[key] = {}
            save(path, result)

    monkeypatch.setattr(fake, "write_observation", corrupt)
    with pytest.raises((ValueError, KeyError)):
        release.supervise(directory)
    with pytest.raises((ValueError, KeyError)):
        release.supervise(directory)
    status = json.loads(command("status", directory).stdout)
    assert status["status"] == "held" and status["pending"] == phase
    assert not (directory / "synthetic-services/stable.json").exists()


def test_authorized_start_records_exact_plan_before_detaching(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import release_live as live
    import release_run as release

    directory = tmp_path / "run"
    plan = release.make_plan(COMMIT, "v4.3.12-rc.1", "v4.3.11", PREVIOUS, "c" * 40)
    plan_path = tmp_path / "plan.json"
    plan_bytes = json.dumps(plan).encode()
    plan_path.write_bytes(plan_bytes)
    digest = hashlib.sha256(plan_bytes).hexdigest()
    args = SimpleNamespace(approval="approved", operation_ref="release-test", directory=directory,
                           plan=plan_path,
                           infra_checkout=tmp_path / "infra", product_checkout=tmp_path / "product",
                           product_python=tmp_path / "venv/bin/python")
    monkeypatch.setattr(live, "verify_inputs", lambda state: None)
    monkeypatch.setattr(release, "worker_commit", lambda: "e" * 40)

    def launch(command, **kwargs):
        state = release.read(directory / "state.json")
        assert state["mode"] == "live" and state["status"] == "ready"
        assert state["plan"] == plan and state["plan_sha256"] == digest
        assert (directory / "approved-plan.json").read_bytes() == plan_bytes
        assert state["approval"] == "approved" and state["reservation"] is None
        assert state["worker_commit"] == "e" * 40
        assert command == ["systemd-run", "--user", "--collect", "--unit", "ghostfolio-release-release-test",
                           sys.executable, str(SCRIPT), "resume", str(directory)]

    monkeypatch.setattr(release.subprocess, "run", launch)
    release.start_live(args, plan, digest)
    assert capsys.readouterr().out.strip() == "ghostfolio-release-release-test"


@pytest.mark.parametrize("cleanup", [False, True])
@pytest.mark.parametrize("exit_code,reason", [(1, "failed with status 1"), (3, "another owner")])
def test_live_foreign_lease_refuses_publication_and_cleanup(tmp_path, monkeypatch, cleanup, exit_code, reason):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import release_labs as labs
    import release_live as live
    import release_run as release

    state = {"infra_checkout": str(tmp_path / "infra/repo"), "operation_ref": "release-test",
             "plan": release.make_plan(COMMIT, "v4.3.12-rc.1", "v4.3.11", PREVIOUS, "c" * 40),
             "reservation": None, "pending": None, "completed": [], "status": "ready"}
    calls = []

    def foreign(command, **kwargs):
        calls.append(command[2])
        assert kwargs["env"]["LAB_LEASE_TOKEN_FILE"] == str(tmp_path / "lease-token")
        assert "LAB_LEASE_ROOT" not in kwargs["env"]
        return subprocess.CompletedProcess(command, exit_code, "", "")

    monkeypatch.setenv("LAB_LEASE_ROOT", "/synthetic-foreign-root")
    monkeypatch.setattr(labs, "verify_infra", lambda *args: None)
    monkeypatch.setattr(labs.subprocess, "run", foreign)
    monkeypatch.setattr(live, "verify_inputs", lambda state: None)
    monkeypatch.setattr(live, "verify_release_access", lambda plan: None)
    monkeypatch.setattr(live, "require_main", lambda plan: None)
    monkeypatch.setattr(live, "verify_previous", lambda plan: None)
    if cleanup:
        with pytest.raises(RuntimeError, match=reason):
            labs.release_lease(tmp_path, state)
        assert calls == ["lease-check"]
    else:
        with pytest.raises(RuntimeError, match=reason):
            live.supervise(tmp_path, state, release.PHASES, release.save, release.lab_attestation)
        held = release.read(tmp_path / "state.json")
        assert held["pending"] == "lease" and held["status"] == "held"
        with pytest.raises(RuntimeError, match=reason):
            live.supervise(tmp_path, held, release.PHASES, release.save, release.lab_attestation)
        assert calls == ["lease-acquire", "lease-check"]


def test_live_stopped_proof_uses_each_instances_canonical_entrypoint(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import release_labs as labs
    import release_live as live

    root = tmp_path / "repo"
    state = {"infra_checkout": str(root), "plan": {"infra_commit": "c" * 40}, "reservation": "d" * 16}
    calls = []

    def observe(command, **kwargs):
        calls.append((Path(command[1]), kwargs["cwd"], command[2:]))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(labs, "verify_infra", lambda *args: None)
    monkeypatch.setattr(labs.subprocess, "run", observe)
    monkeypatch.setattr(live, "check_runner_binding", lambda *args: None)
    monkeypatch.setattr(live, "verify_qualification_evidence", lambda *args: None)
    monkeypatch.setattr(live, "owned_lease", lambda directory, state: state["reservation"])
    live.verify_labs(tmp_path, state, lambda directory, state, observations: None)
    stacks = [root / "stacks/a" / name for name in ("ghostfolio-lab", "ghostfolio-lab-golden")]
    assert calls == [(stack / "ghostfolio/scripts/lab.py", stack,
                      ["verify-stopped", "--instance", "a-" + stack.name]) for stack in stacks]


@pytest.mark.parametrize("mode,verdict", [
    ("full", "accepted"),
    ("regression", "accepted"),
    ("regression", "rejected"),
    ("regression", "wrong-mode"),
    ("regression", "invalid-json"),
    ("regression", "nonzero"),
])
def test_live_worker_uses_candidate_and_stopped_labs_before_promotion(tmp_path, monkeypatch, mode, verdict):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import release_live as live
    import release_labs as labs
    import release_run as release
    import release_rehearsal as rehearsal

    options = REGRESSION_OPTIONS if mode == "regression" else {"infra_commit": "c" * 40}
    plan = release.make_plan(COMMIT, "v4.3.12-rc.1", "v4.3.11", PREVIOUS, **options)
    infra = tmp_path / "repo"
    runner = infra / labs.QUALIFICATION_SCRIPT
    runner.parent.mkdir(parents=True)
    runner.write_text("# fake runner\n")
    state = {"plan": plan, "pending": None, "reservation": None, "completed": [], "status": "ready",
             "operation_ref": "release-test", "lab_evidence": "labs", "infra_checkout": str(infra),
             "product_checkout": "/synthetic/product", "product_python": "/synthetic/python"}
    calls = []
    lease_id = "d" * 16
    candidate_digest = "sha256:" + "e" * 64
    native = {"amd64": "sha256:" + "f" * 64, "arm64": "sha256:" + "0" * 64}

    def acquire(directory, state):
        assert release.read(directory / "state.json")["pending"] == "lease"
        calls.append("acquire")
        return lease_id

    def owned(directory, state):
        assert state["reservation"] == lease_id
        return lease_id

    def create(state, tag, *flags):
        pending = release.read(tmp_path / "state.json")["pending"]
        if tag == plan["candidate"]:
            assert pending == "candidate" and flags == ("--prerelease", "--latest=false")
            calls.append("publish-candidate")
        else:
            assert tag == plan["stable"] and pending == "stable" and flags == ("--latest",)
            assert "verify-attestation" in calls and calls.count("verify-stopped") == 4
            calls.append("publish-stable")

    def run(command, **kwargs):
        if command[0] == "gh":
            assert command[1:4] == ["release", "upload", plan["candidate"]]
            assert calls[-1] == "verify-evidence"
            calls.append("upload")
            return
        image = f"ghcr.io/{plan['repository']}@{candidate_digest}"
        common = [sys.executable, str(runner), "--qualification-image", image,
                  "--output", str(tmp_path / "labs"), "--mode", mode]
        assert Path(kwargs["cwd"]) == infra
        if "--verify-evidence" in command:
            assert command == [*common, "--verify-evidence"]
            calls.append("verify-evidence")
            payload = {"accepted": verdict != "rejected", "mode": "full" if verdict == "wrong-mode" else mode,
                       "reasons": ["missing result"] if verdict == "rejected" else []}
            status = 1 if verdict in ("nonzero", "rejected") else 0
            return subprocess.CompletedProcess(command, status,
                                               "" if verdict == "invalid-json" else json.dumps(payload), "")
        assert command == [*common, "--product-checkout", state["product_checkout"],
                           "--product-python", state["product_python"], "--operation-ref", state["operation_ref"]]
        assert release.read(tmp_path / "state.json")["pending"] == "labs"
        (tmp_path / "synthetic-services").mkdir()
        release.save(tmp_path / "synthetic-services/reservation.json", {"owner": lease_id, "status": "active"})
        rehearsal.write_observation(tmp_path, "labs", state, None, release.save)
        release.save(tmp_path / "labs/runner-binding.json", {
            "mode": mode, "image": image, "infra_revision": plan["infra_commit"],
            "script_sha256": hashlib.sha256(runner.read_bytes()).hexdigest(),
        })
        for instance in rehearsal.LABS.values():
            path = tmp_path / "labs" / instance / "result.json"
            result = release.read(path)
            result["mode"] = mode
            if mode == "regression":
                result.pop("burst_scenarios")
            release.save(path, result)
        calls.append("qualify")

    def attestation(repository, tag, commit):
        assert (repository, tag, commit) == (plan["repository"], plan["candidate"], COMMIT)
        calls.append("verify-attestation")
        return release.read(tmp_path / "lab-qualification.json")

    monkeypatch.setattr(live, "verify_inputs", lambda state: None)
    monkeypatch.setattr(live, "verify_release_access", lambda plan: None)
    monkeypatch.setattr(live, "require_main", lambda plan: None)
    monkeypatch.setattr(live, "verify_previous", lambda plan: None)
    monkeypatch.setattr(live, "release_refs", lambda state: {})
    monkeypatch.setattr(live, "acquire_lease", acquire)
    monkeypatch.setattr(live, "owned_lease", owned)
    monkeypatch.setattr(live, "release_lease", lambda *args: calls.append("release-lease"))
    monkeypatch.setattr(live, "create_release", create)
    monkeypatch.setattr(live, "observe_build", lambda state, tag, prerelease: 10 if prerelease else 20)
    monkeypatch.setattr(live, "verify_candidate", lambda *args, **kwargs: (b"", candidate_digest, native))
    monkeypatch.setattr(labs, "owned_lease", owned)
    monkeypatch.setattr(labs, "verify_infra", lambda *args: None)
    monkeypatch.setattr(live, "lab_command", lambda *args, **kwargs: calls.append(args[2]))
    monkeypatch.setattr(live, "candidate_qualification", attestation)
    monkeypatch.setattr(live, "latest_release", lambda plan: plan["stable"])
    monkeypatch.setattr(live, "same_digest", lambda reference, digest: calls.append((reference, digest)))
    monkeypatch.setattr(live.subprocess, "run", run)

    if verdict != "accepted":
        with pytest.raises(RuntimeError, match="Qualification evidence"):
            live.supervise(tmp_path, state, release.PHASES, release.save, release.lab_attestation)
        held = release.read(tmp_path / "state.json")
        assert held["status"] == "held" and held["pending"] == "labs"
        assert calls == ["acquire", "publish-candidate", "qualify", "verify-stopped", "verify-stopped", "verify-evidence"]
        assert not (tmp_path / "lab-qualification.json").exists()
        return

    live.supervise(tmp_path, state, release.PHASES, release.save, release.lab_attestation)
    assert release.read(tmp_path / "state.json")["status"] == "complete"
    assert calls == ["acquire", "publish-candidate", "qualify", "verify-stopped", "verify-stopped", "verify-evidence",
                     "upload", "verify-attestation", "verify-stopped", "verify-stopped", "verify-evidence", "verify-attestation",
                     "publish-stable", ("ghcr.io/flowcool/ghostfolio-ibkr-sync:4.3.12", candidate_digest),
                     ("ghcr.io/flowcool/ghostfolio-ibkr-sync:latest", candidate_digest), "release-lease"]


@pytest.mark.parametrize("completed_readback", [False, True])
def test_live_pending_stable_uses_readback_without_resending(tmp_path, monkeypatch, completed_readback):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import release_live as live
    import release_run as release

    plan = release.make_plan(COMMIT, "v4.3.12-rc.1", "v4.3.11", PREVIOUS, "c" * 40)
    state = {"plan": plan, "pending": "stable", "reservation": "d" * 16,
             "completed": list(release.PHASES[:-1]), "status": "held", "candidate_digest": PREVIOUS}
    calls = []
    monkeypatch.setattr(live, "verify_inputs", lambda state: None)
    monkeypatch.setattr(live, "owned_lease", lambda directory, state: state["reservation"])
    monkeypatch.setattr(live, "validate_retained", lambda *args: None)
    monkeypatch.setattr(live, "live_action", lambda *args: pytest.fail("A pending stable write must not be sent"))
    monkeypatch.setattr(live, "release_lease", lambda *args: calls.append("release-lease"))

    def observed(directory, state, phase, attest):
        assert phase == "stable"
        calls.append("readback")
        if not completed_readback:
            raise RuntimeError("Stable digest still differs")
        return {"stable_digest": PREVIOUS, "latest_digest": PREVIOUS}

    monkeypatch.setattr(live, "verify_phase", observed)
    if not completed_readback:
        with pytest.raises(RuntimeError, match="still differs"):
            live.supervise(tmp_path, state, release.PHASES, release.save, release.lab_attestation)
        assert calls == ["readback"]
        assert release.read(tmp_path / "state.json")["pending"] == "stable"
    else:
        live.supervise(tmp_path, state, release.PHASES, release.save, release.lab_attestation)
        assert calls == ["readback", "release-lease"]
        assert release.read(tmp_path / "state.json")["status"] == "complete"
