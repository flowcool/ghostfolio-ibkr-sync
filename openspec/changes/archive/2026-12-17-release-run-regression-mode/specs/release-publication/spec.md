## ADDED Requirements

### Requirement: Approved qualification mode for automated releases

The automated release plan SHALL default to `full`. A schema 1 plan with no lab
mode SHALL mean `full`. An explicit `regression` selection SHALL require a
pinned Infra revision, the prior full qualification revision, immutable digest
and evidence reference, and the maintainer's scope decision reference.
The scope decision SHALL record the cumulative review and the reason it can
reuse that proof under the activity correction review spec. Approval SHALL bind
the mode and references through the SHA-256 hash of the exact plan file.
Missing or invalid inputs SHALL refuse regression.

#### Scenario: Regression requires an explicit and complete plan

- **WHEN** `python -m pytest -q tests/test_release_run.py -k qualification_plan` checks default, earlier and regression plans
- **THEN** the worker accepts a complete regression plan and hashes its exact bytes. It refuses regression with missing inputs. Default and earlier plans select full qualification.

### Requirement: Verify automated lab evidence before attestation

The release worker SHALL use the pinned Infra runner to qualify the exact
candidate in both labs with the approved mode. Before attestation, the worker
SHALL verify retained evidence with the same runner, mode and candidate digest.
The worker SHALL require an accepted verdict and both stopped lab results.
Full mode SHALL still require the full correction chain metrics. The worker
SHALL hold the release if the evidence is missing, rejected, or bound to a
different mode. The public qualification record SHALL retain its existing
schema and exact candidate and evidence hashes.

#### Scenario: The worker attests only evidence for the selected mode

- **WHEN** `python -m pytest -q tests/test_release_run.py -k live_worker` supplies valid evidence and rejected or mismatched verdicts through mocked commands
- **THEN** the worker passes the plan mode and exact candidate digest to both runner calls. An accepted run can attest both stopped labs. A failed verification holds the release before attestation and stable publication.
