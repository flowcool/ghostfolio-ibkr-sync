## Why

A transient Ghostfolio timeout can end a sync cycle. Apply the retry policy approved for Bourse Direct to the IBKR connector.

## What Changes

- Retry Ghostfolio reads and session token exchange after a timeout or connection error.
- Keep the existing correction confirmation schedule and financial write safeguards.

## Capabilities

### Modified Capabilities

- `connector-runtime`: Recover from transient Ghostfolio transport errors.

## Impact

Ghostfolio API access and offline transport tests. The DEGIRO projection needs separate review.
