## Context

The 4.3.11 candidate and stable builds were both GitHub release events. The canonical Infra harness runs the labs in sequence and can stop both on failure. The harness requires an exact clean product checkout and a fresh output directory.

## Decisions

1. Run `scripts/release_run.py` on agentvm. Provide `plan`, `start`, `status` and `resume`. Start through the existing systemd user manager. Keep a private run directory outside the source checkout. Record the approved plan and a keyed state file. Use atomic replacement, a worker lock and one singleton publisher. Archive exact run IDs and evidence paths. The journal reports phase changes and errors.

2. Use the existing maintainer GitHub authentication with verified repository access. Use the current publish event in `release-image.yml` for both publications. GitHub does not trigger a release workflow from its repository `GITHUB_TOKEN`. Preserve the legacy recovery workflow for its existing purpose. Match event, workflow, tag and commit when discovering jobs. Share the signature and native identity checks in `promote_release_image.py` so they can run before qualification exists.

3. Follow the shared Beads reservation procedure. Refuse an unavailable lab and release reservations only after both stop checks pass. Use `qualify_ibkr_corrections.py` from the canonical Infra checkout. Call it once with both labs, the pinned image and a fresh output directory. Keep both labs sequential until Infra can isolate sibling cleanup. Reject checkout, tool tree or candidate drift. No host configuration changes are required.

4. Verify `result.json` for both labs and the final cleanup output before constructing `lab-qualification.json`. Use `qualification` to validate the payload and `candidate_qualification` to read it back. Bind pending actions before writes. Reconcile GitHub, GHCR and retained lab results before resume. A missing or ambiguous result leaves the run held with recovery instructions.

## Rollout and rollback

Use fake commands and isolated state for the first rehearsal. Verify the detached worker and status on agentvm with a no-write fixture. Use a future approved release for first live adoption. Disable the new start command to return to the manual runbook. Leave retained evidence and published tags intact.

## Sources

- [GitHub workflow trigger behavior](https://docs.github.com/en/actions/writing-workflows/choosing-when-your-workflow-runs/triggering-a-workflow)
- [Canonical Infra qualification](https://github.com/flowcool/mylittlemess/blob/main/docs/runbooks/ghostfolio-lab.md#uncapped-ibkr-correction-release-gate)
