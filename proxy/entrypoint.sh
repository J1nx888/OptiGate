#!/bin/sh
set -eu

CONFIG_DIR=/config
SSL_DIR="$CONFIG_DIR/ssl_cert"
mkdir -p "$CONFIG_DIR" "$SSL_DIR"

# Make the shared volume writable by the `proxy` user before anything opens
# the database. The dashboard container also runs as `proxy` and both
# processes read/write the same SQLite file (+ its -wal/-shm sidecars); a
# root-owned file here means one side gets "attempt to write a readonly
# database". This also repairs a volume left root-owned by an older build.
chown -R proxy:proxy "$CONFIG_DIR" 2>/dev/null || true

# The key file that encrypts the secrets stored in the database lives on its
# own volume (internal #176, common/stored_secrets.py). Owned by `proxy` and closed
# to everyone else, including on a volume an older build left otherwise.
mkdir -p /secrets
chown proxy:proxy /secrets 2>/dev/null || true
chmod 700 /secrets 2>/dev/null || true

export OG_DB_PATH="$CONFIG_DIR/optigate.db"

# Seed defaults (idempotent -- safe every start, changes nothing on an
# already-configured database) and bootstrap the env-seeded settings. Run as
# `proxy` (via runuser, util-linux) so the DB and WAL sidecars are created
# with the right owner. If runuser somehow isn't present, fall back to root
# -- the chown above and below still leaves the volume proxy-owned before
# squid starts.
if command -v runuser >/dev/null 2>&1; then
  AS_PROXY="runuser -u proxy --"
else
  AS_PROXY=""
fi

$AS_PROXY python3 /opt/optigate/defaults/seed_defaults.py
$AS_PROXY python3 - << PYEOF
import sys
sys.path.insert(0, "/opt/optigate")
import db
conn = db.get_conn()
db.init_db(conn)
db.set_setting_if_absent(conn, "local_network", "${LOCAL_NETWORK:-192.168.1.0/24}")
db.set_setting_if_absent(conn, "block_page_mode", "terminate")
conn.commit()
# Create the stored-secrets key now, before the dashboard and controller
# start, so they all find the same one. A failure here must not stop the
# proxy: those secrets are then unavailable and the Events page says why.
try:
    import stored_secrets
    stored_secrets.ensure_key()
except Exception as exc:
    print(f"stored-secrets key not ready: {exc}", file=sys.stderr)
PYEOF

# Generate the SSL-bump CA certificate on first run. This is what gets
# installed as a trusted root on client devices -- the private key never
# leaves this container.
if [ ! -f "$SSL_DIR/ca_cert.pem" ] || [ ! -f "$SSL_DIR/ca_key.pem" ]; then
  echo "Generating a new SSL-bump CA certificate..."
  # basicConstraints=CA:TRUE and keyCertSign are required for Squid to mint
  # per-site leaf certs from this key. openssl 3 (bookworm) usually adds them
  # for -x509 via the default config, but make it explicit so cert generation
  # doesn't silently depend on the base image's openssl.cnf.
  # umask 077: the key is created readable by its owner only, never
  # world-readable on the shared config volume even for a moment (internal #66).
  ( umask 077
  openssl req -new -newkey rsa:2048 -sha256 -days 3650 -nodes -x509 \
    -keyout "$SSL_DIR/ca_key.pem" \
    -out "$SSL_DIR/ca_cert.pem" \
    -subj "/O=${CA_ORG:-OptiGate}/CN=${CA_COMMON_NAME:-OptiGate CA}" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" )
fi

# Build Squid's SSL certificate cache afresh at every start. It is only a
# cache of minted leaf certificates, and one left half-written by a killed
# Squid makes security_file_certgen crash at every start after, which a
# `docker compose restart proxy` (the container's files kept) never
# repaired. Unlike /var/spool/squid and /var/log/squid, the squid-openssl
# package does not pre-create /var/lib/squid itself -- security_file_certgen
# -c creates ssl_db but not a missing parent.
mkdir -p /var/lib/squid
rm -rf /var/lib/squid/ssl_db
/usr/lib/squid/security_file_certgen -c -s /var/lib/squid/ssl_db -M 4MB
chown -R proxy:proxy /var/lib/squid "$SSL_DIR" "$CONFIG_DIR" 2>/dev/null || true
# Every start, not just at generation: repairs a key an earlier version
# created at the default 0644 (internal #66). Squid and the dashboard both run as
# the `proxy` owner, so 0600 costs nothing.
chmod 600 "$SSL_DIR/ca_key.pem" 2>/dev/null || true

# Render squid.conf, then conditionally append the friendly-block-page
# redirect if DASHBOARD_URL is configured.
cp /etc/squid/squid.conf.template /etc/squid/squid.conf
#
# The page is on the kids' origin, https://optigate.home/blocked (GH
# #209), so a child's device needs nothing from the admin port. The name
# is read once here: after renaming the household on the Settings page,
# restart this container. If it cannot be read, the old address on the
# admin port is used, which leads to the new one.
if [ -n "${DASHBOARD_URL:-}" ]; then
  # The command starts its own line: every python3 here runs as the proxy
  # user (tests/test_db_sidecar_ownership.py).
  BLOCKED_URL=$(
$AS_PROXY python3 -c 'import sys; sys.path.insert(0, "/opt/optigate"); import db; from household_origins import HouseholdOrigins; print(HouseholdOrigins.for_household(db.get_conn()).blocked_page)' 2>/dev/null || true
  )
  # The address goes into squid.conf: only a plain URL's characters (internal #463).
  case "$BLOCKED_URL" in
    *[!a-z0-9.:/-]*) BLOCKED_URL="${DASHBOARD_URL}/blocked" ;;
    https://*.home/blocked) ;;
    *) BLOCKED_URL="${DASHBOARD_URL}/blocked" ;;
  esac
  echo "deny_info ${BLOCKED_URL} authz_refused" >> /etc/squid/squid.conf
fi

exec squid -N -f /etc/squid/squid.conf
