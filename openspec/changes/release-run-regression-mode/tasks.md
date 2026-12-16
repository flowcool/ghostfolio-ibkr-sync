## 1. Release qualification

- [x] 1.1 Record the qualification mode and regression proof references in the approved plan. Check plan compatibility and refusal with `python -m pytest -q tests/test_release_run.py -k qualification_plan`. Update `scripts/release_run.py` and `tests/test_release_run.py`.
- [x] 1.2 Run and verify the selected mode before attestation. Document the release options. Check the worker with `python -m pytest -q tests/test_release_run.py -k live_worker`. Update `scripts/release_labs.py`, `scripts/release_live.py`, `scripts/release_run.py`, `tests/test_release_run.py`, and `docs/releasing.md`.
