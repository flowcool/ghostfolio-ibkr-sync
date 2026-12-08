## 1. Start and observe a release

- [x] 1.1 Add plan, approved start with fail-closed lab eligibility, and status in `scripts/release_run.py`. Test with `python3 -m pytest -q tests/test_release_run.py -k authorization`.

## 2. Carry one digest through the release

- [x] 2.1 Bind the candidate workflow result and both stopped lab results in the rehearsal. Verify the attestation and both tag digests with `python3 -m pytest -q tests/test_release_run.py -k qualified_promotion`.
- [x] 2.2 Persist pending actions and lab evidence pointers. Kill the supervisor during a synthetic one-shot and prove read-only recovery, retained ownership and zero resend. Test with `python3 -m pytest -q tests/test_release_run.py -k recovery`.
- [x] 2.3 Document plan, start, status and recovery in `docs/releasing.md`. Run the documented no-write rehearsal as a detached agentvm worker and check its terminal status after the launching process exits.
- [ ] 2.4 Connect the live flow to the atomic reservation once Infra and manual entry points enforce it. Prove a competing owner cannot write, including before cleanup. On a separately approved release, verify one publication and both exact stopped live results.
