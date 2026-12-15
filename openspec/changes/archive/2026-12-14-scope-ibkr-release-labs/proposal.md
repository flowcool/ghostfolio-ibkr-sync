## Why

Every stable IBKR release currently repeats three long correction scenarios in
both labs. A package security patch or a change to log text can leave the
behavior those scenarios prove unchanged.

## What Changes

- Run the exact signed candidate in the empty and golden labs for every release.
- Reuse the last full correction proof only after a review of every intervening
  change. Run the full scenarios if a relevant change or uncertainty remains.
- Keep full qualification as the default until Infra provides an explicit
  shorter run and the release path validates its evidence.

## Capabilities

### Modified Capabilities

- `activity-correction-review`: Select the release qualification based on the
  change and its evidence. Keep correction behavior and authority intact.

## Impact

| In scope | Out of scope |
| --- | --- |
| Release tests and evidence for the installed IBKR connector. | All IBKR Flex record types. Their parsing and treatment stay under the current specs. |

## Non-goals

Keep the correction delay, exact readback, repeat protection, journal and
failure recovery rules. Keep release and production approvals separate. The
current v4.4.1 release uses the full scenarios already in progress.
