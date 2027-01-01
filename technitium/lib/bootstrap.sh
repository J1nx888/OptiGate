# Sourced by technitium/entrypoint.sh. The first start: Technitium run once to
# apply the settings no environment variable covers.

# Stops the first-start server: TERM, then KILL after 30 s. Fails only when
# it had to be killed.
stop_bootstrap_server() {
  [ -n "$BOOT_PID" ] || return 0
  kill -TERM "$BOOT_PID" 2>/dev/null || true
  ( sleep 30 && kill -KILL "$BOOT_PID" 2>/dev/null ) &
  timer=$!
  status=0
  wait "$BOOT_PID" || status=$?
  kill "$timer" 2>/dev/null || true
  BOOT_PID=""
  [ "$status" -ne 137 ]
}

error_message() {
  printf '%s' "$1" | sed -n 's/.*"errorMessage":"\([^"]*\)".*/\1/p'
}

# True once /api/status answers "ok"; false after 90 s or once the server
# process is gone.
wait_for_api() {
  tries=0
  while [ "$tries" -lt 90 ]; do
    kill -0 "$BOOT_PID" 2>/dev/null || return 1
    case "$(curl -fsS -m 2 "$API/api/status" 2>/dev/null || true)" in
      *'"status":"ok"'*) return 0 ;;
    esac
    tries=$((tries + 1))
    sleep 1
  done
  return 1
}

# The password reaches curl on stdin, never on its command line, where any
# user on the host could read it.
login() {
  reply=$(printf '%s' "$ADMIN_PASSWORD" \
    | curl -fsS -m 30 --data-urlencode "user=admin" --data-urlencode "pass@-" "$API/api/user/login") || return 1
  case "$reply" in
    *'"status":"ok"'*) ;;
    *) log "login answered: $(error_message "$reply")"; return 1 ;;
  esac
  SESSION_TOKEN=$(printf '%s' "$reply" | sed -n 's/.*"token":"\([0-9a-f]\{64\}\)".*/\1/p')
  [ -n "$SESSION_TOKEN" ]
}

# Calls the API with the first-start session, its token on stdin. Technitium
# answers errors with HTTP 200, so the JSON status decides.
api_call() {  # api_call PATH [curl data arguments...]
  path=$1
  shift
  reply=$(printf 'Authorization: Bearer %s\n' "$SESSION_TOKEN" \
    | curl -fsS -m 30 -H @- "$@" "$API$path") || return 1
  case "$reply" in
    *'"status":"ok"'*) return 0 ;;
  esac
  log "$path answered: $(error_message "$reply")"
  return 1
}

bootstrap() {
  ensure_admin_password
  log "first start: applying OptiGate's settings"

  trap 'stop_bootstrap_server || true; exit 143' INT TERM
  # No --stop-if-bind-fails on this run: it listens on Technitium's default
  # 0.0.0.0:53, which systemd-resolved may hold, until the settings below
  # move DNS to $DNS_PORT. The password is in this process's environment
  # only, which only root in this container can read.
  DNS_SERVER_ADMIN_PASSWORD="$ADMIN_PASSWORD" "$DOTNET" "$APP" "$CONFIG" &
  BOOT_PID=$!

  wait_for_api || fail "the API on $API didn't answer within 90 s"
  login || fail "logging in as admin failed"
  # 127.0.0.153:53 is the box's own resolver for Squid (common/dns_layout.py
  # BOX_RESOLVER); controller/technitium_sync.py keeps both listeners.
  api_call /api/settings/set \
    --data-urlencode "dnsServerLocalEndPoints=0.0.0.0:$DNS_PORT,127.0.0.153:53" \
    --data "dnsAppsEnableAutomaticUpdate=false" \
    --data "dnsServerEnableCheckForUpdate=false" \
    --data "logQueries=false" \
    --data "saveCache=true" \
    --data "cacheMaximumEntries=100000" \
    --data "eDnsClientSubnet=false" \
    || fail "saving the settings failed"
  api_call /api/user/logout || fail "logging out failed"
  SESSION_TOKEN=""

  stop_bootstrap_server || fail "Technitium didn't stop within 30 s"
  trap - INT TERM
  date -u +%Y-%m-%dT%H:%M:%SZ > "$MARKER"
  log "first start done"
}
