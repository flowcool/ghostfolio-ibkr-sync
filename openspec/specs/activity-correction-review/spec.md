# activity-correction-review Specification

## Purpose
Let an operator approve exact IBKR activity corrections in a persistent YAML file. Apply approved one-to-one replacements during normal runs, with readback and a private recovery journal.

## Requirements

### Requirement: Optional persistent review file

`ACTIVITY_REVIEW_FILE` SHALL enable review only when its ENV value is nonblank. The path SHALL name a regular YAML file in a persistent writable directory. A missing file SHALL be created after valid input acquisition. A missing parent, unreadable existing file, invalid schema or unsafe path SHALL NOT be treated as an empty review. No existing file SHALL be cleared as recovery from a parse error.

When disabled, the connector SHALL create no review file or journal and send no correction requests. Existing import selection, cash handling and diagnostic behavior SHALL remain unchanged. Identity reading SHALL still support comments produced by an earlier enabled run.

The review SHALL publish compact schema 3 as one operator YAML. It SHALL contain a summary, keyed groups, keyed `reference_updates` and keyed `activity_corrections`. The first proposal section SHALL contain comment-only operations. Derive the section from rebuilt operation fields. Show stable key, evidence revision, source event, destination activity, readable security/type, execution path, match evidence, profile authority, status, relevant current/proposed fields and `decision`. Association evidence SHALL distinguish recognized v2 identity, legacy alias, manual proximity and profile match. Blocking SHALL be a separate status, not a replacement for association evidence. No confidence label SHALL authorize a request.

Show full current/proposed connector comments and every exact changed value. Show observed differences even when execution is blocked. Keep diagnostic differences separate from operation fields, so a comment-only migration never approves the remaining date or financial changes. Retain exact common values needed for a decision, normalized gross, separate fees and date context. Do not repeat full account, platform, asset metadata or snapshots in each operator entry. Store complete exact evidence in private internal state. Values SHALL be plain English and exact decimal text. Formatted totals SHALL NOT replace exact changed values.

The summary SHALL distinguish unique source events, destination activities and candidate counts. Include actual outcomes, selected profile and simulation status. Show conforming activities as compact counts with keyed drill-down records in this same file. Group records SHALL name their member keys and distinct totals. Each blocked record SHALL name conflicting activity/event IDs, observed evidence or missing proof, held scope and a concrete action. Do not invent a conflict counterparty when none is known. Do not generate HTML or require another operator decision file.

Schemas 1/2 SHALL remain readable. Import their full evidence, clear approvals once and publish schema 3. Never manufacture a rejection from a legacy non-yes value. Keep pending journal formats and fences readable. Old readers SHALL refuse schema 3. Missing or mismatched internal state SHALL NOT be interpreted as empty. Missing state is allowed only during first initialization from valid fresh inputs or an intact legacy file. Unknown keys, invalid bindings and duplicate YAML keys SHALL remain errors. Exclude credentials.

#### Scenario: Opt-in and invalid file
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_config` runs with unset/blank paths, a new valid path, an unreadable file, invalid YAML and missing parent
- **THEN** disabled runs retain their baseline, a valid path creates the review, and invalid existing state is preserved with ERROR and no affected-account financial writes.

#### Scenario: Compact migration and displayed evidence
- **WHEN** `python -m pytest -q tests/test_activity_reconciliation.py -k compact_review` migrates schemas 1/2 with unresolved journal v1, renders schema 3, tests previous-generation lag and unknown mismatch, edits decisions, corrupts state and rebuilds with cooldown
- **THEN** old approvals clear once, journals remain recoverable, blocked differences and group causes stay visible, exact proposed comments remain readable and metadata duplication leaves the operator view.

### Requirement: Source events and candidate selection

Review SHALL cover supported BUY, SELL and DIVIDEND events. A trade SHALL be one source-account/tradeID event. A dividend SHALL be one source-account/actionID event after the complete existing cash, withholding and quantity validations. Several cash portions of that same action SHALL retain the current proven conversion. Separate fills or actions SHALL NOT be combined to fit one destination activity. Invalid, conflicting, zero/negative-net, incomplete or future source events SHALL NOT become writable proposals.

An exact recognized v2 reference SHALL select its event before proximity. A current reference with different values SHALL still produce a proposal. A unique exact current reference with expected values SHALL produce no correction or PUT and SHALL follow activity-reconciliation conformity reporting. A legacy alias SHALL not claim exact per-event identity when several source actions share it. Eligible legacy references SHALL produce independent comment-only migration proposals under activity-reconciliation. Runtime migration SHALL trust the explicit account mapping and refuse observed conflicts; absence of historical cross-account coverage alone SHALL NOT block it. Acquire and validate all configured reports before dispatch, then reuse that inventory. Invalid evidence for a relevant source or detected cross-account collision SHALL block the affected operation; unrelated valid accounts SHALL continue. Historical maintenance remains a separate path with its existing proof and operation authorization.

Without an exact recognized reference, candidates SHALL have the same verified destination account, BUY/SELL/DIVIDEND type, resolved security and supported denomination. A nonempty conflicting ISIN SHALL exclude a candidate. Active YAHOO/account requirements SHALL remain. A row with another source event's recognized reference SHALL NOT become a proximity candidate.

With reconciliation off, manual discovery SHALL retain inclusive two-day BUY/SELL and three-day DIVIDEND UTC windows and exact-reference precedence. With a profile active, automatic eligibility SHALL use activity-reconciliation local-calendar windows, gross thresholds and quantity rules. Build the visible candidate set from the union of manual discovery and the active profile search so UTC edges cannot omit a valid local-day profile candidate. Financial thresholds SHALL NOT hide manual candidates. Candidate order and keys SHALL be deterministic. Several candidates SHALL remain visible. Automatic authority SHALL require the complete mutual-uniqueness check; confidence or amount agreement alone SHALL NOT authorize writes.

#### Scenario: Exact and probable candidates
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_candidates` covers each type, window edges, same-ISIN aliases, wrong accounts/types/currencies, inactive profiles, different event references, exact IDs outside the window and financial differences
- **THEN** only eligible candidates appear; exact references bypass date proximity; recognized but discrepant events are reviewed; financial differences remain visible and require manual approval unless an active profile independently authorizes the exact operation.

#### Scenario: No aggregate correction or ownership transfer
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_source_scope` covers split trade fills, one-action PIL portions, distinct dividend actions, legacy aggregates, reference collisions, complete/failed/partial source acquisition and legacy-global suppression across accounts
- **THEN** only unique one-event/one-activity corrections are actionable; no sum-of-fills, aggregate split or ownership transfer occurs. Mapping-owned migration can expose another account's trade only to normal selection under activity-reconciliation.

### Requirement: Approval and one-to-one conflicts

Only the literal lowercase scalar `yes` in `decision` SHALL give manual consent for a displayed operation, whether plain or quoted. Literal lowercase `reject` SHALL reject only that source-target association under Pending proposals and file refresh. Null SHALL remain pending. Other tokens SHALL skip with a warning and SHALL NOT establish consent or rejection. Distinguish `yes` from boolean `true`; generic YAML truthiness SHALL NOT authorize writes. Unknown fields and invalid bindings SHALL remain errors. An active reconciliation profile SHALL provide separate automatic authority only within its own contract. An explicit valid rejection SHALL take precedence over that authority.

The operator SHALL edit only `decision`. Editing another proposal field SHALL NOT turn it into a replacement input: fresh evidence SHALL reconstruct the expected proposal and clear any invalid approval. A proposal generated during the current run SHALL start blank. Only an unchanged actionable proposal already manually approved when the run read the file SHALL be eligible for manual dispatch. An automatic proposal can dispatch during discovery only after independent fresh profile evaluation. Bind manual consent to source evidence, exact operation fields, target account/owner, tags, notes, mapping, identity occupancy, execution path and actionability. Changes to those inputs SHALL clear approval. Profile-derived evidence labels, authority, eligibility, policy version and TZ alone SHALL NOT enter that manual binding or evidence revision. A profile or TZ change alone SHALL NOT clear manual consent for an unchanged operation. A blocked proposal SHALL never execute, including when it contains yes.

Manual and automatic selections together SHALL form a one-to-one set across the complete review, including staged historical selections. More than one approved destination for one source event, or more than one approved event for one destination, SHALL refuse every conflicting correction before dispatch. Unselected candidates SHALL remain pending until a selected correction is confirmed; they SHALL NOT be silently selected or deleted as duplicates.

#### Scenario: Literal approval and conflicting choices
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_approval` covers blank, plain/quoted yes, boolean values, edited payloads, new candidates and both conflict directions in either order
- **THEN** only literal yes gives manual consent; only literal reject creates pair rejection; active profiles give separate bounded authority; conflicting selections issue no PUT and pending choices remain inspectable.

### Requirement: Pending proposals and file refresh

Every run SHALL read valid approvals, verify or apply eligible corrections, remove confirmed proposals and discover new candidates. It SHALL retain stable pending keys without duplicate entries. Pending probable matches SHALL exclude the related new source import, while unrelated operations continue through existing gates. A valid `decision: reject` SHALL persist a rejected source-target pair, its current evidence binding and reason in private state. It SHALL not delete or modify that activity or reject the source event itself. Keep a compact visible rejected record. A recognized reference still claiming this source SHALL keep the discrepancy visible and held with a required action to inspect or repair that reference; rejection SHALL NOT silently classify it as consistent. Reject requires a complete fresh source and current target association binding. Blocked proposals may be rejected only when that binding is valid; unavailable sources or missing targets suspend choices without granting release. A complete current destination listing that proves an already-rejected target absent SHALL suspend that pair without restoring its candidate hold; retain all other identity and safety guards. An unknown or incomplete listing SHALL still hold. Retain rejection while either endpoint is absent; prune only after a confirmed accepted identity resolves the event, retaining journal recovery and its observed resolution. Changes to association-relevant source evidence or target account, owner, type, security, date, quantity, price or reference, mapping or identity occupancy SHALL invalidate rejection and rediscover a blank manual candidate. Profile, TZ, policy-version, fee, tags, notes and unrelated report changes alone SHALL NOT invalidate rejection. A newly invalidated rejection SHALL receive no automatic authority until its blank decision has been published for a full prior cycle. Unrelated report acquisition changes SHALL not invalidate it. A missing or inactive target SHALL retain a visible hold rather than count as rejection. Source absence SHALL suspend the decision without importing from cached data. Deleting a pending file entry SHALL NOT authorize import: rediscovery SHALL create a blank proposal.

After a selected correction is confirmed, all alternatives for that same source event SHALL leave the pending review. No alternative destination SHALL be modified. Verified manual correction of the selected event to the expected reference and values SHALL also satisfy a proposal without PUT.

If every former candidate now demonstrably belongs to another identified source event, remove those alternatives and release the related import hold. Also release the candidate hold when every current candidate has a valid explicit rejection and no new candidate exists. Carry the rejected pair IDs through ordinary manual/proximity matching so those same pairs do not immediately suppress the event again. Exclude a target from a summed-fill match when any constituent source event validly rejected that target. Do not remove the target from other events' indexes. Rejection SHALL NOT bypass an existing recognized source identity, conflicting reference, unresolved request, corporate-action hold, holdings guard or exact import acceptance. Require fresh, valid ownership/reference evidence for every former candidate. Rebuild candidate and identity indexes, discover any new eligible candidates, then run ordinary import selection. Release SHALL NOT promise an import or bypass its existing gates. A candidate assigned to A SHALL no longer hold a distinct event B solely because B previously matched it. If any candidate remains eligible, retain its pending hold. Disappearance, deactivation, malformed references, unreadable or unsupported destination state SHALL NOT count as assignment to another event. Retain a visible non-actionable proposal in those cases; do not authorize replacement creation.

A changed source event, proposed replacement, destination activity, account/owner, tags, notes, mapping or identity occupancy SHALL invalidate approval. The connector SHALL refresh the displayed proposal, clear `decision` and state the change. Changed report acquisition times, unrelated report rows or window endpoints alone SHALL NOT invalidate unchanged event evidence.

If a previously reviewed event is absent from the current report, its proposal SHALL remain with `source unavailable`. No correction SHALL use cached source data. A still-valid yes SHALL remain suspended until the event returns; changed event values on return SHALL clear it.

#### Scenario: Repeated runs and manual resolution
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_refresh` runs repeated inventories, deleted entries, several candidates, confirmed/manual corrections and changed/deleted/inactive targets
- **THEN** pending entries persist once, related imports remain excluded, unrelated imports continue, confirmed events and fully reassigned candidate sets leave the review under their respective release rules, without modifying alternatives.

#### Scenario: Candidate assigned to another event
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_candidate_release` covers A and B sharing a candidate, verified assignment to A, all/partial candidate assignment, newly discovered candidates and missing/inactive/unreadable targets
- **THEN** B resumes ordinary selection only after every former candidate is proven assigned elsewhere and no new pending candidate exists; no assignment is inferred from disappearance, and ordinary duplicate/holdings gates still apply.

#### Scenario: Stale approval or unavailable source
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_stale` changes each bound field, removes an event from a shorter report, restores it unchanged and then restores it revised
- **THEN** changed evidence clears approval, absent source suspends correction without losing the proposal, unchanged restored evidence can resume, and revised restored evidence requires a new yes.

#### Scenario: Durable pair rejection and ordinary import
- **WHEN** `python -m pytest -q tests/test_activity_reconciliation.py -k pair_rejection` tests rejection, profile/TZ/fee/tag changes, changed-association cooldown, held exact references, summed-fill exclusions, restart, partial/all rejection, new candidates, source absence, missing targets and trade/dividend matching
- **THEN** unchanged rejected pairs stay excluded only for their event; all-rejected events resume normal import checks; no rediscovery loop or globally removed target bypasses another event's matching.

### Requirement: Exact replacement and reference preservation

A manually approved financial update SHALL replace the displayed activity fields with the validated current IBKR conversion. A profile-authorized financial update SHALL replace only fields allowed by activity-reconciliation. A reference-only update SHALL replace only the connector comment and preserve every other field. The full proposed comment SHALL be visible before approval. Keep the destination activity ID, destination account, owner and tags. Do not delete or create an activity for a correction. Preserve non-reference user text and all other destination fields outside the explicitly approved changes. Dates/scaling/fee clamps SHALL use the normal import conversion; diagnostic tolerance SHALL grant no write authority.

Define proposed numbers from the exact JSON payload that the current conversion and qualified serializer will send. Show that value as plain-decimal text without additional report rounding. Parse destination response bytes as exact decimals in live and simulated review. Compare numeric values exactly: `1`, `1.0` and `1e0` are equal; financial tolerances SHALL NOT apply. Do not reconstruct destination evidence from already decoded floats. Refuse non-finite values, transport overflow/underflow or loss of any preserved numeric value. A repeating source quotient is represented by the existing conversion's transmitted value, not by an invented exact rational payload.

Compare source and destination dates by their calendar day in configured `TZ`, after conversion under the record-specific rule: trades use UTC execution instants; cash dividends use the written payment day at 00:00 UTC. `TZ` must equal the Ghostfolio server timezone. Equivalent offsets and fractional-second spellings remain compatible. Different instants on the same local day SHALL be date-compatible: emit no date proposal and preserve the stored date, including during other approved field updates. This intraday difference SHALL NOT exclude comment-only identity migration when all other checks pass. A different local day SHALL be a real date difference and require the existing reviewed correction path. Conservative and balanced profiles require the same local day; permissive retains its inclusive two-day BUY/SELL and three-day DIVIDEND limits. Proposed trade times and corporate-action timestamps SHALL use execution conversion. Dividend days, accrual association and migration aliases SHALL use the written payment calendar day. UTC calendar dates SHALL control baseline manual proximity; active profile eligibility SHALL use the configured local calendar under activity-reconciliation. Missing, unknown or unsupported source timezone evidence SHALL make exact correction non-actionable. A reference-only identity migration SHALL preserve the stored date; it SHALL not silently repair a date. Stored dates SHALL be repaired only through the existing reviewed financial correction path, with manual `yes` or profile authority where allowed, backup, durable journal and exact readback. Normal sync SHALL NOT rewrite them. Such a repair requires a separate operation step and operator GO after release. No new conversion tool is part of this change.

The canonical v2 reference SHALL occupy the first comment line. If user text exists, append one blank line and that preserved text. Recognized historical references SHALL be removed only when the entire comment is exactly the proven legacy `IBKR#<tradeID>` or `dividend#<key>#<date>` marker. Validate the identifier/key/date against the source and existing supported format; exclude reserved versioned forms from the legacy trade grammar. For example, whole-comment `IBKR#12345` can be upgraded when trade 12345 is proven; `IBKR#12345\n\nMy note` is not a supported legacy reference position and SHALL remain non-actionable rather than be guessed. Canonical v2 supports either the whole comment or the first line followed by exactly one blank separator line and preserved notes. Legacy aggregates that require splitting or merging remain excluded. Several activities sharing a legacy dividend alias can migrate separately only when activity-reconciliation proves mutually unique one-to-one pairs. Text that merely mentions a reference SHALL remain user text. Ambiguous, multiple or malformed reserved references SHALL be refused, not guessed. No comment truncation SHALL be allowed. If API trimming, length or encoding prevents preserving the proposed comment, keep the proposal non-actionable with the reason.

All readers SHALL extract the reference from that first line without treating user text as identity. The original whole-comment v2 forms and legacy readers SHALL remain compatible. Unknown reserved versions and invalid identity segments SHALL still stop before writes. Identity comparison SHALL use the extracted marker, not the full notes-bearing comment. This behavior SHALL remain available when review is later disabled.

#### Scenario: Full correction and preserved metadata
- **WHEN** `python -m pytest -q tests/test_activity_review.py -k review_replacement` covers BUY, SELL, DIVIDEND, fractional amounts, supported minor-unit denominations, every changed field, qualified EST/EDT timestamps, compatible intraday times, different local days and corrected UTC dates
- **THEN** only the approved replacement fields change, the review shows source text and both date contexts, exact readback proves every approved change and preserves the stored instant for date-compatible rows, and no POST/DELETE, report rounding or automatic historical repair occurs. Include repeating dividend quotients, exact wire decimals, equivalent numeric/date spellings and unpreservable transport values; representation changes alone do not fail readback.

#### Scenario: Legacy intraday date compatibility
- **WHEN** the stored date is `2026-01-19T07:03:00Z`, the corrected source date is `2026-01-19T00:00:00Z`, configured `TZ` is `Europe/Paris`, and all other migration checks pass
- **THEN** both dates have local day `2026-01-19`, no date proposal is emitted, comment-only migration is eligible, and its exact readback preserves `2026-01-19T07:03:00Z`.

#### Scenario: Reference upgrade and user notes
- **WHEN** `python -m pytest -q tests/test_activity_review.py -k review_reference` covers manual notes, every recognized legacy form, v2 with notes, reference-like prose, Unicode text, boundary lengths, trimming, malformed/duplicate markers and a date mismatch
- **THEN** exact old references are replaced only when date evidence is eligible, notes survive, all readers deduplicate the canonical first-line identity, v2 identity remains stable, and unsupported comments or an ineligible date remain visible without a PUT.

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

### Requirement: Bounded read-only recovery after uncertainty

The existing bounded reads of 0, 2, 5 and 10 seconds SHALL remain the recovery budget.
They are not a completion signal for Ghostfolio background jobs. Ghostfolio 3.96.0
does not expose a completion endpoint for the market-data and portfolio-cache
chain through the activity API. A fixed qualified inter-correction delay plus
exact readback is therefore the connector completion gate.

A timeout, interrupted connection, crash with pending intent or unavailable readback SHALL retain an unresolved journal entry. Recovery SHALL read the activity immediately, then after waits of 2, 5 and 10 seconds while its state remains unchanged or unreadable. Reads SHALL have finite request timeouts and no automatic retry loop. The waits are a connector budget, not proof that a delayed write has settled.

Exact expected-after state SHALL confirm the correction and allow pending-file cleanup. Exact before state SHALL permit only continued read-only checking: it SHALL NOT authorize another PUT. A different state, missing row or unreadable result after the bounded checks SHALL log ERROR, preserve the proposal/journal and stop later writes on that account. Later runs SHALL inspect unresolved requests before any account financial writes. They SHALL NOT resend the correction merely because yes remains or the old row is visible. There SHALL be no interactive recovery prompt, abandon/reset switch or retry approval in this flow. Only fresh exact expected-after evidence SHALL resolve an uncertain entry, including when a separately authorized manual correction in Ghostfolio produced that state. Release the account only after every unresolved entry is resolved. An unresolved before state SHALL NOT be relabeled as a proven failed write. Do not direct the operator to delete or edit the journal to resume. Logs SHALL identify the affected account/activity, expected values, observed differences or unavailable evidence, and the retained write block, without credentials. Existing notifications SHALL retain their financial-detail redaction. This flow SHALL NOT send another PUT for an unresolved logical request. It cannot guarantee progress if expected-after state never appears; preserve the block rather than infer settlement.

#### Scenario: Delayed update and unresolved result
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_recovery` mocks delayed success, unchanged state, drift, missing rows, repeated read errors and a restart with pending intent
- **THEN** waits are bounded, eventual exact success is confirmed, each logical request sends at most one PUT, unresolved rows remain blocked across runs and no repeated correction can overwrite later edits. Include manual expected-after correction, permanent before state and drift: only complete expected-after evidence releases the block, no prompt/reset/abandon path is exposed, and other accounts continue.

#### Scenario: Delayed background job before the next PUT

- **WHEN** the offline Ghostfolio mock delays the derived row update after a PUT
- **THEN** the connector waits for exact expected-after readback, honors the
  qualified inter-correction delay, and sends no second PUT before the first
  correction is confirmed.

### Requirement: Durable files and recovery evidence

The operator file, internal evidence state and journal SHALL be private, versioned keyed YAML in the configured persistent directory. Derive `.state.yaml`, journal and companion lock paths from the review filename. Retain complete pending evidence and rejected-pair bindings in internal state; retain full recovery evidence in the existing journal. Bind the compact document generation, keys, revisions and decisions to that state. Exclude credentials. Journal each proposal's complete preimage, expected replacement, input bindings, request state and verified result. The journal SHALL be recovery evidence only. Write new authority-bearing entries as journal version 2; continue reading version 1 and its unresolved requests. Old images SHALL explicitly refuse version 2. Review-schema migration SHALL preserve journal-bound keys and revisions as immutable aliases. Record a deterministic legacy-key to execution-path-qualified-key map in state; v1/v2 journal recovery resolves through it without rewriting journal evidence. Ghostfolio references SHALL remain the accepted-identity authority. Rejected-pair state SHALL only remove explicitly rejected associations from matching; it SHALL NOT invent accepted identities or correspondence records.

Use exclusive runtime locking and atomic, synced file replacement. Persist internal evidence before its compact view. Retain current and previous generation bindings in state. Refuse dispatch on mismatched generations. If the view matches the retained previous generation, recover unchanged key/revision decisions, clear changed ones, republish and revalidate before dispatch. Unknown mismatches preserve both files and stop. Provide `python identity_migration.py rebuild-review --inputs INPUTS --review REVIEW`, an offline simulation-only state rebuild using the existing saved-input manifest contract and no HTTP: first retain the surviving files, preserve every journal and its bound keys/revisions, clear all approvals, create no rejection and explicitly disclose lost rejection history. Rebuild SHALL NOT resolve uncertainty. Mark every rebuilt candidate as profile-ineligible until a subsequent live non-rebuild run has published its blank decision; no profile PUT may occur in that publication cycle. A later run must freshly validate eligibility. A missing or corrupted existing state SHALL stop before financial writes, not reset decisions. Validate all companions against broker, mapping and evidence paths at every output boundary. File paths SHALL reject symlinks, collisions with broker/mapping/evidence inputs and unsafe existing permissions. Concurrent runs sharing the same review SHALL not dispatch overlapping corrections. Detect operator edits before dispatch and before publication; do not overwrite edits or reuse an approval changed during the run. If persistence fails after a possible PUT, retain uncertainty rather than forgetting intent. If a review is globally unreadable or cannot be locked, all accounts using it SHALL stop before financial writes. File-level syntax/schema errors or an unbound unknown proposal SHALL stop all accounts sharing that file; a valid keyed proposal with a non-yes decision SHALL be skipped, except for the explicitly bound reject transition defined above. Operators SHALL edit the review between runs. Advisory locks and byte comparisons detect cooperating writers and observed changes, but cannot prevent an arbitrary editor from racing the final check and replacement. Do not claim atomic compare-and-swap against uncooperative editors. If a concurrent edit is detected, preserve the operator file and pending intent, stop affected dispatch, and report ERROR.

Removing a confirmed proposal SHALL follow durable success recording. If the process stops between these steps, the next run SHALL finish local cleanup without another PUT. The journal SHALL support offline inspection and an exact reverse payload for an unchanged corrected row. Reversal SHALL require separate explicit authority and fresh checks; it SHALL never run automatically. Reverting software SHALL NOT be described as restoring financial data.

#### Scenario: Crash, file edit and rollback evidence
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_persistence` exercises process interruption before/after intent, after PUT, after verification, disk failure, concurrent editor/run, unsafe paths and changed rows during reversal inspection
- **THEN** intent is recoverable, approved edits are not lost, confirmed updates are never replayed, and reverse evidence is available only for unchanged journal-owned rows without automatic reversal.

### Requirement: Simulation and activation qualification

Simulation SHALL create and refresh proposals, validate manual decisions, evaluate the active profile and display exact intended replacements and authority. It SHALL send no financial POST/PUT/DELETE and create no applied journal result. Valid approvals SHALL remain unconsumed. Stale approvals SHALL be cleared using the same rules as live runs. Simulated correction effects SHALL remain isolated from real state. Simulation may display that an unresolved journal now matches expected-after, but SHALL NOT resolve that journal, consume its yes, remove its proposal or release its real account fence. A later live run SHALL revalidate and record observed completion without another PUT.

README SHALL link directly to the activity-review guide. That guide SHALL document the ENV opt-in, persistent-volume permissions, YAML example, literal yes/reject decisions, profile limits, import holds, durable false-match rejection, stale/unavailable status, logs, recovery journal and disabling procedure. Activation SHALL require isolated qualification of full updates in the exact connector release, notes and tags, profile/background effects, duplicate references, restart recovery and no repeat writes. Existing empty/golden release acceptance remains required under its own authority; no new mandatory duration gate is introduced. Source inspection and mocks SHALL NOT be presented as image qualification. A failed preservation case SHALL keep affected corrections unavailable.

#### Scenario: Review without financial writes
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_simulation` exercises blank/yes/stale proposals, forced preview and unresolved journals
- **THEN** the YAML is updated, valid yes remains, no financial mutation occurs and neither real accepted-state indexes nor journal results claim a simulated correction.

#### Scenario: Operator guidance and isolated qualification
- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k review_qualification` replays the compatibility contract offline, and the separately authorized exact-image empty/golden acceptance is later evaluated
- **THEN** offline results and actual image evidence are distinguished; missing preservation, recovery or reader-rollback proof blocks real enablement rather than weakening the approved contract.

All test commands above name acceptance tests to implement. They are not evidence of existing feature delivery. Baseline evidence is the README, existing filter/index tests and the pinned update controller/service/DTO cited in connector-runtime.

### Requirement: Safe review instructions

Each review report requiring user intervention SHALL identify ACTIVITY_REVIEW_FILE and its actual configured container path. Name the generated section and proposal key where available, reason, held scope and safe action. Count unique held source events separately from candidates/proposals. Group repeated reasons without losing affected keys or distinct execution paths. Do not invent a Docker host path or inspect the Docker socket. User documentation SHALL show volume-mapping resolution.

For eligible unapproved normal-run proposals, instruct the user to read current/proposed values and execution path, then edit only decision between runs if the correction is intended. State that only lowercase literal yes approves that exact eligible proposal. Never recommend bulk approval. Blocked, source-unavailable, conflicting or unqualified proposals SHALL name required proof and state that yes cannot make them executable. Historical-maintenance proposals SHALL point to documented preparation and separate operation authorization; normal sync cannot execute them. Uncertain requests SHALL point to preserved journal/readback evidence and prohibit resend, journal deletion or journal edits as release instructions. False matches SHALL offer the bound reject choice and explain that all-rejected events without a recognized reference still claiming them can resume ordinary import, without granting cleanup authority.

Manually approved or profile-authorized work deferred after an unresolved correction SHALL report remaining automatic work and its hold. Do not request approval again or force reruns. Simulation SHALL explain that approval executes no financial write in that cycle. Instructions SHALL explain profile authority separately from manual consent. Presentation alone SHALL NOT change qualification, recovery, locking, financial effects or exits. Required actions SHALL join the one per-run notification; keys, paths and financial comparisons remain only in private logs/files.

Baseline: docs/activity-review.md documents two sections and execution paths. The production warning names only the internal path and held-event count.

#### Scenario: Distinct safe instructions from one shared file
- **WHEN** `python -m pytest -q tests/test_activity_review.py -k operator_action_review` creates normal-run, historical, blocked, invalid-choice, stale, source-unavailable, uncertain and approved-deferred cases at a custom path
- **THEN** logs show path, section/key, reason and next action; event counts do not assume candidate counts; no bulk yes, fabricated host path, maintenance permission or uncertainty reset is suggested; financial requests and exits remain unchanged.

### Requirement: Effective currency in activity update payloads

Every activity update payload SHALL carry the resolved effective currency as a
valid ISO4217 code. A null stored activity currency SHALL use the
proven currency from its current symbol profile. If the effective currency is
missing, empty, invalid or conflicting, the proposal SHALL stay held and the
connector SHALL send no PUT. Identity maintenance apply, inspection and rollback
SHALL compare proven effective currencies at readback. All other preserved
fields SHALL stay exact. Journal fingerprints SHALL still bind raw evidence.

#### Scenario: Legacy comment migration

- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k legacy_comment_migration_null` runs with a null activity currency and a USD profile
- **THEN** the comment-only PUT carries `currency: USD`, Ghostfolio readback
  accepts the update, and the next run creates no proposal for that event.

#### Scenario: Unresolved currency

- **WHEN** a selected correction or pending journal cannot resolve one valid
  effective currency
- **THEN** the proposal or journal remains held with a reason and no PUT is
  sent.

### Requirement: Effective currency in pending correction recovery

Journal recovery SHALL validate the effective currency of the expected-after
evidence before confirming a pending intent. A legacy pending request with a
null currency MAY be read for exact already-applied readback when the expected
after evidence resolves to one valid currency. It SHALL never be resent. A
stale, conflicting or unresolved currency SHALL retain the account hold.

#### Scenario: Pending null-currency request

- **WHEN** `.venv/bin/python -m pytest -q tests/test_activity_review.py -k pending_null_currency_journal` runs with a v3 pending request with `currency: null`
- **THEN** recovery sends no PUT; it confirms only an exact effective-currency
  readback, otherwise it keeps the journal pending and the proposal held.

#### Scenario: Identity maintenance readback

- **WHEN** a comment-only maintenance PUT sends `USD` and Ghostfolio returns
  a null activity currency with the same proven USD profile
- **THEN** apply and rollback accept the equivalent currency representation,
  reject every other field drift, and keep raw journal fingerprints unchanged.

### Requirement: Current source preview for unavailable targets

When a normal-run proposal retains a target that current discovery cannot use,
review SHALL show an explicit unavailable-target status.
If the current source exists, proposed values SHALL come from that current source.
They SHALL NOT retain an obsolete proposed date from a former cycle.
Current target values SHALL remain last-observed evidence only.
Comparisons that need a current target SHALL be empty.
The row SHALL remain non-actionable, with blank consent and no profile authority.
The candidate key SHALL remain stable.
Existing pending source holds SHALL remain until fresh positive evidence permits release.
Existing rejected-pair absence rules and journal recovery SHALL remain unchanged.

#### Scenario: Repeated refresh and compact recovery

- **WHEN** `python -m pytest -q tests/test_activity_review.py -k unavailable_target` runs synthetic changed-source cases through repeated refresh, compact entry deletion and restart
- **THEN** the visible preview shows current source values, keeps blank consent and the pending source hold, and cannot restore stale correction authority.

#### Scenario: Fresh endpoint evidence controls the outcome

- **WHEN** `python -m pytest -q tests/test_activity_review.py -k unavailable_target` covers absent source, returning target, satisfied target and reassigned target
- **THEN** absent source stays suspended, a returning target gets fresh evidence without old consent, and satisfied or positively reassigned targets follow the existing hold-release rules.

### Requirement: Unique legacy allocation inside partial dividend coverage

For a two-action dividend group with exactly one uniquely covered v2 action, review SHALL permit only the missing action's uniquely proven legacy destination to bypass partial coverage. Require the mapped account, active YAHOO security, matching ISIN when present, exact effective currency, exact structured quantity, same payment day and exact gross or the proven converter representation. Require complete associated cash, explicit withholding and accrual evidence. No profile tolerance SHALL establish this allocation.

There SHALL be exactly one legacy candidate and no additional destination candidate or conflicting identity. Missing evidence, duplicate identities, two candidates, amount mismatch or conflicting account/security context SHALL retain the block. A literal yes SHALL NOT bypass that block.

The qualified proposal SHALL replace the legacy comment with the missing v2 identity and expose the reviewed fee. It SHALL preserve destination IDs, ownership, tags, notes, quantity, unit price and stored timestamp. Bind approval to the full group and relevant destination evidence. Revalidate before dispatch. The existing v2 sibling SHALL remain blocked until fresh destination evidence proves complete identity coverage. Then normal review SHALL resume. Ordinary imports SHALL remain suppressed throughout. Existing manual/profile authority, journaling, exact readback and uncertainty rules SHALL apply.

Baseline: `test_review_source_scope_partial_dividend_coverage_and_action_conflict` and the partial guard in `refresh_proposals` refuse partial groups. The new exception is limited to the independent proof above.

#### Scenario: Three mixed dividend shapes

- **WHEN** `python -m pytest -q tests/test_mixed_dividend_review.py -k shapes` tests one reversal, repeated accrual revisions, and posted/reversed accruals, with the missing action before or after its sibling
- **THEN** each group has exactly one actionable missing-action proposal and no import; confirmation retains both destination IDs and permits normal sibling review.

#### Scenario: Ambiguity retains the guard

- **WHEN** `python -m pytest -q tests/test_mixed_dividend_review.py -k blocked` tests extra candidates, duplicate identities, quantity/gross/date/currency/account/security mismatch and missing tax/accrual evidence
- **THEN** the group stays blocked, yes gives no authority, and no new dividend is imported.

#### Scenario: Fresh evidence and recovery

- **WHEN** `python -m pytest -q tests/test_mixed_dividend_review.py -k dispatch` tests changed group evidence, exact confirmation, restart and uncertain readback
- **THEN** changed proof clears approval, exact confirmation journals the update, restart sends no duplicate request, and uncertainty stops later writes without resend.

### Requirement: Currency representation does not create a correction

Review SHALL compare the effective destination currency defined in
connector-runtime with the currency of the validated source conversion.
Null with proven matching profile currency SHALL NOT be a changed operation
field. If this is the only difference on a unique current v2 activity,
review SHALL report `already consistent` and remove the obsolete currency-only
proposal without a PUT. It SHALL retain all unresolved-journal, source,
identity, ownership and corporate-action fences before doing so.

If another field differs, review SHALL retain that difference and evaluate the
actual operation independently. It SHALL preserve the raw nullable field in
current evidence and show the effective currency and its provenance separately.
A legacy comment-only migration SHALL keep the current financial fields and raw
nullable currency. It SHALL NOT materialize the profile currency as a financial
edit. A subsequent financial correction SHALL require its own fresh evaluation.

An explicit KRW activity on a USD profile SHALL be compared as KRW. A source USD
activity against that destination SHALL retain a real currency discrepancy.
GBP and GBp SHALL remain different operation denominations. Exact fixed-unit
normalization can establish financial eligibility but SHALL NOT erase a required
currency, price or fee change. Unknown profile evidence SHALL leave the row
uncertain; neither a blank decision nor a profile SHALL turn it into conformity.

Baseline: `changed_fields` compares raw currency. The 108 pending currency-only
entries counted in `input-summary.json` therefore describe a representation
difference. The complete proof references are in the connector-runtime delta.

#### Scenario: Conformity and retained real differences
- **WHEN** `python -m pytest -q tests/test_activity_review.py tests/test_activity_reconciliation.py -k effective_currency_comparison` covers equal v2 rows, a fee discrepancy, legacy comments, KRW/USD overrides, explicit KRW equal to its KRW profile, GBP/GBp changes, unknown profiles and unresolved journals
- **THEN** proven representation-only proposals disappear without requests, other differences remain visible, legacy migrations change only comments and uncertainty never becomes automatic action.

### Requirement: Currency evidence survives refresh and exact recovery

Raw preimages, input hashes and journal fingerprints SHALL remain tamper evidence.
Effective comparison SHALL NOT rewrite saved activity captures, pending request
evidence or accepted identities. Fresh review SHALL rebuild decisions from source
and target proof. A changed operation, proof of denomination, target profile or
actionability SHALL invalidate the affected approval under the existing rules.
An effective currency value SHALL NOT serve as consent or an identity claim.
Profile-only null representation changes SHALL NOT create a financial operation.

New intents SHALL bind the effective currency, raw currency, profile identity,
profile currency, request and comparison policy before dispatch. The actual
observed raw readback SHALL remain available after confirmation. Exact readback
SHALL allow only the proven explicit/null representation equivalence. It SHALL
still reject a real denomination change, numeric drift, changed profile context,
owner/tag/note changes and every other unapproved preserved-field difference.
It SHALL NOT use normalized gross equality as replacement proof.

Existing pending journals SHALL remain readable and immutable. Their original
comparison contract SHALL NOT be silently reinterpreted by this fix. A pending
entry that does not meet its contract SHALL retain its account fence. It SHALL
NOT be discarded, regenerated or resent. New-policy and legacy entries SHALL
be distinguishable before recovery evaluates them. Unsupported policy or reader
compatibility SHALL fail closed. Confirmed success SHALL permit local cleanup
and index refresh once, without another request after restart.

No Ghostfolio database migration is required. Existing review schemas SHALL
remain readable. Derived comparison evidence belongs in private state and the
existing evidence sections. A refreshed view can get a new generation; changes
to displayed operations clear their consent. An upgrade SHALL NOT bulk approve
or reject entries. Rejection bindings, cooldowns and journal-key aliases SHALL
retain their safety rules. Existing pending journals block related financial
work even when an obsolete currency-only view entry disappears.

The activity-review guide SHALL explain raw versus effective currency, the
profile-proof limit, real denomination changes, remaining holds and the need to
preserve journals before downgrade. This requires no new operator command or ENV.

Baseline: existing Exact replacement, Verified correction, Durable files and
Bounded read-only recovery requirements already require exact evidence and
immutable uncertain requests. `row_matches` currently uses raw field equality.

#### Scenario: Positive readback with exact preservation
- **WHEN** `python -m pytest -q tests/test_activity_review.py -k effective_currency_readback` covers null/same-profile results, overrides, GBP/GBp, numeric/date/metadata drift, fresh profile changes, timeouts, before-only results and restarts
- **THEN** only complete exact expected-after evidence confirms a new-policy intent, actual raw readback is retained and each uncertain logical request sends at most one PUT.

#### Scenario: Upgrade and downgrade evidence
- **WHEN** `python -m pytest -q tests/test_activity_review.py -k effective_currency_persistence` loads old review generations, v1/v2 pending journals, new-policy entries, edited evidence, rejected pairs and the real rollback reader from tag `v4.0.0`
- **THEN** original journals and aliases stay intact, changed operations lose stale consent, unsupported recovery remains held and no downgrade or state rebuild causes a resend or financial conversion.
