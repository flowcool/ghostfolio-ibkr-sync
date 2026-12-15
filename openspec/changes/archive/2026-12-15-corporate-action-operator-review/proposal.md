## Why

IBKR reported bonus shares on a temporary receivable. The current hold can miss trades in the listed security and trigger a failure notification on every run.

## What Changes

- Hold BUY and SELL trades in import and activity review by source account and underlying ISIN. Hold all trades for the account if the underlying is unknown.
- Count each unresolved hold once. A matching operator review keeps the hold active and gives one warning. A changed event restores the failure.
- Accept query strings in HTTPS evidence URLs. Keep evidence documents inside the evidence directory.
- Skip automatic proof reads for temporary instruments. Calculate history once per proof attempt.

| Flex records | Scope |
| --- | --- |
| `AccountInformation`, `CorporateAction`, `Trade` | Bind the event to its source and hold the affected trades. |
| `OpenPosition` | Keep existing proof for supported events. The retained report contains none. |
| `Transfer`, `CashTransaction`, `ChangeInDividendAccrual`, `CashReportCurrency` | Outside this change. |

## Non-goals

Only existing automatic proofs can release trades. Booking the 60 bonus shares is outside this change. Handle conversion in a later change after IBKR reports it. The issuer plans listing for 2027-01-08. Keep dividend corroboration as it is (F12).

## Capabilities

### Modified Capabilities

- `corporate-action-detection` covers hold scope, operator review and evidence.
- `connector-runtime` covers run results and simulation.

## Impact

Use the existing version 1 evidence file. Verify the implementation with offline tests and both Ghostfolio labs.
