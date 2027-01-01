# Sourced by technitium/entrypoint.sh. The OptiGate DNS plugin and the
# watchdog that stops a server answering without it.

# For the watchdog, whose server is the main shell's child: waits up to
# WATCHDOG_KILL_SECONDS for $1 to exit after a TERM, then KILLs it.
wait_for_exit() {
  waited=0
  while kill -0 "$1" 2>/dev/null; do
    if [ "$waited" -ge "$WATCHDOG_KILL_SECONDS" ]; then
      kill -KILL "$1" 2>/dev/null || true
      return 0
    fi
    sleep 1
    waited=$((waited + 1))
  done
}

install_plugin() {
  if [ ! -f "$PLUGIN_SOURCE/OptiGate.Dns.App.dll" ] || [ ! -f "$PLUGIN_SOURCE/OptiGate.Dns.App.deps.json" ]; then
    log "The OptiGate DNS plugin is missing from this image ($PLUGIN_SOURCE); refusing to start Technitium without it"
    exit 1
  fi
  rm -rf "$PLUGIN_DIR"
  mkdir -p "$PLUGIN_DIR"
  cp -R "$PLUGIN_SOURCE"/. "$PLUGIN_DIR"/
  log "Installed the OptiGate DNS plugin into $PLUGIN_DIR"
}

# Prints "plugin" when the plugin answered the probe, "server" when only
# Technitium answered (the plugin isn't loaded), nothing when nothing answered.
probe() {
  answer=$(dig +time=2 +tries=1 -p "$DNS_PORT" @127.0.0.1 TXT "$PROBE_NAME" 2>/dev/null || true)
  case "$answer" in
    *'"policy='*) echo plugin ;;
    *'status: '*) echo server ;;
  esac
}

stop_unfiltered() {
  log "OptiGate DNS plugin isn't answering; stopping Technitium so devices get no DNS rather than unfiltered DNS"
  : > "$WATCHDOG_FLAG" 2>/dev/null || true
  kill -TERM "$1" 2>/dev/null || true
  waited=0
  while kill -0 "$1" 2>/dev/null && [ "$waited" -lt "$WATCHDOG_KILL_SECONDS" ]; do
    sleep 1
    waited=$((waited + 1))
  done
  if kill -0 "$1" 2>/dev/null; then
    log "Technitium didn't stop within $WATCHDOG_KILL_SECONDS s; killing it"
    kill -KILL "$1" 2>/dev/null || true
  fi
}

# The start-up check ($1 = the server's PID). Technitium loads its apps
# before it opens the DNS listener, so its first answer shows whether the
# plugin loaded; asked every second, for at most WATCHDOG_GRACE_SECONDS.
# 0: the plugin answered ("policy=none" counts: no policy already fails
# closed). 1: only Technitium answered, or nothing did in time. 2: the
# server exited.
await_plugin() {
  waited=0
  while kill -0 "$1" 2>/dev/null; do
    result=$(probe)
    if [ "$result" = plugin ]; then
      return 0
    fi
    if [ "$result" = server ] || [ "$waited" -ge "$WATCHDOG_GRACE_SECONDS" ]; then
      return 1
    fi
    sleep 1
    waited=$((waited + 1))
  done
  return 2
}

# Runs next to the server ($1 = its PID): the start-up check, then a probe
# every WATCHDOG_INTERVAL_SECONDS (WATCHDOG_MISSES misses in a row stop the
# server), and the controller's switch requests. A request that checks out
# stops the server and leaves SWITCH_FLAG for run_with_watchdog.
watch_plugin() {
  started=0
  await_plugin "$1" || started=$?
  if [ "$started" -eq 1 ]; then
    stop_unfiltered "$1"
    return 0
  fi
  [ "$started" -eq 0 ] || return 0
  if versions_enabled; then
    set_state start-failures 0 || true
  fi

  misses=0
  while kill -0 "$1" 2>/dev/null; do
    sleep "$WATCHDOG_INTERVAL_SECONDS"
    if pending_switch && prepare_switch "$PENDING_ID" "$PENDING_VERSION"; then
      printf '%s %s\n' "$PENDING_ID" "$PENDING_VERSION" > "$SWITCH_FLAG" || true
      kill -TERM "$1" 2>/dev/null || true
      wait_for_exit "$1"
      return 0
    fi
    if [ "$(probe)" = plugin ]; then
      misses=0
      continue
    fi
    misses=$((misses + 1))
    log "OptiGate DNS plugin probe got no answer ($misses of $WATCHDOG_MISSES)"
    if [ "$misses" -ge "$WATCHDOG_MISSES" ]; then
      stop_unfiltered "$1"
      return 0
    fi
  done
}

# Starts Technitium for real (with --stop-if-bind-fails), forwards TERM/INT
# to it (a stop always exits 143), and exits 1 when the watchdog stopped it,
# so Docker restarts the container. When the watchdog stopped it for a switch (SWITCH_FLAG), the
# loop starts the target instead: it must pass the start-up check at once,
# or /etc/dns and the version before it come back.
run_with_watchdog() {
  trap 'STOPPING=1; kill -TERM "$SERVER_PID" 2>/dev/null' TERM INT
  while :; do
    [ -z "$STOPPING" ] || exit 143
    rm -f "$WATCHDOG_FLAG" "$SWITCH_FLAG" || true
    # Technitium loads static sessions at every start once auth.config exists
    # (the bootstrap made it). The token is set for this one command, not
    # exported: it is in no compose file, not in `docker inspect`, and not in
    # the environment of the watchdog or the dig it runs.
    DNS_SERVER_AUTH_STATIC_SESSIONS="admin:$API_TOKEN" "$DOTNET" "$APP" "$CONFIG" --stop-if-bind-fails &
    SERVER_PID=$!
    # A TERM that came before SERVER_PID was set went to the PID before it.
    if [ -n "$STOPPING" ]; then
      stop_server "$SERVER_PID"
      exit 143
    fi
    write_running || true
    if [ -n "$TRIAL" ] && ! trial_passed; then
      continue
    fi
    watch_plugin "$SERVER_PID" &
    WATCHDOG_PID=$!
    exit_status=0
    wait "$SERVER_PID" || exit_status=$?
    kill "$WATCHDOG_PID" 2>/dev/null || true
    # A stop always exits 143. sh runs the trap only once its foreground
    # command is done, so a TERM during the start-up check or the trial's
    # clean-up stops the server before this wait, which then returns the
    # server's own status (0 for Technitium) instead of being interrupted.
    if [ -n "$STOPPING" ]; then
      wait "$SERVER_PID" 2>/dev/null || true
      exit 143
    fi
    if [ -f "$WATCHDOG_FLAG" ]; then
      exit 1
    fi
    if [ -f "$SWITCH_FLAG" ] && begin_switch; then
      continue
    fi
    exit "$exit_status"
  done
}

# Stops the server this shell started ($1): TERM, then KILL after WATCHDOG_KILL_SECONDS.
stop_server() {
  kill -TERM "$1" 2>/dev/null || true
  ( sleep "$WATCHDOG_KILL_SECONDS" && kill -KILL "$1" 2>/dev/null ) &
  timer=$!
  wait "$1" 2>/dev/null || true
  kill "$timer" 2>/dev/null || true
}
