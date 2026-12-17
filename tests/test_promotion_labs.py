import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
_spec = importlib.util.spec_from_file_location(
    "promote_release_image_labs", Path(__file__).resolve().parents[1] / "scripts/promote_release_image.py")
promotion = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(promotion)

COMMIT = "a" * 40
LAB = {"status": "PASS", "cleanup": "stopped", "evidence_sha256": "d" * 64}


def record(labs):
    return {"schema": 1, "repository": "o/r", "rc_tag": "v1.0.0-rc.1", "commit": COMMIT,
            "digest": "sha256:" + "e" * 64,
            "native": {"amd64": "sha256:" + "b" * 64, "arm64": "sha256:" + "c" * 64},
            "labs": labs}


@pytest.mark.parametrize("labs", [{"empty": dict(LAB)}, {"empty": dict(LAB), "golden": dict(LAB)}])
def test_empty_lab_qualifies_with_or_without_golden(labs):
    # Florent 2026-12-17: n1/n2 qualify on the empty lab; Golden is optional.
    value = record(labs)
    assert promotion.qualification(value, "o/r", "v1.0.0-rc.1", COMMIT) == value


@pytest.mark.parametrize("labs", [{}, {"golden": dict(LAB)}, {"empty": dict(LAB), "other": dict(LAB)},
                                  {"empty": dict(LAB, status="FAIL")}])
def test_missing_empty_or_unknown_lab_refuses(labs):
    with pytest.raises(RuntimeError):
        promotion.qualification(record(labs), "o/r", "v1.0.0-rc.1", COMMIT)
