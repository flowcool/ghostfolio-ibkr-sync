## Why

A Ghostfolio user without administrator access cannot read a shared Yahoo profile through the current endpoint. The asset endpoint returns the split and holding evidence needed for a forward split. It omits the ISIN.

## What Changes

Use the authenticated asset endpoint when the profile endpoint denies access. Accept an explicit unique mapping for a same-ISIN forward split when exact imported trade evidence binds the source security to the destination profile.

| Flex records | Scope |
| --- | --- |
| Corporate Actions, Trades, Open Positions | Reuse the current event, identity and quantity proof. |
| Cash Transactions, Change in Dividend Accruals, Cash Report, Conversion Rates | Keep their current handling. |

## Non-goals

Do not create a split, modify old activities, enable reverse-split fallback or change production.
