#!/bin/sh
set -eu

# OptiGate's wrapper for Technitium DNS Server (docs/server/technitium.md).
# Every start prepares /config/dns and makes sure the API token exists. The
# first start also runs Technitium once in the background to apply the
# settings no environment variable covers; then it runs for real with
# --stop-if-bind-fails, so a busy port stops it instead of moving its API to
# 0.0.0.0.
#
# Both secrets are made here, never in .env (internal #192): the API token on the
# optigate_technitium_auth volume, which the controller and dashboard mount
# read-only, and the admin password on Technitium's own volume.

DOTNET=/usr/bin/dotnet
APP=/opt/technitium/dns/DnsServerApp.dll
CONFIG=/etc/dns
MARKER="$CONFIG/.optigate-bootstrapped"
PASSWORD_FILE="$CONFIG/optigate-admin-password"
DNS_DIR=/config/dns
AUTH_DIR=/auth
TOKEN_FILE="$AUTH_DIR/api-token"
DNS_PORT="${DNS_PORT:-5356}"
API_PORT="${TECHNITIUM_API_PORT:-5380}"
API="http://127.0.0.1:$API_PORT"
ADMIN_PASSWORD=""
API_TOKEN=""
BOOT_PID=""
SESSION_TOKEN=""

# ---- OptiGate DNS plugin (docs/server/technitium.md) -----------------------
# The image is the plugin's only source: it is copied into Technitium's apps
# folder before every start, so an edit made through Technitium's console
# never survives a restart.
PLUGIN_SOURCE=/opt/optigate/dns-app
PLUGIN_DIR=/etc/dns/apps/OptiGate
PROBE_NAME=optigate-probe.home.arpa
# Technitium answers devices unfiltered when the plugin isn't loaded (it fails
# open), so a container whose plugin doesn't answer its probe is stopped and
# Docker restarts it: devices get no DNS rather than unfiltered DNS.
WATCHDOG_GRACE_SECONDS=60
WATCHDOG_INTERVAL_SECONDS=10
WATCHDOG_MISSES=3
WATCHDOG_FLAG=/tmp/optigate-watchdog-stopped
# A server that doesn't stop within this after TERM is killed: a shutdown
# that hangs would otherwise keep answering devices without the plugin.
WATCHDOG_KILL_SECONDS=30

# ---- Technitium versions (docs/server/technitium.md, "Technitium versions") --
# The admin can run another Technitium release than this image's own. The
# controller relays the choice, technitium-builder builds it on the
# optigate_technitium_versions volume, and this script switches to it.
# Builder output runs only from a root-owned copy under active/, made once
# and checked against the hashes recorded when the build finished, so the
# builder can't change code that runs here afterwards.
VERSIONS=/opt/technitium/versions
STATE="$VERSIONS/state"
REQUESTS="$VERSIONS/requests"
ACTIVE="$VERSIONS/active"
BACKUPS="$VERSIONS/backups"
# Owner of what this script seals and records (the tests run as themselves).
ROOT_OWNER=0:0
BUNDLED=bundled
BUNDLED_VERSION="${TECHNITIUM_BUNDLED_VERSION:-unknown}"
BUNDLED_APP=$APP
BUNDLED_PLUGIN=$PLUGIN_SOURCE
IMAGE_BUILD_ID=""
RUNNING=$BUNDLED
SWITCH_FLAG=/tmp/optigate-switch-requested
KEEP_BACKUPS=3
START_FAILURES_MAX=2
SERVER_PID=""
WATCHDOG_PID=""
STOPPING=""
TRIAL=""
SWITCH_ID=""
SWITCH_TARGET=""
SWITCH_FROM=""
SWITCH_SNAPSHOT=""
SWITCH_REASON=""
PENDING_ID=""
PENDING_VERSION=""

# The functions, by role: technitium/lib, copied root-owned into the image.
# Only the tests, which start nothing, may source them from elsewhere.
LIB_DIR=/opt/optigate/entrypoint-lib
if [ "${OG_ENTRYPOINT_LIB:-}" = 1 ]; then
  LIB_DIR="${OG_ENTRYPOINT_LIB_DIR:-$LIB_DIR}"
fi
for part in common shared versions switch watchdog secrets bootstrap; do
  . "$LIB_DIR/$part.sh"
done
unset part LIB_DIR

# tests/test_technitium_version_switch.py sources this file with
# OG_ENTRYPOINT_LIB=1 to run its functions without starting anything.
[ "${OG_ENTRYPOINT_LIB:-}" = 1 ] && return 0

check_ports
prepare_dns_dir
ensure_api_token
prepare_versions
select_version
install_plugin

if [ ! -f "$MARKER" ]; then
  bootstrap
fi

run_with_watchdog
