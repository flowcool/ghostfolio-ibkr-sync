## MODIFIED Requirements

### Requirement: Verified correction and dependent import state

Before each dispatch, fresh unredacted destination evidence SHALL match the manually approved or freshly profile-authorized source/target context and unchanged reference occupancy. Require a complete source event in the current report and current destination ownership. The request SHALL include only fields accepted by the qualified update API. No raw GET response SHALL be sent as a PUT. Existing authentication, host validation, redirect rejection and credential protection SHALL apply.

Before the request, durably record its intent, full before/after evidence and manual or profile authority in the journal. Profile authority SHALL include the selected profile, policy version and exact eligibility inputs. Match tolerances SHALL NOT weaken expected-after or preserved-field verification. After the request, readback SHALL prove every approved value and every preserved destination field. A successful status alone SHALL NOT confirm completion. Changes to numeric values or UTC instants, changed owner/account, tags, unsupported profile effects or financial differences SHALL fail verification. Equivalent numeric and timestamp representations defined above SHALL NOT fail verification. Comments and preserved note text SHALL remain exact; trimming is not an equivalent representation. Only confirmed corrections SHALL affect real holdings/identity state. Rebuild that state before ordinary selection and sales checks; replacement of a BUY SHALL NOT add its full quantity a second time.

A known or uncertain correction failure SHALL stop the whole financial run after
the first dispatched correction that cannot be confirmed. The connector SHALL
retain the pending journal entry, the account fence, the approved proposal and
all later deferred proposals. Earlier confirmed corrections SHALL remain
explicit. No later correction, import, cash or platform write SHALL be sent in
that run. A later run SHALL inspect the unresolved journal before any financial
write. An unresolved journal entry SHALL stop the whole financial run on later
runs, including when its destination account is no longer configured.
No resend is allowed.

Pending proposals alone SHALL warn without failing the account. Those requiring intervention SHALL join the repeated consolidated notification under connector-runtime. Manual approvals and automatic work deferred after an unresolved correction SHALL not request another approval. Automatic work SHALL be freshly re-evaluated next run, never treated as retained user consent. Correction failures SHALL enter the existing single Failure summary without financial details.

Manual, automatic and comment-only corrections SHALL apply every currently
eligible approved or profile-authorized proposal in one connector run, across
all configured accounts. There SHALL be no per-run correction count cap.
Each next correction SHALL wait at least twenty-eight seconds after the previous
confirmed correction. Each PUT SHALL complete bounded exact readback before
the next PUT. No ENV setting SHALL lower the delay or add a correction count
cap. There SHALL be no additional run duration bound. Existing process-level
and request timeouts remain unchanged. Simulation SHALL preview every eligible
correction without consuming approvals. Queue position SHALL describe execution
order; currently eligible work SHALL have one remaining eligible run.

Stable promotion SHALL require the exact signed release candidate to pass the
versioned empty first-install and golden upgrade lab tests. Both tests SHALL
run the installed connector with synthetic input. Prove exact readback, repeat
without duplicate writes, preservation of existing golden data and stopped
cleanup. Retain the results for the same digest, then promote that digest
without rebuilding. Mocks SHALL NOT replace these tests.

Run the full correction scenarios by default. A release may use the shorter
regression run and reuse full correction proof only after a maintainer reviews
all changes since the last fully qualified revision. Confirm that financial
rules, identity, authorization, transport, write order, pacing, exact readback,
journal and recovery behavior remain equivalent. A base image security patch
may qualify when package and runtime compatibility checks support that review.
Run the full scenarios for a change that affects these contracts, for a major
runtime change, or if the relevant changes or proof are uncertain.

The shorter run SHALL use an explicit mode of the versioned Infra runner.
The release path SHALL verify the selected mode and both exact-candidate
results before attestation. Record the full qualification's revision, digest
and evidence, the reviewed change, and the reason it can reuse that proof.
Keep the full scenarios until the runner and release path support these
checks. Existing exact-digest proof and publication approval remain required.

In the full scenarios, each lab SHALL prove a chain of at least thirty
corrections in one account and across two accounts. Every request gap SHALL be
at least D=28 seconds. Every request-bound market-data and portfolio-cache
completion chain SHALL complete within D/1.5 seconds. Exact readback SHALL
precede each next PUT. An injected uncertainty at position k SHALL stop all
later financial writes without resend and retain journal v3 and later approvals.

Ghostfolio image and version SHALL NOT be qualification dimensions. Record the
observed version as information. A destination image or version change SHALL
NOT invalidate qualification. If a future background chain exceeds D, exact
readback and stop-on-uncertainty SHALL still protect data. A new connector
release SHALL raise D when the lab margin no longer passes.

#### Scenario: Exact update acceptance and account fencing
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_acceptance` mocks successful, normalized, redirected, rejected and partial correction sequences across two accounts
- **THEN** only exact readback confirms updates, a failed or uncertain correction stops the whole financial run, confirmed earlier rows stay recorded, and the pending account fence remains with the existing single failure notification.

#### Scenario: Qualified correction execution budget
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_execution_chain` exercises 1, 5 and 32 approved corrections with delayed destination updates
- **THEN** all corrections dispatch in one run, exact readback precedes each next PUT, D=28 seconds is preserved, simulation previews all corrections, and restart sends no correction again.

#### Scenario: Corrected holdings before later sales
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_holdings` corrects BUY/SELL quantities or symbols before selecting later trades
- **THEN** positions and reference indexes reflect replacement effects once, no corrected event is imported again, and subsequent sales use verified refreshed holdings.

#### Scenario: Review actions do not change correction authority
- **WHEN** `python -m pytest -q tests/test_activity_review.py -k operator_action_review` covers pending, blocked, historical, uncertain and deferred proposals
- **THEN** required intervention notifies without authorizing corrections; automatic deferral does not request another approval.

#### Scenario: Burst budget and shared account ceiling
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_execution_chain` approves corrections across two accounts
- **THEN** all eligible corrections execute with the same fixed delay and exact readback; an uncertainty in either account stops all later financial writes.

#### Scenario: First uncertainty stops the financial run

- **WHEN** the first dispatched correction stays in the before/unknown state
  after bounded recovery
- **THEN** exactly one PUT is sent, the v3 journal remains pending, later
  corrections remain approved and deferred, no later account import or cash PUT
  is sent, and the completed run uses the existing single redacted failure
  notification.

#### Scenario: Release qualification matches the changed behavior

- **WHEN** the versioned Infra `qualify_ibkr_corrections.py` runs the explicit regression mode documented in `docs/releasing.md` for a candidate with a reviewed change and valid prior full proof
- **THEN** both labs prove the installed candidate's regression, exact readback, repeat, preservation and stopped cleanup. The release evidence names the exact candidate and the earlier full proof. The result does not claim that the candidate ran the full chains.

#### Scenario: Full correction proof remains the default

- **WHEN** the versioned Infra `qualify_ibkr_corrections.py` runs without a scope selection for a change with affected or uncertain correction behavior
- **THEN** both labs must pass the full chains and the injected failure and recovery checks for the exact candidate before promotion.
