## Why

IBKR can report a paid bonus dividend without a matching accrual. The connector currently rejects the entire security and payment day in that case. Two captured bonus payments have explicit rates and match the quantity of their ordinary dividend exactly.

## What Changes

| Flex record | Treatment |
|---|---|
| CashTransaction dividend and withholding | Use the explicit bonus rate and actual cash. Keep tax attached to its own action. |
| ChangeInDividendAccrual | Use the quantity of one matching ordinary dividend with valid structured evidence. |
| CorporateAction | Excluded from the quantity rule. The captured section was empty. |
| OpenDividendAccrual | Excluded. The captured export did not select this section. |

## Non-goals

Do not change historical comparison, recovery, correction, or deduplication rules. Do not infer quantity from a rate alone.
