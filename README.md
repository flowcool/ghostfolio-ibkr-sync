<p align="center">
  <img src="docs/assets/hero.svg" alt="Ghostfolio IBKR Sync: controlled portfolio synchronization from Interactive Brokers to self-hosted Ghostfolio" width="100%">
</p>

<p align="center">
  <a href="https://github.com/flowcool/ghostfolio-ibkr-sync/releases"><img src="https://img.shields.io/github/v/release/flowcool/ghostfolio-ibkr-sync?display_name=tag&sort=semver" alt="Latest release"></a>
  <a href="https://github.com/flowcool/ghostfolio-ibkr-sync/actions/workflows/docker-publish.yml"><img src="https://github.com/flowcool/ghostfolio-ibkr-sync/actions/workflows/docker-publish.yml/badge.svg" alt="Build and checks"></a>
  <a href="https://github.com/flowcool/ghostfolio-ibkr-sync/security"><img src="https://img.shields.io/badge/security-CodeQL-2ea44f" alt="CodeQL analysis"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT%20NON--AI-5b6f8f" alt="MIT NON-AI License"></a>
</p>

<p align="center"><strong>Your Interactive Brokers trades, kept current in your self-hosted Ghostfolio.</strong><br>Preview. Import. Schedule.</p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="#configuration">Configuration</a> · <a href="#safety-first">Safety</a> · <a href="docs/troubleshooting.md">Troubleshooting</a> · <a href="https://github.com/flowcool/ghostfolio-ibkr-sync/discussions">Questions</a> · <a href="https://github.com/flowcool/ghostfolio-ibkr-sync/releases">Releases</a></p>

## What it does

IBKR sends no feed to Ghostfolio. This connector reads your IBKR **Flex** reports
and adds the matching activities to one [Ghostfolio](https://ghostfol.io) account:
trades, dividends, withholding tax and base-currency cash.

- Simulates by default. Nothing is written until you switch it on.
- Never deletes activities. It checks identities and duplicates before each write.
- One Docker container, amd64 and arm64, with a built-in schedule. Optional [correction review](docs/activity-review.md) and notifications.

## How it works

It reads Flex reports and Ghostfolio activities, maps securities and checks each
import. Simulation shows the proposed result. Live mode imports activities and
updates cash separately. A cash update does not prove that all activities were imported.

## Requirements

- Docker with Compose, and Ghostfolio **2.248.0+** (see [reviewed versions](docs/upstreams.md#ghostfolio-compatibility-review)).
- An IBKR **Flex Web Service** token and one Flex query per account
  ([field checklist](docs/ibkr-setup.md)). Include Corporate Actions, even when empty.
- A Ghostfolio **Security Token** and a target account in your IBKR base currency.
- A valid IANA `TZ`. Set it to the Ghostfolio server timezone.

## Quick start

Using an AI assistant? Point it to [llms.txt](llms.txt).

**1. Create a folder with this `compose.yaml`** (the repository ships the same file
as [compose.yaml](compose.yaml)):

```yaml
services:
  ibkr-sync-individual:
    image: ghcr.io/flowcool/ghostfolio-ibkr-sync:latest
    user: "10001:10001"
    restart: unless-stopped
    read_only: true
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    tmpfs: ["/tmp:rw,noexec,nosuid,size=16m,mode=1777"]
    env_file: .env
    environment:
      MAPPING_FILE: /app/mapping.yaml
      CORPORATE_ACTION_STATE_FILE: /state/corporate-actions.yaml
    volumes:
      - ./mapping.yaml:/app/mapping.yaml:ro
      - ./state:/state
    networks: [ghostfolio]

networks:
  ghostfolio:
    external: true
```

Use the Docker network of your Ghostfolio stack in place of `ghostfolio`
(`docker inspect <ghostfolio-container> --format '{{json .NetworkSettings.Networks}}'`).

**2. Prepare the private files.** Start from [mapping.yaml.example](mapping.yaml.example)
(`symbol_mapping`: ISIN → Yahoo ticker). The container runs as `10001:10001`; it
writes state with mode `0640` in directories `0750`, so a backup group can read it.

```sh
cp mapping.yaml.example mapping.yaml && chmod 600 mapping.yaml
mkdir -p state && chmod 700 state
sudo chown 10001:10001 mapping.yaml state
```

**3. Create `.env`** (mode `0600`):

```dotenv
IBKR_TOKEN=your-flex-token
IBKR_ACCOUNT_IDS=U1234567
IBKR_QUERY_IDS=123456
GHOST_ACCESS_TOKEN=your-ghostfolio-security-token
GHOST_HOST=http://ghostfolio:3333
GHOST_ACCOUNT_NAMES=IBKR Individual
TZ=Europe/Paris
DRY_RUN=true
CRON=
```

**4. Simulate, review, import once:**

```sh
docker compose run --rm ibkr-sync-individual                  # simulation: read the proposed activities
docker compose run --rm -e DRY_RUN=false ibkr-sync-individual  # import once (back up Ghostfolio first)
```

Check the result in Ghostfolio. A second run must add nothing.
**5. Schedule:** set `DRY_RUN=false` and `CRON=0 6 * * *` in `.env`, then `docker compose up -d`.

First import, missing currencies and Gather All Data: [First installation](docs/getting-started.md).

## Configuration

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `IBKR_TOKEN` | yes | none | Flex Web Service token. |
| `IBKR_ACCOUNT_IDS`, `IBKR_QUERY_IDS` | yes | none | Comma-separated account IDs and Flex query IDs, one query per account. |
| `GHOST_ACCESS_TOKEN` | yes | none | Ghostfolio Security Token. `GHOST_TOKEN` (legacy session bearer) replaces it; set only one. |
| `GHOST_HOST` | yes | none | Ghostfolio URL as seen from the container, e.g. `http://ghostfolio:3333`. |
| `GHOST_ACCOUNT_NAMES` | no | IBKR account IDs | Exact Ghostfolio account names, in the order of the IBKR accounts. |
| `TZ` | for writes | none | Valid IANA timezone. Missing or invalid forces simulation. |
| `DRY_RUN` | no | simulation | Only `false`, `0`, `no` or `off` write to Ghostfolio. |
| `CRON` | no | empty | Five numeric fields, e.g. `0 6 * * *`. Empty runs once. |
| `MAPPING_FILE` | no | `mapping.yaml` | Mapping YAML. A missing file stops the run; `""` runs without mapping. |
| `CORPORATE_ACTION_STATE_FILE` | for trades | none | Private persistent state. Missing: trades are held and the run exits 1. |
| `APPRISE_URLS` | no | empty | JSON list of [Apprise](https://github.com/caronc/apprise) URLs. |
| `LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |

All settings, mapping, review and date rules: [configuration reference](docs/configuration.md#configuration-reference).
Two accounts or an existing two-service install: [multiple accounts](docs/getting-started.md#multiple-accounts).
Update from older releases: [2.2](docs/upgrading-to-2.2.md) and [3.0](docs/upgrading-to-3.0.md) upgrade and rollback.

## Safety first

- Back up Ghostfolio before the first import and big upgrades. An image rollback does not undo writes.
- Imports never delete activities. Corrections need review or an explicit reconciliation profile ([activity review](docs/activity-review.md)).
- After an uncertain write, stop. Do not resend and do not delete state to clear a hold ([troubleshooting](docs/troubleshooting.md)).
- Keep the state directory private and persistent. Read [corporate-action safety](docs/corporate-actions.md) first.
- Keep tokens and logs private. Use `docker compose config --quiet` to avoid printing secrets.
- One process per target account. Stop the schedule before a manual run.

## Limitations

- Flex covers at most 365 days. Add older positions before newer sells need them.
- No options or FX trades. Corporate actions are held for manual handling.
- Account currencies must match. Cash is not converted.
- Dates depend on timezone: see [date rules](docs/configuration.md#date-rules-and-timezone-limits).

Full list: [limitations](docs/configuration.md#limitations) · [maintenance](docs/maintenance.md) · [cleanup](docs/cleanup.md).

## Docker image

`ghcr.io/flowcool/ghostfolio-ibkr-sync:latest` tracks the stable release.
Startup prints `ghostfolio-ibkr-sync version X.Y.Z — commit <12-character SHA>`.
[Releases](https://github.com/flowcool/ghostfolio-ibkr-sync/releases) ·
[Discussions](https://github.com/flowcool/ghostfolio-ibkr-sync/discussions) ·
[Issues](https://github.com/flowcool/ghostfolio-ibkr-sync/issues).

## Development and contribution

See [Contributing](CONTRIBUTING.md) and its [lab gates](CONTRIBUTING.md#scope-and-lab-gates).
Local development requires Python 3.14+ with the pinned packages
(CI and the container use Python 3.14).

## Credits and license

Forked from [obol89/ghostfolio-ibkr-sync](https://github.com/obol89/ghostfolio-ibkr-sync).
See [LICENSE](LICENSE) for the **MIT NON-AI License** and restrictions.
