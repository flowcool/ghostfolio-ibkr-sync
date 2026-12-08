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
