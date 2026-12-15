## MODIFIED Requirements

### Requirement: Simulation

Absent or blank `DRY_RUN` SHALL simulate and emit WARNING `DRY_RUN not set: simulation, nothing written` on every invocation, including configuration failure. After trimming and lowercasing, `1/true/yes/on` SHALL simulate; only `0/false/no/off` SHALL request live writes. Any other value SHALL fail configuration with exit 1 before any HTTP call. After rejection, only the configured Apprise Failure notification SHALL be permitted; no IBKR/Ghostfolio HTTP calls or financial writes SHALL occur. Other safety guards SHALL still apply.

Simulation SHALL run login, reads and the existing preview pipeline without activity, cash or platform writes. Failed simulations SHALL send the configured Failure notification. Successful simulations SHALL notify for required user actions under Notifications, including required token renewal and timezone correction. A deliberate clean preview alone SHALL send no notification. Existing corporate-action findings and resumption notifications remain eligible. Corporate-action evidence and state SHALL be evaluated in simulation without financial writes. Missing or unwritable corporate-action state and unresolved corporate-action holds SHALL exit 1 through the consolidated failure path. A residual hold after verified manual reconciliation SHALL follow corporate-action-detection reporting. It can exit 0 with a warning when no other failure occurs. A clean simulation with valid state retains exit 0. Existing TZ-forced notifications SHALL remain for explicit live mode.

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
- **THEN** required actions emit at least WARNING and join one configured notification. Reporting itself changes no financial selection, payload, account fence or exit code.

#### Scenario: Current simulation instructions
- **WHEN** `rg -n 'DRY_RUN|simulation|Releases' README.md docs/getting-started.md docs/configuration.md docs/ibkr-setup.md docs/upgrading-to-3.0.md CHANGELOG.md` runs
- **THEN** current setup instructions require deliberate write enablement, and the changelog points to Releases without contradictory runtime instructions.

#### Scenario: Simulation reports the corporate-action decision
- **WHEN** `python -m pytest -q tests/test_orchestration.py tests/test_finalize.py -k corporate_hold_result` runs unresolved proof, verified manual reconciliation with residual held candidates, and missing state in simulation
- **THEN** simulation follows the corporate-action exit and notification rules and performs no financial write.

### Requirement: Final operational result

Every completed cycle SHALL distinguish `success`, `success with user action required`, and `failure`, with exit status based on the applicable processing and evidence rules. A cycle with only automatic deferred work or an evidence limitation that has no user-resolvable action SHALL remain `success` and SHALL report that fact separately. Failure SHALL take priority and retain its action details. The result SHALL use ERROR for failure, WARNING for action-only success and INFO for clean success. Separately report proven accepted imports or simulated proposals, duplicate skips, unique review-held source events, other justified holds, deferred automatic work and cash outcomes per account. Unknown counts SHALL read `unavailable`, never zero. Label overlapping decisions; do not add them into a false reconciliation total. Proposal count SHALL not stand for held-event count.

Cash outcomes SHALL distinguish simulated, request reported successful, not updated and uncertain/failed outcomes, using existing evidence. A successful request SHALL NOT be described as independent balance readback. No new financial readback is introduced. Cash success SHALL not imply held activities were imported. Show notification outcome alongside the cycle result without claiming device delivery. Early failures SHALL report unavailable fields honestly. For corporate actions, count only the distinct failures defined by corporate-action-detection. Report residual corporate-action holds after verified manual reconciliation as warnings. If there are no other failures, these warnings use exit 0. Preserve independent account processing and cash outcomes.

Baseline replaced: app.py emits `Sync complete` for pending-review holds. The 2026-10-27 production log separately reports 68 held events, zero new imports and cash success.

#### Scenario: Held activities with independent cash
- **WHEN** `python -m pytest -q tests/test_orchestration.py tests/test_finalize.py -k operator_action_result` exercises review holds with successful cash, simulation, missing cash, uncertain writes and early configuration failure
- **THEN** status and independent outcomes match the evidence, never claim readback or complete import, include delivery status, and preserve exits and financial requests for the review holds.

Separately report conforming identities, confirmed manual/profile corrections, comment migrations, profile deferrals and rejected associations. Count unique events and corrected targets separately from pairs. A rejected pair SHALL NOT count as an import or accepted identity. Simulation reports would-correct counts only.

#### Scenario: Profile result counts
- **WHEN** `python -m pytest -q tests/test_activity_reconciliation.py -k profile_execution` exercises mixed outcomes
- **THEN** counts and authority match observed outcomes without false disjoint totals or simulated completion.

#### Scenario: Corporate-action failure accounting
- **WHEN** `python -m pytest -q tests/test_orchestration.py tests/test_finalize.py -k corporate_hold_result` exercises a corporate-action hold alone, a separate failed write, and a residual hold after manual reconciliation
- **THEN** the corporate-action hold contributes one failure. The write failure still appears independently. The residual hold remains visible without marking the account or cycle as failed by itself.
