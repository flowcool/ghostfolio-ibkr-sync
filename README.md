# Ghostfolio IBKR Sync

![Validate your IBKR Flex report and preview changes before you enable writes.](docs/assets/hero.svg)

**Sync your Interactive Brokers (IBKR) trades and dividends to self-hosted Ghostfolio with Docker Compose.** When you enable writes, the connector also updates your cash balance in the account's base currency.

[Quick start](#quick-start)

- **Skip manual imports.** Pull trades from IBKR Flex reports and check them against existing Ghostfolio activities.
- **See dividends after tax.** Import paid dividends and record matched withholding tax as a fee.
- **Preview before you import.** Simulation shows proposed changes without writing activities or cash to Ghostfolio.
- **Run it on your schedule.** Use one container with built-in cron on amd64 or arm64.

## How it works

The connector maps securities from the Flex report to Ghostfolio tickers. In live mode, it adds eligible activities and updates cash separately. A successful cash update does not confirm that all activities were imported.

## Quick start

You need Docker Compose and a reachable [Ghostfolio](https://ghostfol.io) instance. Check [version compatibility](docs/upstreams.md#ghostfolio-compatibility-review).
The example uses the existing Docker network of your Ghostfolio stack. See the [installation guide](docs/getting-started.md) for network setup and other deployment options.
Create a target account in your IBKR base currency and get your [Ghostfolio Security Token](docs/configuration.md#choose-authentication).
Get an IBKR Flex Web Service token and [configure one Flex query for the account](docs/ibkr-setup.md).
Include Corporate Actions and the dividend fields from the checklist.

**1. In a new folder, save this as `compose.yaml`.**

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
    name: ${GHOST_DOCKER_NETWORK:-ghostfolio}
```

**2. Create the private files, then edit `.env` and replace the example values.**

```sh
(
  umask 077
  cat > .env <<'ENV'
IBKR_TOKEN=your-flex-token
IBKR_ACCOUNT_IDS=U1234567
IBKR_QUERY_IDS=123456
GHOST_ACCESS_TOKEN=your-ghostfolio-security-token
GHOST_DOCKER_NETWORK=ghostfolio
GHOST_HOST=http://ghostfolio:3333
GHOST_ACCOUNT_NAMES='IBKR Individual'
TZ=Europe/Paris
DRY_RUN=true
CRON=
ENV
  printf '%s\n' 'symbol_mapping: {}' > mapping.yaml
  mkdir state
)
sudo chown 10001:10001 mapping.yaml state
```

Set `GHOST_HOST` to a host name or alias reachable on that network.
Use HTTPS outside a trusted Docker network. Match `TZ` to the Ghostfolio server timezone.
See the [mapping example](mapping.yaml.example) to map an ISIN to the correct Yahoo Finance ticker.

**3. Run a simulation and review the result.**

```sh
docker compose config --quiet &&
docker compose run --rm -e DRY_RUN=true -e CRON= ibkr-sync-individual
```

Check the target account, tickers, proposed trades, dividends, cash and any holds.
Simulation can initialize local state. Check the [cycle result](docs/configuration.md#cycle-result) before you proceed.

**4. Back up Ghostfolio, resolve any holds, then import once.**

```sh
docker compose run --rm -e DRY_RUN=false -e CRON= ibkr-sync-individual
```

Verify the result in Ghostfolio and follow the [first-import checks](docs/configuration.md#after-your-first-import).
To schedule future runs, set `DRY_RUN=false` and `CRON=0 6 * * *` in `.env`, then run `docker compose up -d`.

## Configuration

| Setting | What to set |
| --- | --- |
| `IBKR_TOKEN`, `IBKR_ACCOUNT_IDS`, `IBKR_QUERY_IDS` | Required Flex token, source account ID and query ID. |
| `GHOST_ACCESS_TOKEN`, `GHOST_HOST` | Required Security Token and reachable Ghostfolio URL. |
| `GHOST_ACCOUNT_NAMES` | Exact target account name. Defaults to the IBKR account ID. |
| `TZ` | IANA timezone. Missing or invalid values force simulation. |
| `DRY_RUN` | Defaults to simulation. Set `false` to enable writes. |
| `CRON` | Empty runs once. Set five numeric schedule fields for recurring runs. |

[Full configuration](docs/configuration.md#configuration-reference) · [Repository Compose file](compose.yaml) and [installation guide](docs/getting-started.md) · [Multiple accounts](docs/getting-started.md#multiple-accounts) · [AI assistant setup](llms.txt)

## Safety first

- Sync never deletes activities. Optional [activity review](docs/activity-review.md) can correct eligible records after approval or under an explicit profile.
- Keep `.env`, logs and persistent state private. The container runs as UID/GID `10001:10001`. It creates state files with mode `0640` and evidence directories with mode `0750`.
- Stop the scheduled service before a manual run. Use one process per target account.
- If a write result is uncertain, stop and follow [troubleshooting](docs/troubleshooting.md) before retrying. Keep your state and journals.
- Back up Ghostfolio before upgrades. An image rollback does not undo imports.

## Limitations

- Flex covers up to 365 days. Add older positions before importing sells that need them.
- Options and FX trades are skipped. [Corporate actions](docs/corporate-actions.md) can hold trades for review.
- Cash is updated in the account's base currency. The connector does not convert it.

[Full limitations](docs/configuration.md#limitations) · [Date rules](docs/configuration.md#date-rules-and-timezone-limits) · [Maintenance](docs/maintenance.md) · [Cleanup](docs/cleanup.md)

## Docker image

The `:latest` tag tracks the stable release. Find the running version and commit in the startup log.
See the [upgrade and rollback guide](docs/upgrading-to-3.0.md) or the [2.2 upgrade notes](docs/upgrading-to-2.2.md).

[Releases](https://github.com/flowcool/ghostfolio-ibkr-sync/releases) · [Build checks](https://github.com/flowcool/ghostfolio-ibkr-sync/actions/workflows/docker-publish.yml) · [Discussions](https://github.com/flowcool/ghostfolio-ibkr-sync/discussions) · [Issues](https://github.com/flowcool/ghostfolio-ibkr-sync/issues) · [Security](https://github.com/flowcool/ghostfolio-ibkr-sync/security)

## Development and contribution

See [Contributing](CONTRIBUTING.md) and its [lab gates](CONTRIBUTING.md#scope-and-lab-gates).
Local development requires Python 3.14+ with the pinned packages (CI and the container use Python 3.14).

## Credits and license

Forked from [obol89/ghostfolio-ibkr-sync](https://github.com/obol89/ghostfolio-ibkr-sync).
See [LICENSE](LICENSE) for the **MIT NON-AI License** and restrictions.
