## Context

See [proposal.md](proposal.md). A hold must match the security before either import or activity review can dispatch a write.

## Goals and Boundaries

Reuse the current evidence input, writer lock and exact holdings checks. Add no command, service, broker request or financial write path.

## Decisions

- **Scope (F1).** `inventory` retains both identities. `decide` bounds the hold to a verified account and underlying ISIN. A strict broker description with corroborating fields can expand the hold to the listed security. It cannot prove release. Pass the raw trade ISIN and resolved aliases to `candidate_held` in import and review. Use the existing account fence for unknown scope.
- **Result (F2).** `run_sync` records each distinct unresolved hold once. Remove hold-only failure flags from `process_account` and `select_account_activities`. Keep actual selection, cash and write failures. Reuse grouped notices for residual warnings after reconciliation.
- **Evidence (F3, F4, F10).** Extend `load_date_proofs` to read version 2 with optional `reconciliations` beside the existing `events`. Read each private file through a confined path. `publish_findings` retains immutable bytes before the decision can release trades. Reuse `destination_quantities` and the existing post-correction refresh. A hash binds bytes. The operator verifies their source and meaning.
- **Conversion.** `decide` tries manual proof for the receivable family. One verified link accounts for both settlement legs and the original entitlement. Apply the proof through `candidate_held` before import or review. Reject unmatched candidates at or before the reconciled checkpoint. Keep the existing accepted-buy and position guards for later trades.
- **Simplification (F6, F12).** Delete the duplicate `history_conclusion` call on the automatic success path. Skip automatic proof reads and `source_chain` for receivables. Keep automatic replay, one bounded holding reread, and historical diagnostics for supported shapes. Keep `source_events` on structured dividend proof.

## Migration and Recovery

Keep version 1 input and existing state readable. Recompute old scopes from retained reports before any write. Preserve the checkpoint and its trade chain through `maintain_reports`. Qualify the exact image with the versioned Infra runner in both Ghostfolio labs. Verify the hold, release and repeat conversion with synthetic data. If rollback is needed, stop writers and preview with the prior digest in `DRY_RUN=true`. Preserve the mounted evidence. Resume live operation only when the older image protects the affected trades. An image rollback cannot restore portfolio data.
