# Releasing

Plain-language checklist for cutting a release. Why these choices:
[release-notes-automation.md](release-notes-automation.md).

## Before you start

1. Every PR since the last release has a label (added automatically from its
   title) and a filled **Release impact** section if it is labeled
   `breaking-change` or `compat`. Add `compat` by hand when a change can make a
   previously working setup fail or behave differently (stricter validation,
   new file format, changed limit, new required setting).
2. CI is green on `main`.
3. For a managed production upgrade, obtain the installed rollback digest from
   Infra. Infra owns production inspection, pins, deployment and schedules.
   Record the qualified release digest and evidence for the handoff. Infra
   preserves ENV and mounts. A mutable tag does not prove the installed artifact.

## Lab gates and ownership

No lab run blocks a merge. A PR needs CI, the offline suite and Pullfrog. For
financial logic, deduplication or activity identity, Ghostfolio authentication,
transport or writes, or state or journal formats, also replay the latest retained
production report offline with the PR code. A pre-merge lab run is optional
feedback. See [contribution rules](../CONTRIBUTING.md#scope-and-lab-gates).

## Release tier

Each PR carries exactly one label: `release-tier:n0`, `n1` or `n2`. A CI check
fails a PR with none or more than one. Doubt means n2. Renovate and Dependabot
PRs get `release-tier:n1` from their configuration. Renovate overrides it to
`release-tier:n2` for a major update. Change a bot label by hand for a base-image
or runtime change that needs a higher tier.

The release tier is the highest tier merged since the last full lab proof.

| Tier | Change | Release gate |
| --- | --- | --- |
| n0 | Docs, CI, tests, release tooling | Stable release without RC or lab |
| n1 | Security or base-image patch, reads, timeouts, read retries, logging | RC, then the short regression in both labs on the exact RC digest |
| n2 | Financial rules, identity or deduplication, writes, state or journal format, authentication, major runtime or Ghostfolio version | RC, then the full scenarios in both labs on the exact RC digest |

A new Ghostfolio release triggers an n1 compatibility run, independent of
connector releases. Promote the qualified digest without a rebuild. Reuse proof
only for an identical digest. Stable publication needs the operator's GO. The
shared release runner in Infra executes this gate. [Select the tests](#activity-review-qualification).

Infra owns the shared runner and canonical `docs/runbooks/ghostfolio-lab.md` in
`flowcool/mylittlemess`. This project owns connector tests and release evidence.
Reserve labs, use separate credentials, retain proof, then stop and verify both
owned instances. Route runner defects and production work to Infra.

## Stable-channel cutover

The next published stable release starts the stable channel. Existing minor
`:X.Y` and staging aliases remain frozen without deletion. Only `:X.Y.Z` is
published; `:latest` follows the current stable release. Main, tag pushes, manual
runs and weekly checks never publish images. Weekly security checks remain;
maintainers ship compatibility-neutral security fixes in new PATCH releases.
Publication does not deploy or recreate a container. Operators choose upgrades.

## Choose the version

- **Major**: removes or changes something users rely on: an environment
  variable, command-line option, `mapping.yaml` format, recovery/journal file
  format, exit code, minimum Ghostfolio version, or image tag scheme.
- **Minor**: new feature, or a stricter check that can reject input that used
  to pass. List it under Breaking changes even though it is not a major.
- **Patch**: bug fix, dependency or CI maintenance with no compatibility effect.

If a removal ships in a minor, say so explicitly in the notes.

## Write the notes

Put this hand-written head in a `head.md` file outside the repo. GitHub appends
the generated PR list below it.

```markdown
## What's new
<One short paragraph: what changed and why a user should care.>

## Important changes
- Breaking change or new prerequisite: <who is affected and what to do>
- Compatibility or behavior change: <details or "None.">

## Upgrade guide
1. Back up Ghostfolio.
2. Run the preview with `DRY_RUN=true` and inspect the logs.
3. <version-specific migration step, or link to a guide>

## Technical details
- Qualification scope: <image, lab scenario, and restrictions>
- Validation: <tests, reviews, and acceptance evidence>
- Known issues: <none, or link>

## Rollback
- Previous image digest: `ghcr.io/flowcool/ghostfolio-ibkr-sync@sha256:<digest>` (<version>)
- Runtime rollback does not undo activities or cash updates.

## Published artifacts
- <image tags, verified manifest digest, and build run link>

## Full changelog
<GitHub generated PR list and comparison link are appended here.>
```

## Publish

```bash
git tag -a vX.Y.Z <merge-sha> -m "vX.Y.Z"
git push origin vX.Y.Z
gh release create vX.Y.Z --verify-tag --latest \
  --title "vX.Y.Z — <short summary>" --notes-file head.md --generate-notes
```

The tag push validates only. Publishing the non-draft, non-prerelease GitHub
Release triggers `release-image.yml`. It requires an exact `vX.Y.Z` tag without
leading zeros on main and refuses an existing `:X.Y.Z` or an uncertain registry
response. Select an unused version; do not replace an already published tag.

Check the release workflow logs: a new build must pass both native runtime and
security gates, with published configuration digests matching the checked images.
Promotion from an RC must verify its signed artifact and accepted lab record,
then copy the exact index. The original RC run must supply the native build
checks. Both architectures must match. Only the current stable
release advances `:latest`. Check that the release notes show the head text and
generated list. Fill in "Published artifacts" with the workflow link, version
and verified manifest digest from its `release-manifest` artifact.

## Release candidate

A release candidate (RC) supplies the immutable image for the release lab gate.
Qualify it before stable promotion for an n1 or n2 release tier. An n0 release
needs no RC.

Tag format: `vX.Y.Z-rc.N`, with `N >= 1` and no leading zeros.

1. **Cut.** Tag a commit on main and publish a GitHub prerelease. The notes come
   from `.github/release.yml`, as for a stable release.

   ```bash
   git tag -a vX.Y.Z-rc.N <merge-sha> -m "vX.Y.Z-rc.N"
   git push origin vX.Y.Z-rc.N
   gh release create vX.Y.Z-rc.N --verify-tag --prerelease \
     --title "vX.Y.Z-rc.N" --generate-notes
   ```

   `release-image.yml` runs the same checks and the same single-publication
   guard as for stable, and publishes only `:X.Y.Z-rc.N`.
2. **Validate.** Before an RC digest proceeds to production or stable
   promotion, require it to pass the versioned infra `lab.py` runner in both
   isolated scenarios: empty first install and golden-copy upgrade.
   [Select the tests](#activity-review-qualification): a short regression for
   changes that leave the correction contracts unchanged, the full scenarios
   otherwise. A failed or
   incomplete digest cannot proceed; publish a new RC for its fix and run both
   scenarios for that new digest. Stop both lab instances after the run. Lab
   credentials remain separate from production credentials. Production validation
   is a separate operator-validated operation. Users can try a candidate with the
   [user procedure](upgrading-to-3.0.md#try-a-release-candidate). A fix creates a
   new RC (`N + 1`); never replace a published RC tag.

   There is no mandatory soak or waiting period. Reuse accepted evidence for the
   exact RC digest. Retagging identical bytes does not require another lab run.
   Repeat affected checks after a relevant source, configuration or destination change.

3. **Promote.** On the operator's GO, tag stable `vX.Y.Z` on the same commit as the highest RC, then
   follow [Publish](#publish). Pass `--notes-start-tag <previous stable>` to
   `gh release create` so the generated notes cover the whole version, not only
   the changes since the last RC.

   ```bash
   gh release create vX.Y.Z --verify-tag --latest --notes-start-tag <previous-stable-tag> \
     --title "vX.Y.Z — <short summary>" --notes-file head.md --generate-notes
   ```

### Preserve the qualified digest

For stable publication with an RC, the workflow copies the highest RC index.
Stable and latest must have the same digest as that qualified RC. It does not
rebuild either architecture. The build derives the target software version
`X.Y.Z` from the validated tag. `APP_VERSION` and the OCI version label contain
that target software version. `APP_REVISION` and the OCI revision label contain
the full source commit. Startup reports
`ghostfolio-ibkr-sync version X.Y.Z — commit <12-character SHA>`.
These values are automatic and do not change on promotion. An RC reports its
target software version before stable publication. Candidate registry tags and
cosign certificate identities retain the full RC identity.

Older qualified images retain their original exact RC `APP_VERSION` and OCI
version label, and their old startup text. The shared promotion/recovery verifier
accepts that original form only without `APP_REVISION`. It rejects mixed metadata
or conflicting runtime/OCI versions and commits, including disagreement between
architectures. Both forms still require the same qualification, signature,
source and exact-digest checks. Changing image metadata would change its bytes;
never rebuild or overwrite an already qualified candidate to change its display.

Before publishing stable, a maintainer reviews both lab result files and attaches
one `lab-qualification.json` asset to the RC prerelease. This record attests the
maintainer's acceptance. The workflow can verify the record and its binding to
the signed image. It cannot independently prove that a lab run occurred. Keep the
private runner evidence. Use this exact schema; replace every placeholder:

```json
{
  "schema": 1,
  "repository": "flowcool/ghostfolio-ibkr-sync",
  "rc_tag": "vX.Y.Z-rc.N",
  "commit": "<40-character release commit>",
  "digest": "sha256:<qualified index hash>",
  "native": {
    "amd64": "sha256:<amd64 manifest hash>",
    "arm64": "sha256:<arm64 manifest hash>"
  },
  "labs": {
    "empty": {"status": "PASS", "cleanup": "stopped", "evidence_sha256": "<result.json SHA-256>"},
    "golden": {"status": "PASS", "cleanup": "stopped", "evidence_sha256": "<result.json SHA-256>"}
  }
}
```

Hash the retained final `result.json` from each versioned lab runner invocation.
Require both results to name this image digest, report successful acceptance,
and confirm stopped cleanup. For a shorter regression, verify the recorded
scope decision and prior full proof before attesting. Do not attest a failed or
incomplete run. Copy the native manifest hashes from the signed index. Do not include credentials,
private paths or host names. Under the recorded release authorization, attach it:

```bash
gh release upload vX.Y.Z-rc.N lab-qualification.json
```

The stable workflow rejects a missing, malformed or mismatched record. It checks
the RC signature, both native source revisions and version labels, the immutable
index and the RC tag digest before writing. It rechecks the qualification record
and the one-time stable tag guard, then reads back stable and latest digests.
A partial write stops promotion. Do not overwrite a version to recover it.

The workflow in the **tagged commit** controls release publication. Merging new
tooling does not change an older RC's workflow. Such an RC needs a separately
authorized recovery operation, or a new RC that includes this tooling and passes
both labs. This preparation grants no stable publication or deployment authority.

What the workflow refuses:

- Any prerelease tag that is not an exact `vX.Y.Z-rc.N` (for example `-beta.1`,
  `-rc.0`, `-rc.01`), a stable tag flagged prerelease, drafts and tag pushes.
- A stable `vX.Y.Z` when a `vX.Y.Z-rc.N` tag exists and the stable tag is not on
  the commit of the highest `N`. The error names both tags. The workflow still
  permits a native build with no RC. That path does not prove the required lab
  acceptance before stable promotion; use the qualified RC path above.

An RC never creates or moves `:latest`, `:X.Y.Z` or `:X.Y`. The workflow skips
`latest` promotion for RC tags.

### Consumer Renovate

A consumer pinned to `X.Y.Z` is not expected to be offered `X.Y.Z-rc.N`. The
[Renovate docker versioning documentation](https://docs.renovatebot.com/modules/versioning/docker/)
states: "Renovate treats the text after the first hyphen as a type of
platform/compatibility indicator", and gives the example that users on
`-alpine` do not want updates to `12.16.0` or `12.16.0-stretch`. So `-rc.N` is a
suffix that marks a separate compatibility track. The page does not mention
prereleases or `-rc.` tags, and does not say explicitly that a plain `X.Y.Z` is
not offered a suffixed variant. This is an inference from the suffix rule;
consumers who need certainty should check their Renovate dry-run output.

## Publish an older qualified RC

An RC can predate the workflow that copies its digest. Under an explicit stable
publication GO, use `recover-release-image.yml` from main. This operation does
not rebuild or deploy. The exact accepted digest keeps its existing lab proof.

1. Verify the retained RC build, signature, native manifests and both successful
   stopped lab runs. Attach the qualification record described above.
2. Record the current latest digest as the expected rollback target. Prepare one
   non-prerelease draft named `vX.Y.Z`, with `--target` set to the exact highest
   RC commit. Include the complete stable changelog, accepted digest, retained
   embedded APP_VERSION, APP_REVISION (when present) and qualification limits. Do not create the stable tag yet.
3. Dispatch the reviewed executor on main:

   ```bash
   gh workflow run recover-release-image.yml --ref main \
     -f tag=vX.Y.Z -f digest=sha256:<qualified-index> \
     -f previous_digest=sha256:<current-latest>
   ```

The executor verifies all image evidence before writes. It refuses an existing
stable tag/version, a changed latest digest, a changed current stable release or
a newer/equal stable version. It creates the annotated stable tag and publishes
the prepared draft with the repository GITHUB_TOKEN. GitHub does not trigger
other workflows from these token-originated writes, so the older release build
cannot run. It then uses the real published release response and the accepted
source checkout for the existing promotion guards. It reads back stable/latest
and retains a `qualified-release-recovery` artifact. Inspect that proof and the
public release notes. This workflow is for the initial publication only.

After a failed or uncertain write, stop and inspect actual tag, release and
registry state. Do not rerun this initial-publication workflow or overwrite a
version. A partially published version uses the explicit digest recovery below.

## Recover a failed latest promotion

A version may exist even when its `latest` promotion failed. A workflow rerun
refuses that version; do not rebuild or overwrite it. Recovery requires explicit
operator authorization for a registry write and the original publication evidence.

1. Inspect the failed release run and download its `release-manifest` artifact.
   Require successful native checks, configuration matches and both manifest
   architecture checks. Take the verified digest from
   `release-manifest-digest.txt`; compare it with `release-manifest.json` and
   the run's `Verified stable manifest` output. If that evidence is missing or
   inconsistent, stop.
2. Inspect `ghcr.io/flowcool/ghostfolio-ibkr-sync@sha256:<verified-digest>` with
   `docker buildx imagetools inspect`. Confirm it is the verified amd64/arm64
   manifest from that release, rather than a digest resolved from `latest`.
3. Authenticate to GHCR with package write access. Immediately before promotion,
   require `gh api repos/flowcool/ghostfolio-ibkr-sync/releases/latest --jq .tag_name`
   to equal the failed release's `vX.Y.Z`. If a newer stable release exists,
   stop; do not promote the older release.
4. Promote only that verified digest, without building:

   ```bash
   docker buildx imagetools create \
     --tag ghcr.io/flowcool/ghostfolio-ibkr-sync:latest \
     ghcr.io/flowcool/ghostfolio-ibkr-sync@sha256:<verified-digest>
   ```

5. Inspect `:latest` and confirm its digest matches the verified digest. Record
   the recovery evidence in the release notes. This does not deploy anything.

## Runtime rollback

After any imported or converted v2 activity exists, stop writers and set
`DRY_RUN=true`. Keep rc.5 or a newer qualified dual reader. Never run pre-rc.5
code against that history. Reader rollback retains rows and can still refuse
partial dividend coverage. Comment reversal restores only unchanged journal-owned
comments; it retains new v2 imports. See [guarded rollback](cleanup.md#guarded-comment-rollback-and-resume-inspection).

For managed production rollback, hand the recorded installed digest to Infra.
Infra recreates the connector with its original ENV and mounts. Runtime rollback
keeps financial records and cash updates. Use a separately authorized Ghostfolio
recovery procedure if data recovery is needed.

## V2 writer qualification and release order

Offline tests prove the implemented rules on their fixed inputs. They do not
qualify IBKR ID lifetime or deployed Ghostfolio behavior. Record each gate's
evidence, scope, missing cases and verdict before enabling the affected writes.
Do not infer a vendor guarantee from nearby captures.

| Gate | Required evidence |
|---|---|
| G1: bounded stability | Capture hashes, selected Flex fields, report windows and event counts. Match overlapping payments independently of actionID. Record retained, replaced and reused IDs, revisions, reversals and repayments. Qualify trade overlaps and corrections too. Missing cases block the affected capability. |
| G2: account scope | Test equal tradeIDs/actionIDs in two source accounts. Retain the source-account segment in every identity. Record saved multi-account evidence when available; unknown global uniqueness is informational. |
| G3: complete partition | Prove complete payment, PIL, signed tax/refund and accrual association for each qualified window. Conserve exact cash before fee clamping. A stable ID does not prove a complete window. |
| G4: destination comments | Confirm the current version and immutable image against the inspected source. On that image, import and read back exact comments, punctuation, realistic lengths and otherwise identical payloads from two accounts. Offline tests cover 1999/2000/2001 characters; the source-backed maximum is 2000. |
| G5: comment preservation | On the qualified image, prove whitelisted full PUT and reverse PUT preserve ownership, financial values, UTC instant, tags and profiles. Measure background effects, batch sizes and pacing. Synthetic HTTP does not prove these effects. |
| G6: reader rollback | Use the actual rc.5 image with complete and partial v2 action sets and mixed historical generations. Prove row preservation, simulation and partial-coverage refusal. Current-source tests cannot substitute for this image. |
| G7: sibling compatibility | Compare readers and import/cash/request helpers at pinned revisions. Keep sibling generations and pins unchanged. Flag changed shared helpers for a separate DEGIRO change under [ADR 0007](adr/0007-pinned-degiro-core.md). |

The destination source reference is Ghostfolio 3.86.0, commit
`ef47c0d1b2c48fa4e97fb381561b514e657928cf`. Saved deployment evidence binds it to
`sha256:929a54a1972c48f3cfb30af2db6f9f2aaeb610a9cc5f53264f1df1629eb43078`.
This is not a current runtime observation. A mutable `latest` tag cannot confirm
the installed image. Version drift requires renewed qualification.

Use this order for the v2 writer:

1. Complete offline implementation and review. Archive the approved change and
   replay acceptance on main. Replay complete saved migration inputs, including
   the full configured source-account inventory and destination snapshot.
   Diagnostic section captures without AccountInformation cannot supply that proof.
2. Obtain a separate operator GO for an unused immutable RC numbered rc.6 or later.
   Publish its digest before lab validation. Publication does not enable writes.
3. Pass both empty first-install and golden-copy upgrade scenarios on that same
   digest through the versioned infra runner. Include new v2 imports, repeat runs,
   mixed history, partial acceptance, bounded recovery, maintenance and rollback.
   Derive expected sets from each fixed report/snapshot pair. Do not reuse reader
   counts as writer expectations. Keep lab credentials separate. Stop both instances.
4. Complete G1–G7 and confirm the current destination image. Obtain separate GO
   for production activation. A failed or incomplete digest cannot proceed;
   publish a new RC and rerun both lab scenarios.
5. Historical conversion needs its own reviewed preview, operation plan and GO.
   Stable promotion needs a new GO. Neither follows from offline tests or RC publication.

The reader floor is rc.5, commit `246b890d8cf2b6a58e99bbbf0169aa5f846c23bc`,
image `sha256:32a034c96c2a675329e0aa38a3003a0352db8cec013ea74b6d04ac04cc8a9369`.
Keep existing pair cleanup tools outside the runtime image and do not run them
against v2 history until separately qualified. Use the distinct
[recovery and maintenance tools](cleanup.md) only within their approved operations.

## Reviewer

The maintainer cutting the tag is the final reviewer: compare the generated
list with the head text and make sure every `breaking-change` and `compat` PR is
explained.

## Activity review qualification

Review is opt-in. Each connector run applies all eligible approved corrections
across all configured accounts. `activity_review.QUALIFIED_EXECUTION` contains
the fixed 28-second minimum delay between confirmed requests. There is no count
cap. No ENV setting can lower the delay or add a count cap.
The first unresolved correction stops the run and retains later approvals.
Allow `(corrections - 1) * 28` seconds plus source, request and readback time.
The connector adds no run duration limit. Keep writers exclusive.
Qualification covers connector behavior. Each release records the Ghostfolio
version observed in its labs as information. A Ghostfolio version or image change
does not invalidate qualification. The 28-second delay comes from the lab measurement: the maximum observed
background chain was 18.19 seconds, with a 1.5x margin. If a future lab shows
a longer chain, revise the delay in a new connector release. Exact readback and
stop-on-uncertainty still protect the data.

The 2026-10-23 isolated proof used the published v3.1.0-rc.1 package against the
Ghostfolio version recorded in that proof. Six TRADE/DIVIDEND full-update/reverse
cases covered exact
numeric values, UTC dates, tags, ownership, unchanged profiles and Unicode notes
at 1999/2000 UTF-16 units. Thirteen observed PUTs each had exact financial
readback and independently attributed new market-data and later portfolio-cache
job completion. One matrix run stopped when its observer became unavailable;
its FAIL is retained. A separately authorized, journal-bound inverse completed
the final case and restored the original financial state. These observations
qualify isolated corrections; they do not qualify a burst of corrections.

### Select the tests

Run the full correction scenarios by default. Use a shorter regression and
reuse prior full proof only when the versioned Infra runner has an explicit
regression mode and the release path validates its result.

1. Find the last successful full correction proof. Record its revision,
   immutable digest and evidence reference. Review the cumulative diff from
   that revision to the candidate.
2. Run the full scenarios if the diff can change financial rules, identity,
   authentication, Ghostfolio transport or writes, pacing, exact readback,
   state, journal or recovery. A major runtime change or uncertainty also
   requires the full scenarios. A security package patch can use a shorter
   regression when targeted package and runtime checks support the review.
3. For an eligible shorter run, record the reviewed change, the checks and the
   reason it can reuse the earlier proof. Run the versioned regression on the
   exact signed candidate in both labs. Use synthetic input, read back exact
   results, confirm a repeat sends no duplicate write, and preserve the golden
   baseline. Verify both labs stopped.
4. Verify the selected mode and both exact-digest results before attestation.
   Keep the scope review and prior full proof with the candidate evidence.
   Hash the current run results in `lab-qualification.json`. To use the shorter
   run with the worker, follow [Automated release](#automated-release).

Use the current full runner if any of these checks are missing. A failed
candidate needs a new digest with the applicable lab proof.

### Full correction scenarios

The isolated proof above does not cover long correction chains. When the full
scenarios apply, run the [long-chain procedure](lab-burst-qualification.md) on
the exact RC in both labs. Measure the request-bound market-data and
portfolio-cache completion. Record the fixed delay and chain timings with the
image digest and observed Ghostfolio version. The activity API cannot report
this completion. Stop the financial run if a correction fails or its result is
uncertain. Never resend. If the lab shows a longer chain than the allowed limit,
revise the delay in a new RC. A required full run must pass before promotion
or production use.
The installed RC also passed network-denied normal-run correction/deferred-approval,
interruption/restart, no-resend, duplicate-reference and notes-compatible-reader
replays. Those tests prove connector behavior, not live background timing.
Private native evidence stays outside this public repository.

In the full scenarios, prove full and reverse PUT preservation, exact numeric
and date readback, Unicode note length and trimming, tags, ownership, profile
and background effects, duplicate references,
interruption at each journal transition, restart recovery and no repeat logical
request. Each lab must prove at least thirty consecutive corrections in one
account and across two accounts. Require gaps of at least D=28 seconds and each
request-bound background chain at most D/1.5 seconds. Inject uncertainty in the
middle of a chain. Prove exact readback, stop, retained approvals and no resend.
Failed preservation keeps affected corrections unavailable. Changed
security profiles currently require separate preservation evidence. Current
report windows cannot qualify historical legacy-global reference upgrades.

Publication requires its recorded GO. Both versioned empty/golden lab scenarios
must pass on the same immutable candidate digest before activation/stable
promotion. No duration or cycle count is added. Production activation, historical
conversion and stable publication retain separate GO. After notes-bearing writes,
retain a qualified extended reader; bare-v2 rc.5 alone is insufficient. Software
rollback preserves rows and does not restore data.

Downstream impact under ADR 0007: exact Ghostfolio response capture, comment
identity reading and a whitelisted update helper changed. DEGIRO stays pinned;
adoption needs a separate downstream change. No sibling writer or pin changes.

## Lab logging

Lab acceptance needs `LOG_LEVEL=DEBUG` for the bounded `LAB_EVIDENCE` records.
INFO logs do not include them. This setting does not authorize any live operation.

## Release runner rehearsal

Use the rehearsal to check the release sequence without GitHub, a registry,
the brokers or the shared labs. It writes synthetic service results in a new
private run directory. Use a full-mode plan for rehearsal.

```bash
run_root=$(mktemp -d)
python3 scripts/release_run.py plan \
  --commit "$(git rev-parse origin/main)" --candidate v4.3.12-rc.1 \
  --previous-tag v4.3.11 \
  --previous-digest sha256:d77891ed2e9c68ea3ff124386a878df48d53df0dcf22ebf509074a3df74790b5 \
  > "$run_root/plan.json"
XDG_RUNTIME_DIR="/run/user/$(id -u)" python3 scripts/release_run.py rehearse \
  "$run_root/plan.json" "$run_root/run" --detached
python3 scripts/release_run.py status "$run_root/run"
```

Read the status again after the worker finishes. Expect `mode: rehearsal`
and `status: complete`. Use the printed unit name to read phase changes
with `journalctl --user -u UNIT`. For an interrupted rehearsal, use
`reconcile "$run_root/run"` to read exact one-shot and journal evidence.
Use `resume "$run_root/run"` to recheck the evidence. A missing result
holds the release. The rehearsal only updates its own directory.

## Automated release

Use the lab host with a running systemd user manager. Make `gh`, Docker with
Buildx, and `cosign` available to its environment. Use the maintainer account
for GitHub. Prepare a clean worker checkout, a clean product checkout at the
release commit and the canonical Infra checkout. Make the product development
interpreter available to the Infra harness.

Generate a plan with the release arguments shown above. Use
`plan --infra-commit SHA` to pin the Infra revision. Use a revision on Infra
main that includes commit `796a293a` and its evidence verifier.

The worker uses `--lab-mode full` by default. It also reads older plans
without a lab mode as full plans. For an eligible release, check the prior
full proof and record the scope decision as described in
[Select the tests](#select-the-tests). Generate its plan with these arguments.

```bash
python3 scripts/release_run.py plan \
  --commit "$release_commit" --candidate "$candidate_tag" \
  --previous-tag "$previous_tag" --previous-digest "$previous_digest" \
  --infra-commit "$infra_commit" --lab-mode regression \
  --prior-full-revision "$prior_full_revision" \
  --prior-full-digest "$prior_full_digest" \
  --prior-full-evidence-ref "$prior_full_evidence_ref" \
  --scope-decision-ref "$scope_decision_ref" > "$plan_file"
```

Use the full prior Git revision and the immutable `sha256:` digest. Use
references that let the maintainer find the retained proof and scope decision.
Retain the approved plan with the private release evidence.

Obtain approval for the exact plan. Review the release commit, candidate and
stable tags, rollback digest, lab mode, and any regression references. Record
the approval reference and the SHA-256 of the plan file. The worker refuses an
incomplete regression plan. Use a full plan if the shorter run is ineligible.

```bash
python3 scripts/release_run.py start "$plan_file" "$run_directory" \
  --approval "$approval_reference" --plan-sha256 "$plan_digest" \
  --operation-ref "$operation_reference" --infra-checkout "$infra_checkout" \
  --product-checkout "$product_checkout" --product-python "$product_python"
```

Use a new private run directory outside all source checkouts. The command
prints the detached unit name. Follow the phases with
`journalctl --user -u UNIT`. Run `status "$run_directory"` to read the last
durable state. The worker acquires both shared lab leases before publication.
It retains the lease through verification of the stable release. The worker
checks the stopped status of both labs. It then uses Infra's
`--verify-evidence` with the selected mode and exact candidate digest.
A rejected verdict holds the release before the worker uploads the
qualification record. During promotion, the worker verifies the stable and
latest digests.

If a phase stops, preserve the run directory and its lease token file.
Use `reconcile "$run_directory"` to read the lab reservations, exact one-shot
identities and journal status. Use `resume "$run_directory"` to verify retained
results. The worker can adopt a fully verified pending phase. An unresolved
phase remains held. Do not retry its write. Follow the shared lab runbook to
recover and release an owned lease after stopped proof. The first live
adoption requires approval of the exact release and both stopped lab results.
