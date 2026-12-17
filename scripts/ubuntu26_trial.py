"""Run release checks against a loopback registry and simulated GitHub release state."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import recover_release_image as recovery
import verify_release_image as validation

REGISTRY = "localhost:5000/trial/connector"
REPOSITORY = os.environ["GITHUB_REPOSITORY"].lower()
IMAGE = "ghcr.io/" + REPOSITORY
CANDIDATE = "v99.0.0-rc.1"
STABLE = "v99.0.0"
REFERENCES = {
    CANDIDATE[1:]: "trial-candidate",
    STABLE[1:]: "trial-recovered",
    "latest": "trial-current",
}


def local_argument(argument):
    if argument.startswith(IMAGE + "@"):
        return REGISTRY + argument[len(IMAGE):]
    if argument.startswith(IMAGE + ":"):
        return REGISTRY + ":" + REFERENCES[argument[len(IMAGE) + 1:]]
    return argument


def docker(*args):
    return subprocess.check_output(["docker", "buildx", "imagetools", *args])


def recover_disposable():
    promotion = recovery.promotion
    artifact_dir = Path(os.environ["RUNNER_TEMP"], "native")
    native = [(artifact_dir / (arch + ".digest")).read_text() for arch in ("amd64", "arm64")]
    candidate = REGISTRY + ":trial-candidate"
    current = REGISTRY + ":trial-current"
    docker("create", "--tag", candidate, *(REGISTRY + "@" + digest for digest in native))
    docker("create", "--tag", current, REGISTRY + "@" + native[0])
    raw = docker("inspect", "--raw", candidate)
    expected = "sha256:" + hashlib.sha256(raw).hexdigest()
    previous = "sha256:" + hashlib.sha256(docker("inspect", "--raw", current)).hexdigest()
    assert expected != previous
    revision = os.environ["GITHUB_SHA"]
    record = {
        "repository": REPOSITORY,
        "commit": revision,
        "digest": expected,
        "native": {
            arch: validation.native_manifest_digest(json.loads(raw), arch)
            for arch in ("amd64", "arm64")
        },
    }

    draft = {
        "id": 2, "tag_name": STABLE, "target_commitish": revision, "body": "Trial",
        "name": STABLE, "draft": True, "prerelease": False, "published_at": None,
    }
    published = {**draft, "draft": False, "published_at": "2026-12-17T00:00:00Z"}
    actions = []

    def fixture_api(path, *args):
        endpoint = path.removeprefix(f"repos/{REPOSITORY}/")
        if not args:
            if endpoint == "releases?per_page=20":
                return [draft]
            if endpoint == "releases/2":
                return draft
            if endpoint == "releases/latest":
                return published if "releases/2" in actions else {"id": 1, "tag_name": "v98.0.0"}
        if endpoint in ("git/tags", "git/refs", "releases/2"):
            actions.append(endpoint)
            return published if endpoint == "releases/2" else {"sha": revision}
        raise AssertionError((path, args))

    actual_run = subprocess.run
    actual_output = promotion.output

    def isolated_run(command, **kwargs):
        if command[0] == "docker":
            return actual_run([local_argument(arg) for arg in command], **kwargs)
        if command[0] == "cosign":
            assert command[-1] == IMAGE + "@" + expected
            print("Simulated qualified signature verification", flush=True)
            return subprocess.CompletedProcess(command, 0)
        if command[:3] == ["git", "merge-base", "--is-ancestor"]:
            return actual_run(["git", "merge-base", "--is-ancestor", revision, "HEAD"], **kwargs)
        if command[:3] == ["git", "worktree", "add"]:
            Path(command[-2]).symlink_to(Path.cwd(), target_is_directory=True)
            return subprocess.CompletedProcess(command, 0)
        if command == ["git", "fetch", "origin", "--tags"] or command == [
            sys.executable, "scripts/release_image.py", "--registry",
        ]:
            return subprocess.CompletedProcess(command, 0)
        raise AssertionError(command)

    def isolated_output(*args):
        if args == ("git", "tag", "--list", STABLE):
            return b""
        if args[0] == "gh" and args[-2:] == ("--jq", ".tag_name"):
            return fixture_api(args[2])["tag_name"].encode()
        if args[0] == "docker":
            return actual_output(*(local_argument(arg) for arg in args))
        raise AssertionError(args)

    env = {
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GH_TOKEN": "fixture",
        "RECOVERY_TAG": STABLE,
        "RECOVERY_DIGEST": expected,
        "RECOVERY_PREVIOUS_DIGEST": previous,
    }
    selected = (STABLE, STABLE[1:], CANDIDATE, record)
    with (
        patch.dict(os.environ, env),
        patch.object(recovery, "api", fixture_api),
        patch.object(recovery, "release_candidate_commits", return_value={CANDIDATE: revision}),
        patch.object(recovery, "registry_version_absent"),
        patch.object(promotion, "candidate_qualification", return_value=record),
        patch.object(promotion, "plan", return_value=selected),
        patch.object(promotion, "output", isolated_output),
        patch.object(subprocess, "run", isolated_run),
    ):
        recovery.recover()

    assert actions == ["git/tags", "git/refs", "releases/2"]
    assert json.loads(Path("tmp/recovery/result.json").read_text())["status"] == "PASS"
    assert docker("inspect", "--raw", REGISTRY + ":trial-recovered") == raw
    assert docker("inspect", "--raw", current) == raw
    print(f"PASS: recovered both native images without a rebuild, exact index {expected}")


if sys.argv[1:] == ["native"]:
    actual_run = subprocess.run

    def local_run(command, **kwargs):
        assert command[0] == "docker"
        return actual_run([local_argument(arg) for arg in command], **kwargs)

    with patch.object(subprocess, "run", local_run):
        validation.verify(IMAGE, os.environ["NATIVE_DIGEST"], os.environ["ARCH"])
elif sys.argv[1:] == ["recovery"]:
    recover_disposable()
else:
    raise SystemExit("Expected native or recovery")
