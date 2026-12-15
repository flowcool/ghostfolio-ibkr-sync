## Why

IBKR booked Spigen Korea action `179812142` as `FS`, with 60 bonus shares on a temporary receivable. Flex has no `OpenPositions`. The connector holds the temporary symbol, leaves `192440.KQ` trades exposed, and sends a failure each run.

## What Changes

- Hold by source account and underlying ISIN. Hold all trades for that account if scope is uncertain.
- Count each failing hold once. Release later trades only after the operator supplies hashed evidence and the connector verifies the current Ghostfolio position.
- Keep conversion records out of imports. Keep evidence files inside the private evidence directory. Accept query strings in official HTTPS URLs.

| Flex record | Scope from the retained report |
| --- | --- |
| `AccountInformation` | Verify source ownership. |
| `CorporateAction` | Detect the receivable and retain conversion evidence if reported. |
| `Trade` | Hold affected trades. Exclude only rows proved to represent the conversion. |
| `OpenPosition` | Optional corroboration. Absent in this report. |
| `Transfer` | Future conversion evidence only if observed and verified. No transfer import. |
| `CashTransaction`, `ChangeInDividendAccrual`, `CashReportCurrency` | Existing cash and dividend rules apply. |

## Non-goals

Keep imports additive. Do not book the 60 shares, delete activities, or change history. The issuer grants two new shares per old share. Listing is planned for 2027-01-08. The IBKR conversion format and date are unknown.

## Open Questions for Florent

1. Keep exit `1` for an unresolved hold? **Recommend yes.** After verified reconciliation, use exit `0` with a warning for any remaining historical trade hold, if the rest of the run succeeds.
2. Release before IBKR converts the receivable? **Recommend waiting.** Require broker conversion evidence and matching Ghostfolio readback. The listing date alone proves neither.
3. Keep automatic proof for existing supported cases? **Recommend yes.** Remove duplicate work and skip automatic proof for receivables. Preserve the qualified native split path.
4. Use bonus cash dividend corroboration for corrections? **Recommend keeping structured proof.** Cash corroboration qualifies ordinary imports only. It supplies no evidence for this share entitlement.

## Capabilities

### Modified Capabilities

- `corporate-action-detection` covers hold scope, manual release, conversion and evidence.
- `connector-runtime` covers simulation and run results.

## Impact

The connector uses the existing private state and evidence configuration. The implementation needs offline replay and qualification in both Ghostfolio labs.
