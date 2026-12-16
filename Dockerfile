FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e

WORKDIR /app

# Install supercronic for cron support.
# SHA256 of each release binary, verified against the official release asset.
# When bumping SUPERCRONIC_VERSION, update both sums — dependabot does not track
# this download, so a stale sum fails the build (which is the intended guard).
ARG SUPERCRONIC_VERSION=v0.2.52
ARG SUPERCRONIC_SHA256SUM_amd64=e618162b8c48b42027460defcfebf68349011c99c65e263a9965623a035be48f
ARG SUPERCRONIC_SHA256SUM_arm64=24b5a952bd025cb4d49f900b9c68e3d7c525e155296b08457cb9bc6514be2a1d
ARG TARGETARCH
# Upgrade the existing apt packages for Debian security fixes in the pinned base.
RUN apt-get update && apt-get install -y --no-install-recommends \
    apt libapt-pkg7.0 libzstd1 zlib1g libssl3t64 openssl openssl-provider-legacy passwd login.defs curl && \
    curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSLO "https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/supercronic-linux-${TARGETARCH}" && \
    case "${TARGETARCH}" in \
      amd64) EXPECTED="${SUPERCRONIC_SHA256SUM_amd64}" ;; \
      arm64) EXPECTED="${SUPERCRONIC_SHA256SUM_arm64}" ;; \
      *) echo "unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac && \
    echo "${EXPECTED}  supercronic-linux-${TARGETARCH}" | sha256sum -c - && \
    chmod +x "supercronic-linux-${TARGETARCH}" && \
    mv "supercronic-linux-${TARGETARCH}" /usr/local/bin/supercronic && \
    apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# The package is built from /build and installed into site-packages, so the
# runtime has no source tree to mount over; /build never reaches the final
# filesystem. pip is build-time only; removing it keeps its vendored packages
# out of the runtime image and its scans.
COPY pyproject.toml /build/pyproject.toml
COPY ghostfolio_ibkr_sync/*.py /build/ghostfolio_ibkr_sync/
RUN pip install --no-cache-dir --require-hashes -r requirements.txt \
    && pip install --no-cache-dir --no-deps /build \
    && rm -rf /build \
    && pip uninstall -y pip

# Derived by release preflight from the exact tag and source commit.
ARG APP_VERSION=dev
ARG APP_REVISION=unknown
ENV APP_VERSION=${APP_VERSION} APP_REVISION=${APP_REVISION}

COPY entrypoint.sh .
RUN chmod 0555 /app /app/entrypoint.sh \
    && chmod 0444 /app/requirements.txt

# Keep application files owned by root; runtime crontabs live under /tmp.
# Stable IDs let operators grant access to read-only bind mounts without relying
# on world permissions or a distro-assigned system UID.
RUN addgroup --gid 10001 appuser \
    && adduser --uid 10001 --no-create-home --gecos "" --ingroup appuser \
        --disabled-password --shell /usr/sbin/nologin appuser

USER appuser

ENTRYPOINT ["/app/entrypoint.sh"]
