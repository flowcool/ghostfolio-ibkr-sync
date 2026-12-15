## Why

Release 4.3.11 required repeated manual checks and transfer of evidence between GitHub and two shared labs. A release must continue when the operator closes the terminal.

## What Changes

- Give the maintainer one command to start an approved release on the lab host.
- Record the commit, tags, authorization and rollback digest before the run.
- Use the existing GitHub build, both Infra labs and the existing promotion workflow.
- Retain the result of each completed step. Show the current phase and report important changes once.
- Refuse a live start until the labs have a common exclusive reservation. Verify ownership before lab writes.
- Stop on failure or uncertainty. Retain the identity of any lab one-shot that could outlive its supervisor.

| Scope | Coverage |
| --- | --- |
| In | Candidate publication, lab qualification, stable promotion and status |
| Out | All IBKR Flex record types. The existing lab harness supplies its own fixtures. |

## Non-goals

Keep production deployment and broker access outside the runner. Keep the existing lab scenarios and correction delays. Keep lab execution sequential under the current Infra harness.

## Capabilities

### Modified Capabilities

- `release-publication` adds a supervised path from an approved candidate to a verified stable image.

## Impact

Add maintainer tools and tests in this repository. Reuse GitHub Releases, GHCR and the versioned Infra lab harness. Keep private lab evidence on the lab host.
