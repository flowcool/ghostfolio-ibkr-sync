## MODIFIED Requirements

### Requirement: Simulation

Absent or blank `DRY_RUN` SHALL simulate and emit WARNING `DRY_RUN not set: simulation, nothing written` on every invocation, including configuration failure. After trimming and lowercasing, `1/true/yes/on` SHALL simulate; only `0/false/no/off` SHALL request live writes. Any other value SHALL fail configuration with exit 1 before any HTTP call. After rejection, only the configured Apprise Failure notification SHALL be permitted; no IBKR/Ghostfolio HTTP calls or financial writes SHALL occur. Other safety guards SHALL still apply.

Simulation SHALL run login, reads and the existing preview pipeline without activity, cash or platform writes. Failed simulations SHALL send the configured Failure notification. Successful simulations SHALL notify for required user actions under Notifications, including required token renewal and timezone correction. A deliberate clean preview alone SHALL send no notification. Existing corporate-action findings and resumption notifications remain eligible. Corporate-action evidence and state SHALL be evaluated in simulation without financial writes. Missing or unwritable corporate-action state SHALL exit 1 through the consolidated failure path. Hold failures and reviewed holds SHALL follow corporate-action-detection. With valid state and no other failure, a simulation with only reviewed holds SHALL exit 0 and log one WARNING per reviewed hold. A clean simulation with valid state retains exit 0. Existing TZ-forced notifications SHALL remain for explicit live mode.

README configuration, Docker/Compose examples, setup and the 3.0 upgrade note SHALL explain the breaking rc.2 simulation-default change and explicit false opt-in. The upgrade note SHALL warn that older images can write with absent DRY_RUN and require explicit DRY_RUN=true for rollback previews. CHANGELOG.md SHALL link to GitHub Releases as the release-history authority; it SHALL NOT duplicate current behavior instructions. Examples SHALL select simulation explicitly; instructions SHALL explain changing to false after review.

Baseline replaced: README configuration; `test_load_config_dry_run_truthy_values`. Commands below target tests to add during implementation; they are not current evidence.

#### Scenario: Live default
- **WHEN** `python3 -m pytest -q tests/test_orchestration.py -k dry_run_default` tests absent, empty and whitespace values across two invocations and invalid configuration
- **THEN** the former live default becomes simulation; each invocation emits exactly one specified WARNING.

#### Scenario: Accepted and invalid values
- **WHEN** `python3 -m pytest -q tests/test_orchestration.py -k dry_run_values` tests all eight values, mixed case, surrounding spaces and invalid input with mocked HTTP and configured/disabled Apprise
- **THEN** only false values request writes; invalid input exits 1 before any HTTP call, makes no IBKR/Ghostfolio calls or financial writes, and then dispatches one Failure notification only when Apprise is configured.

#### Scenario: Preview
- **WHEN** `python3 -m pytest -q tests/test_auth.py -k dry_run_modes` exercises default, true and explicit false with mocked HTTP
- **THEN** simulation retains login/reads and preview but sends no financial POST/PUT; false permits activity, cash and platform writes with valid prerequisites.

#### Scenario: Corporate-action runtime integration
- **WHEN** `python -m pytest -q tests/test_corporate_actions.py -k runtime_contract` runs the baseline and corporate-action variants for this requirement
- **THEN** baseline behavior remains except for the specified safety holds, persistent-state prerequisites and consolidated corporate-action notification rules; no corporate-action financial request is sent.

#### Scenario: Required-action reporting compatibility
- **WHEN** `python -m pytest -q tests -k operator_action` exercises this requirement with synthetic inputs and mocked HTTP
- **THEN** required actions emit at least WARNING and join one configured notification; financial selection, payloads, account fences and exit codes remain unchanged.

#### Scenario: Current simulation instructions
- **WHEN** `rg -n 'DRY_RUN|simulation|Releases' README.md docs/getting-started.md docs/configuration.md docs/ibkr-setup.md docs/upgrading-to-3.0.md CHANGELOG.md` runs
- **THEN** current setup instructions require deliberate write enablement, and the changelog points to Releases without contradictory runtime instructions.

### Requirement: Required user actions

Every condition requiring user intervention SHALL emit a private log at WARNING or above and enter the run's required-action summary. Classification SHALL follow the decision and evidence, not log-text matching or WARNING count. Each action SHALL identify its reason, affected scope, impact, safe next step and applicable configured file or setting. If there is no relevant file, name the service or UI to inspect. Retain existing credential and source-account redaction rules. Reporting SHALL NOT add a financial request, source request, approval, retry or permission.

The following inventory SHALL be covered without reporting itself changing conversion, import selection or exits; reconciliation changes follow activity-reconciliation:

| Condition | Required action |
|---|---|
| Review needing a choice, invalid approval, stale choice | Inspect the proposal and execution path; choose yes or reject only for the intended bound operation; profile authority is separate |
| Missing/conflicting review evidence, unqualified correction, historical maintenance | Obtain the stated proof or follow separately authorized maintenance; yes alone cannot release it |
| Uncertain financial request | Inspect preserved journal and destination proof; do not resend, delete or edit the journal |
| Unreviewed corporate-action hold or required evidence/state missing | Inspect conclusions and recover proof. A matching event review changes the run result and keeps the trades held. |
| Unverified symbol fallback or different-symbol holding conflict | Verify the destination security or correct the configured mapping |
| Manual-trade proximity needing verification or reference repair | Compare source and destination before any manual edit |
| Dividend proximity discrepancy or diagnostic item to check | Inspect the comparison; amount agreement does not authorize cleanup |
| Signed tax or reversal with zero-net/negative evidence, orphan withholding, or rejected payable event | Inspect the preserved source and destination evidence; do not invent or resend a transaction |
| Evidence-limited diagnostic representation | Read the named report limitation and its impact; no user correction is requested until a concrete source or destination action exists |
| Nonblocking corporate evidence-maintenance finding | Inspect or restore the named evidence/state file; automatic retry remains distinct from a user intervention |
| Payable source event omitted for missing, invalid or conflicting evidence | Inspect the rejection and required source fields; never invent payment or quantity |
| Missing BASE_SUMMARY | Inspect report cash configuration; disclose that cash was not updated |
| Invalid configuration, authentication, source acquisition or unsuccessful financial processing | Inspect the stated reason and configuration/service; preserve recovery fences |
| Required token renewal or timezone correction | Correct the named setting before affected live processing |
| Required notification cannot be sent | Configure or repair Apprise; use the local log without recursive notification |

Approved work awaiting a later qualified cycle SHALL be reported as deferred automatic work, not a new approval request. Future-dated events, normal exclusions, accepted rounding information, deliberate simulation and recovered retries SHALL not create a required action by themselves. Representation limits SHALL explain their impact without asking for an impossible correction. An informational limitation SHALL not enter the required-action summary unless the implementation names a concrete user action and an observable resolution condition. A required action SHALL name the evidence that proves resolution; a repeated diagnostic limitation SHALL remain visible as information when no such action exists.

Re-evaluate relevant action evidence from the acquired reports and existing destination/review state, including events already skipped as duplicates. An unresolved mapping or review action SHALL not vanish merely because an import completed earlier. Add no broker request. Only the grouped notification delivery state under Notifications is permitted. Missing current evidence SHALL NOT be described as resolution. Retained review/state findings SHALL keep their visibility. State coverage limits without certifying unobserved lifetime history.

Baseline: app.py, sync.py, activity_review.py and diagnostics.py already emit operator instructions; tests/test_finalize.py treats ordinary successful warnings as silent. Commands specify future acceptance.

#### Scenario: Decision inventory and unchanged financial behavior
- **WHEN** `python -m pytest -q tests -k operator_action_inventory` exercises the listed conditions, duplicate observations, two accounts, later deduplicated runs, recovered retries and deferred approved work
- **THEN** every required action has a reason and safe instruction at WARNING or above; only actual required actions enter repeated reminders; coverage limits remain explicit; original requests, payloads, approvals, fences and exits remain unchanged.

### Requirement: Final operational result

Every completed cycle SHALL distinguish `success`, `success with user action required`, and `failure`, with exit status based on processing and evidence. A cycle with only automatic deferred work or an evidence limitation that has no user-resolvable action SHALL remain `success` and SHALL report that fact separately. Failure SHALL take priority and retain its action details. The result SHALL use ERROR for failure, WARNING for action-only success and INFO for clean success. Separately report proven accepted imports or simulated proposals, duplicate skips, unique review-held source events, other justified holds, deferred automatic work and cash outcomes per account. Unknown counts SHALL read `unavailable`, never zero. Label overlapping decisions; do not add them into a false reconciliation total. Proposal count SHALL not stand for held-event count.

Cash outcomes SHALL distinguish simulated, request reported successful, not updated and uncertain/failed outcomes, using existing evidence. A successful request SHALL NOT be described as independent balance readback. No new financial readback is introduced. Cash success SHALL not imply held activities were imported. Show notification outcome alongside the cycle result without claiming device delivery. Early failures SHALL report unavailable fields honestly. Count corporate-action holds under corporate-action-detection. Show reviewed holds as active with one WARNING line per hold. They SHALL add no failure and SHALL permit exit 0 when nothing else fails. Preserve actual selection, cash and write failures and their exit status.

Baseline replaced: app.py emits `Sync complete` for pending-review holds. The 2026-10-27 production log separately reports 68 held events, zero new imports and cash success.

#### Scenario: Held activities with independent cash
- **WHEN** `python -m pytest -q tests/test_orchestration.py tests/test_finalize.py -k operator_action_result` exercises review holds with successful cash, simulation, missing cash, uncertain writes and early configuration failure
- **THEN** status and independent outcomes match the evidence, never claim readback or complete import, include delivery status, and preserve exits and financial requests.

Separately report conforming identities, confirmed manual/profile corrections, comment migrations, profile deferrals and rejected associations. Count unique events and corrected targets separately from pairs. A rejected pair SHALL NOT count as an import or accepted identity. Simulation reports would-correct counts only.

#### Scenario: Profile result counts
- **WHEN** `python -m pytest -q tests/test_activity_reconciliation.py -k profile_execution` exercises mixed outcomes
- **THEN** counts and authority match observed outcomes without false disjoint totals or simulated completion.

#### Scenario: Trade holds and independent failures
- **WHEN** `python -m pytest -q tests/test_orchestration.py tests/test_finalize.py -k corporate_hold_result` checks unreviewed and reviewed holds alongside independent failures
- **THEN** an unreviewed hold contributes one failure record. A matching review keeps the hold active and reports one WARNING for it. Independent failures still fail the run and retain their failure notification.
