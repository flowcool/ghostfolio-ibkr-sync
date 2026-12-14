## Design

Keep the full profile response when available. On HTTP 403 only, read the authenticated asset endpoint. Qualify native reads on stable Ghostfolio 3.103.0 or newer. Preserve exact holding and source checks.

For one ISIN and one forward split, require an explicit one-to-one mapping. Use the complete destination activity list. Match an active pre-event BUY with a unique source-scoped v2 trade identity, equal raw quantity and equal execution instant. Require the destination account and Yahoo symbol to agree. Refuse conflicting duplicates and explicit identity contradictions. No fallback applies to a known different ISIN.

Roll back by reverting the connector change. The connector does not write profile splits.
