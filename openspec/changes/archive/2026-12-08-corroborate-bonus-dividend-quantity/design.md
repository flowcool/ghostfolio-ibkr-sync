## Design

Apply the exception only to normal import, including dry run. Keep the existing default for other callers of `convert_dividend_actions`. Run `partition_dividend_actions` first so existing action, payment day and withholding checks apply. Look for an explicitly labelled ordinary dividend with independent structured quantity. Require one matching ordinary action even when several would yield the same quantity.

Use a strict broker label for the single positive bonus payment. Match account, contract, currency, ex-date and payment day. Use exact decimal multiplication to corroborate the ordinary quantity. Require missing bonus accrual evidence. An incomplete or conflicting accrual cannot grant the exception.

Pass only the proven quantity into conversion. Keep the existing cash, scale, identity and whole-group hold rules. Reuse normal deduplication before and after import.

Verify the normal account path with mocked services. Replay the captured cases offline. Revert the change to restore the previous hold behavior. Preserve accepted activities and their action identities.
