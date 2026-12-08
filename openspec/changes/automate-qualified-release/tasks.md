## 1. Start and observe a release

- [ ] 1.1 Add plan, approved start and status in `scripts/release_run.py`. Test with `python3 -m pytest -q tests/test_release_run.py -k authorization`.

## 2. Carry one digest through the release

- [ ] 2.1 Bind the candidate workflow result and the two stopped lab results. Publish the verified qualification and check the matching stable and latest digests. Test with `python3 -m pytest -q tests/test_release_run.py -k qualified_promotion`.
- [ ] 2.2 Persist pending actions and recover from interruption without resending uncertain writes. Test with `python3 -m pytest -q tests/test_release_run.py -k recovery`.
- [ ] 2.3 Document plan, start, status and recovery in `docs/releasing.md`. Run the documented no-write rehearsal as a detached agentvm worker and check its terminal status after the launching process exits.
