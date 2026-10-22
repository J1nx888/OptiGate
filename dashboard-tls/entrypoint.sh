#!/bin/sh
set -eu

CERT=/tls/dashboard.pem
# Same meaning the dashboard's own listen address used to have: 127.0.0.1
# = this machine only (SSH port-forward for remote access), 0.0.0.0 = any
# device on the LAN. Read by haproxy.cfg's bind line.
export DASHBOARD_BIND="${DASHBOARD_BIND:-127.0.0.1}"

# kids-tls runs this image with kids.cfg and the copy of haproxy that may
# bind port 443 (see the Dockerfile).
HAPROXY_CFG="${HAPROXY_CFG:-/etc/haproxy/haproxy.cfg}"
HAPROXY_BIN="${HAPROXY_BIN:-haproxy}"

# The dashboard issues the certificate at its own startup (it holds the
# CA key; this container never sees it). On a fresh install this service
# can start first, so wait for it.
waited=0
while [ ! -s "$CERT" ]; do
  if [ $((waited % 30)) -eq 0 ]; then
    echo "dashboard-tls: waiting for the dashboard to issue $CERT" >&2
  fi
  waited=$((waited + 2))
  sleep 2
done

# The dashboard renews the certificate in place (expiry, a replaced CA,
# a changed address). HAProxy only reads it at startup, so reload the
# master (SIGUSR2, -W mode) whenever the file changes. A separate
# process, so it keeps running after the exec below; $$ is this shell's
# PID, which becomes haproxy's.
haproxy_pid=$$
(
  set +e
  last=$(cksum "$CERT" 2>/dev/null)
  while sleep 60; do
    now=$(cksum "$CERT" 2>/dev/null)
    if [ -n "$now" ] && [ "$now" != "$last" ]; then
      last=$now
      echo "dashboard-tls: certificate changed -- reloading" >&2
      kill -USR2 "$haproxy_pid"
    fi
  done
) &

exec "$HAPROXY_BIN" -W -db -f "$HAPROXY_CFG"
