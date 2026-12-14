## Context

The current activity-correction-review spec requires long correction chains on
every release. Infra's `qualify_ibkr_corrections.py` runs the same regression and
`burst_gate` in both labs. The GitHub promotion script checks the exact signed
candidate and both lab results. It trusts the maintainer's acceptance.

## Decisions

1. Reuse the runner's installed-image regression in both labs. Infra adds an
   explicit regression mode. Its default still runs `burst_gate`. The
   regression mode keeps the leases, exact readback, repeat, existing data and
   stopping checks. It omits the long chains and their mid-chain fault.
2. Review the cumulative diff from the last fully qualified source revision.
   Keep the full run if the diff can change financial writes, runtime
   compatibility, execution timing or recovery. A safe package or log change
   can reuse full proof when the review verifies those conditions.
3. Keep the current `lab-qualification.json` schema. Bind both result hashes
   to the exact candidate. Keep the scope review, prior full proof and
   mode-bearing runner results with the acceptance evidence. The maintainer
   validates them before attestation. The automated release path retains the
   full default until it can validate the same evidence.
4. Keep v4.4.1 on its recorded operation. Its results can serve as prior full
   proof after successful verification.

## Acceptance and rollback

Validate the spec and release instructions. Activate shorter qualification after
Infra proves both modes and the selected release path checks the result.
Continue full qualification on a failed or uncertain scope review. Use a new
candidate after failed lab acceptance.
