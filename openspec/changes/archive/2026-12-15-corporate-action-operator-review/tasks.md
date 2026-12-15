# Tasks

Use synthetic Flex reports and mocked HTTP for these checks.

## 1. Hold the underlying security

- [x] 1.1 Apply source account and underlying ISIN holds in `corporate_actions.py`, `app.py` and `activity_review.py`. Cover listed trades, proven aliases and the account-wide fallback from Conservative import holds and evidence-based release. Run `python -m pytest -q tests/test_corporate_actions.py -k receivable_scope`.
- [x] 1.2 Skip automatic proof reads and source-chain calculation for temporary instruments in `corporate_actions.py` and `app.py`. Remove the duplicate history calculation. Cover the temporary instrument and supported native split scenarios. Run `python -m pytest -q tests/test_corporate_actions.py -k 'temporary_instrument_proof or native_forward_split or conclusions'`.

## 2. Read evidence and report holds

- [x] 2.1 Update the official date evidence reader in `corporate_actions.py`. Cover HTTPS queries, rejected userinfo and fragments, and document confinement. Document the directory and URL rules in `docs/corporate-actions.md`. Run `python -m pytest -q tests/test_corporate_actions.py -k evidence_paths`.
- [x] 2.2 Apply version 1 operator review and count each unresolved hold once in `corporate_actions.py`, `app.py` and `outcome.py`. Cover matching and stale hashes, retained rows, overlapping holds, simulation, notifications and independent failures. Document the version 1 example and warning behavior in `docs/corporate-actions.md`. Run `python -m pytest -q tests/test_corporate_actions.py tests/test_orchestration.py tests/test_finalize.py -k 'corporate_operator_review or corporate_hold_result'`.
