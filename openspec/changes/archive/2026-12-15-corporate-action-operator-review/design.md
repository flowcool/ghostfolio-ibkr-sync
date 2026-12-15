## Context

See [proposal.md](proposal.md). The same hold must apply before trade import and before activity review can write.

## Decisions

- **Hold scope (F1).** Use `inventory` and `decide` to establish the underlying ISIN from the verified source rows. Use a corroborated underlying identity for a temporary receivable. A ticker substring alone is insufficient. Pass the original trade ISIN and any proven destination alias to `candidate_held` from import and review. Use the existing account-wide guard when the underlying is unknown. Keep the shared-destination and uncertain-write guards.
- **Run result (F2).** In `run_sync`, count a distinct unresolved event hold once per source account and event. Keep account-wide state or source guards that have independent causes. Remove the hold-only failure from `process_account` and `select_account_activities`. Keep actual selection, cash and write failures.
- **Operator review.** Extend the version 1 evidence reader alongside `load_date_proofs`. Keep `events` for official dates. Add an optional `reviewed` map keyed by source account and `actionID`. Each entry contains `sha256` for the event rows. Reparse verified retained reports and compare the digest on each run. Reuse `fingerprint` with the distinct canonical rows in stable order. Show the digest in the private finding from `publish_findings`. Keep the hold and emit one WARNING when the digest matches. The review only changes reporting. An absent, stale or unverifiable review leaves the failure active.
- **Evidence input (F4, F10).** In `load_date_proofs`, accept HTTPS query strings and reject userinfo and fragments. Resolve each document under the directory that contains the evidence YAML. Keep `safe_path` and document digest checks.
- **Automatic proof (F6).** Skip destination proof reads and `source_chain` for receivable or temporary instruments before proof starts. Use `listingExchange=CORPACT` or evidence of a separate temporary conid. Keep automatic replay and the bounded reread for supported events. Remove the duplicate `history_conclusion` call.

## Migration and Recovery

Keep existing version 1 files readable. Recompute the review from retained rows. Preserve mounted evidence on rollback. Stop writers and preview the previous digest with `DRY_RUN=true`. Resume only if the preview confirms the required holds.
