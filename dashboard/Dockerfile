# ---- Stage 1: build the SPA (spa/steps/08-build-deploy-ci.md) ----------
# Pinned by digest (node:24-bookworm-slim, index digest taken 2026-09-29):
# a moved tag can't change what gets built. Update it deliberately.
FROM node:24-bookworm-slim@sha256:0e0ff40c39bc087845bfb27465a0df4ea419520094bc35842ff83dd8cbe6f9b6 AS spa-build

ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0 \
    CI=1
WORKDIR /spa
# Corepack runs the exact Yarn version pinned (with its sha512) in
# package.json's "packageManager".
RUN corepack enable

# Dependencies first, so source edits don't bust this layer's cache.
# .yarnrc.yml carries the 7-day release-age gate and enableScripts: false;
# --immutable refuses to change yarn.lock.
COPY spa/package.json spa/yarn.lock spa/.yarnrc.yml spa/.npmrc ./
RUN yarn install --immutable

# The whole project (sources, configs, e2e specs -- tsc -b checks all of
# its referenced projects). .dockerignore keeps the host's node_modules,
# dist and test outputs out, so the install above isn't overwritten.
COPY spa/ ./
# Type-checks (tsc -b) and bundles; fails the image build on a type error.
RUN yarn build

# ---- Stage 2: the dashboard runtime (Python only; no Node.js) ----------
FROM python:3.12-slim

WORKDIR /app

COPY dashboard/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY common/*.py /app/
COPY common/data /app/data
COPY dashboard/dashboard.py dashboard/ca_download.py dashboard/kids_front.py dashboard/kids_page.py dashboard/block_page_server.py dashboard/captive_portal_server.py dashboard/adguard_config_sync.py dashboard/adguard_report_sync.py dashboard/sni_router_config_sync.py dashboard/dashboard_tls.py dashboard/diagnostic_poller_status.py dashboard/host_tuning_status.py dashboard/device_performance.py dashboard/ipv6_watch.py dashboard/schedule_coverage.py dashboard/traffic_counts.py dashboard/spa_host.py dashboard/admin_sessions.py dashboard/watch_page.py dashboard/landing_page.py /app/
COPY dashboard/services /app/services
COPY dashboard/webapi /app/webapi
COPY dashboard/static /app/static
# The built SPA; spa_host.py serves it at /app/ (default path /app/spa_dist).
COPY --from=spa-build /spa/dist /app/spa_dist

# Port 80 (block_page_server.py, started only when DASHBOARD_URL is set)
# needs CAP_NET_BIND_SERVICE -- but docker-compose.yml's own `cap_add`
# alone isn't enough for the non-root `proxy` user below to actually use
# it: confirmed live 2026-08-30 ("PermissionError: [Errno 13] Permission
# denied" on bind(), despite the container capability being present)
# that a container-level capability only reaches a non-root EXECVE if
# the exec'd BINARY also carries a matching file capability -- the exact
# same lesson as proxy/Dockerfile's own `setcap` for Squid, hit again
# here for a completely different process. Granting this to the whole
# `python3.12` binary (not just this one script) is broad in general,
# but this image only ever runs `python3 dashboard.py`, so it's
# equivalent in practice and is the standard fix for a non-root
# interpreter needing a privileged port (the same pattern node/python
# images needing port 80/443 commonly use).
#
# The sed below forces the base image's apt sources to HTTPS -- see
# controller/Dockerfile's own comment on this same fix for the full
# story (a live-confirmed plain-HTTP apt fetch corruption against
# deb.debian.org, HTTPS unaffected).
#
# `openssl` (added 2026-09-06, alongside libcap2-bin above): the Settings
# page's SSL-Bump CA cert management (regenerate / validate-and-replace an
# uploaded cert+key pair, dashboard.py's _validate_ca_cert_pair()/
# regenerate_ca_cert()) shells out to it rather than adding a Python
# crypto library dependency for one admin action -- same tool
# proxy/entrypoint.sh already uses to generate the default CA pair.
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends libcap2-bin openssl \
    && rm -rf /var/lib/apt/lists/* \
    && setcap 'cap_net_bind_service=+ep' "$(readlink -f "$(which python3)")"

# Run as the same user the squid helpers use (Debian's `proxy`, uid 13) so the
# SQLite database and its -wal/-shm files on the shared /config volume stay
# writable by both containers. A fresh named volume first mounted here is
# seeded with this ownership.
RUN mkdir -p /config /tls && chown -R proxy:proxy /config /tls /app
# The stored-secrets key file's directory (internal #176); see proxy/Dockerfile.
RUN mkdir -p /secrets && chown proxy:proxy /secrets && chmod 700 /secrets
USER proxy

EXPOSE 8788 80 443 3131

CMD ["python3", "dashboard.py"]
