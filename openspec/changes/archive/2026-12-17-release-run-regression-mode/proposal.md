# Proposal

## Why

The release worker always runs the full correction scenarios. The Infra runner
can now verify the shorter regression on the same candidate in both labs.

## What Changes

- Keep full qualification as the default. Let a maintainer select regression
  for an eligible release and record the earlier full proof and scope decision.
- Bind the selection and its references to the approved plan hash.
- Require the pinned Infra runner to accept the evidence for the selected mode
  before the worker attests the candidate.

## Capabilities

### Modified Capabilities

- `release-publication` gains mode selection and evidence checks in the
  automated release path.

## Impact

| Scope | IBKR Flex record types |
| --- | --- |
| In scope | None. The change concerns release qualification. |
| Out of scope | All. The connector uses the same records and import rules. |

## Non-goals

Keep the current connector behavior, promotion record, and release authority.
