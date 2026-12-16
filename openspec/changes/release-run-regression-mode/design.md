# Design

## Plan and approval

`make_plan` records `lab_mode` as `full` by default. Keep schema 1.
`plan_from_file` accepts earlier plans without this field as full plans.
It preserves their original fields and hashes their original bytes.

Regression needs a pinned Infra revision, the prior full revision and immutable
digest, a reference to that proof, and a reference to the scope decision.
The maintainer checks the cited records and approves the exact plan hash.
The worker checks that the inputs are complete. The references stay in the
private approved plan. The rehearsal continues to use synthetic full evidence.

## Execution and evidence

`verify_inputs` checks that the pinned Infra revision includes the evidence
verifier before the worker takes a lease or publishes a candidate.
`run_qualification` passes the approved mode and candidate digest to the runner.

`verify_labs` checks the pinned script binding and stopped labs. It asks the
same runner to verify the retained results with the same mode and digest.
It requires exit status zero and a JSON verdict that accepts that mode.
`lab_attestation` retains the release identity and baseline checks for both
modes. It also checks the correction chain metrics for full mode. The public
record keeps the existing schema and hashes both result files.

## Acceptance and recovery

Offline tests check plan compatibility, missing approval inputs, the runner
arguments, and refusal before attestation. If verification fails, the worker
holds the release. Preserve the evidence and use the existing recovery
procedure. Use a new approved plan for a different mode.
