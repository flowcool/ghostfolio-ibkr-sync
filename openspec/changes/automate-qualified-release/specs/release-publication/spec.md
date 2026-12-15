## ADDED Requirements

### Requirement: Start an approved release

The release runner SHALL offer a read-only plan and an explicit start using that plan. The plan SHALL show the repository, full commit on main, candidate and stable tags, previous stable release and rollback digest. A stable run starts only with recorded maintainer approval for those inputs and a verified reservation mechanism shared by automated and manual lab users. Until that mechanism exists, the live start SHALL refuse before a remote write. The full sequence SHALL be available for a detached rehearsal with isolated fake services. The runner SHALL revalidate them before writes and SHALL refuse drift or a competing run. Start SHALL return a run identifier. Closing the terminal SHALL leave the run active. The approval SHALL cover release publication only.

Baseline: `docs/releasing.md` documents the current manual commands and authorization boundary.

#### Scenario: Approve the exact release
- **WHEN** `python3 -m pytest -q tests/test_release_run.py -k authorization` exercises plan, start, conflicting ownership and a changed plan
- **THEN** the plan makes no writes, the approved inputs start one worker, and missing approval, drift and competing ownership refuse writes.

### Requirement: Qualify and promote one image

The runner SHALL use the normal GitHub release workflow and bind its successful candidate run to the exact tag, commit, signed index and amd64 and arm64 manifests. It SHALL acquire both lab reservations atomically against Infra, connector and manual users. It SHALL revalidate ownership immediately before each lab mutation. It SHALL require the versioned Infra qualification for that image, including the empty and golden results and verified stop for both. It SHALL retain private evidence and upload only the bounded qualification record with result hashes. It SHALL verify the uploaded record before stable publication and verify that the stable release and stable and latest image tags match the accepted candidate. It SHALL publish only the approved release version.

#### Scenario: Complete the release once
- **WHEN** `python3 -m pytest -q tests/test_release_run.py -k qualified_promotion` uses simulated release and lab services
- **THEN** both lab results bind the signed candidate and stopped cleanup, one attestation is verified, and stable and latest match the candidate. A failed gate, invalid result, incompatible runner, signing failure or mismatched digest stops before stable publication.

### Requirement: Report progress and recover safely

The runner SHALL record milestone changes, evidence references, the terminal result and the exact recovery action. Status SHALL remain readable after worker exit. Resume SHALL reuse only completed steps whose evidence and external state still match the approved plan. If a financial result or a publication write is uncertain, it SHALL stop dependent work, retain evidence, and require reconciliation before a new action. Uncertain writes SHALL never be resent automatically. A pre-promotion failure SHALL leave stable and latest untouched. A failure during promotion SHALL report any observed partial state and SHALL NOT overwrite a tag. Before launch, the runner SHALL persist the exact image, run and lab identities and reconciliation pointers. After supervisor loss, it SHALL inspect exact container and journal evidence in read-only mode. Verified stopped cleanup SHALL precede release of the lab reservations.

#### Scenario: Interrupted or uncertain release
- **WHEN** `python3 -m pytest -q tests/test_release_run.py -k recovery` kills a supervisor while a lab one-shot is active and also tests incomplete cleanup, a lost response and partial publication
- **THEN** status identifies the last verified milestone, safe resume reuses proven results, and uncertain writes cause no resend or dependent write. Read-only reconciliation identifies the surviving one-shot and its journal. Evidence and any unresolved reservation remain in place.
