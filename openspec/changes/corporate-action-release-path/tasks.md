# Tasks

These tasks use the recommendations in [proposal.md](proposal.md). Implement them after approval.

## 1. Hold the underlying security

- [ ] 1.1 Apply the account and underlying-ISIN scope to both import and review in `corporate_actions.py`, `app.py` and `activity_review.py`. Cover Conservative import holds and evidence-based release, scenario Hold follows the underlying security and its aliases. Replay the sanitized Spigen row with `python -m pytest -q tests/test_corporate_actions.py -k receivable_scope`.

## 2. Verify evidence and release later trades

- [ ] 2.1 Read version 1 and version 2 inputs from the private evidence directory. Validate URL, path and digest together in `corporate_actions.py`. Cover Confined corporate-action evidence documents, scenario Official URL and evidence file confinement. Run `python -m pytest -q tests/test_corporate_actions.py -k release_evidence_paths`.
- [ ] 2.2 Verify the bound reconciliation and persist its originals before release. Refresh the destination balance and apply the checkpoint to import and review in `corporate_actions.py`, `app.py` and `activity_review.py`. Cover Operator proof for a manually reconciled event, scenario Release requires current evidence as well as a bound operator record. Run `python -m pytest -q tests/test_corporate_actions.py -k manual_release`.
- [ ] 2.3 Link the receivable to proved settlement and exclude its exact rows from import and review. Skip receivable automatic proof and remove the duplicate history calculation in `corporate_actions.py`, `app.py` and `activity_review.py`. Cover Receivable and listed-share conversion, scenario Spigen entitlement and hypothetical later listing. Run `python -m pytest -q tests/test_corporate_actions.py -k 'receivable_conversion or native_forward_split or conclusions'`.

## 3. Report the result and explain recovery

- [ ] 3.1 Record each unresolved hold once and group residual warnings. Preserve independent failures in `app.py`, `corporate_actions.py` and `outcome.py`. Cover Consolidated corporate-action reporting, Simulation and Final operational result, scenarios selected by `corporate_hold_result`. Run `python -m pytest -q tests/test_orchestration.py tests/test_finalize.py -k corporate_hold_result`.
- [ ] 3.2 Explain evidence, simulation, notifications and rollback in `docs/corporate-actions.md`. Cover Confined corporate-action evidence documents. Use the documented version 2 example in `python -m pytest -q tests/test_corporate_actions.py -k 'release_evidence_paths or manual_release'` and check the existing README link.
