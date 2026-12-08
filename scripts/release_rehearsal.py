"""Isolated fake GitHub, registry and lab services for a release rehearsal."""

import hashlib
import json
import os
from pathlib import Path

LABS = {'empty': 'a-ghostfolio-lab', 'golden': 'a-ghostfolio-lab-golden'}


def fake_digest(value):
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()


def write_observation(directory, phase, state, expected, save):
    plan = state["plan"]
    proof = directory / "synthetic-services" / (phase + ".json")
    if phase == "candidate":
        candidate = plan["candidate"]
        native = {arch: fake_digest(candidate + arch) for arch in ("amd64", "arm64")}
        index = {
            "schemaVersion": 2,
            "manifests": [
                {"digest": digest, "platform": {"os": "linux", "architecture": arch}}
                for arch, digest in native.items()
            ],
        }
        index_path = proof.parent / "release-manifest.json"
        save(index_path, index)
        digest = "sha256:" + hashlib.sha256(index_path.read_bytes()).hexdigest()
        observed = {
            "event": "release", "workflow": "release-image.yml", "run_id": 1,
            "tag": candidate, "commit": plan["commit"], "conclusion": "success",
            "digest": digest, "native": native,
            "signature": {"tag": candidate, "digest": digest, "status": "synthetic-pass"},
        }
    elif phase == "labs":
        for key, instance in LABS.items():
            if json.loads((proof.parent / "reservation.json").read_bytes()) != {
                "owner": state["reservation"], "status": "active",
            }:
                raise ValueError("Lab ownership changed before a rehearsal write")
            output = directory / "labs" / instance
            output.mkdir(mode=0o700, parents=True, exist_ok=True)
            save(output / "result.json", {
                "instance": instance, "status": "PASS", "broker_requests": 0,
                "image": "ghcr.io/" + plan["repository"] + "@" + state["candidate_digest"],
                "revision": plan["commit"], "operation_ref": state["operation_ref"],
                "original_activities_preserved": 0 if key == "empty" else 1018,
                "burst_scenarios": {
                    "burst": {"status": "PASS", "accounts": 1, "first_run_puts": 30,
                              "gap_min_seconds": 28.1, "chain_max_seconds": 5.5, "repeat_writes": 0},
                    "multi-account": {"status": "PASS", "accounts": 2, "first_run_puts": 30,
                                      "gap_min_seconds": 28.1, "chain_max_seconds": 10.1, "repeat_writes": 0},
                    "uncertainty": {"status": "PASS", "attempted_puts": 16, "confirmed_before_stop": 15,
                                    "recovered_without_resend": True, "further_puts_after_uncertainty": 0,
                                    "repeat_writes": 0},
                },
            })
        save(directory / "labs" / "cleanup-result.json", {
            "status": "PASS", "scenario_failure": False, "instances": list(LABS.values()),
        })
        observed = {"lease": state["reservation"], "stopped": list(LABS.values())}
    elif phase == "attestation":
        observed = expected
    else:
        observed = {
            "event": "release", "workflow": "release-image.yml", "run_id": 2,
            "tag": plan["stable"], "commit": plan["commit"], "conclusion": "success",
            "stable_digest": state["candidate_digest"], "latest_digest": state["candidate_digest"],
            "latest_tag": plan["stable"],
        }
    save(proof, observed)


def reserve(directory: Path, state):
    """Simulated reservation. This function has access only to the fixture directory."""
    reservation = directory / "synthetic-services" / "reservation.json"
    fd = os.open(reservation, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump({"owner": state["reservation"], "status": "active"}, stream)
        stream.flush()
        os.fsync(stream.fileno())
