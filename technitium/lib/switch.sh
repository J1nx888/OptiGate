# Sourced by technitium/entrypoint.sh. A switch to another version: the config
# snapshot, the trial and the rollback.

# A tar of /etc/dns, taken while Technitium is stopped; prints its path.
# Keeps the newest KEEP_BACKUPS. Root's only: it holds the admin password.
snapshot_config() {  # snapshot_config FROM TO
  snapshot="$BACKUPS/$(date -u +%Y%m%dT%H%M%SZ)-$1-to-$2.tar"
  ( umask 077 && tar -cf "$snapshot" -C "$CONFIG" . ) || return 1
  ls -1 "$BACKUPS"/*.tar 2>/dev/null | LC_ALL=C sort | head -n -"$KEEP_BACKUPS" | while read -r old; do
    rm -f "$old"
  done
  printf '%s\n' "$snapshot"
}

restore_config() {  # restore_config TAR
  [ -f "$1" ] || return 1
  find "$CONFIG" -mindepth 1 -maxdepth 1 -exec rm -rf {} + || return 1
  tar -xf "$1" -C "$CONFIG"
}

# A switch a container stop cut short (state/switch.json still says
# "switching"): /etc/dns goes back to the snapshot taken for it.
recover_interrupted_switch() {
  [ "$(json_text "$STATE/switch.json" state)" = switching ] || return 0
  cut_id=$(json_text "$STATE/switch.json" id)
  cut_version=$(json_text "$STATE/switch.json" version)
  cut_snapshot=$(json_text "$STATE/switch.json" snapshot)
  if [ -z "$cut_snapshot" ]; then
    # Stopped before begin_switch saved /etc/dns: nothing had changed yet.
    switch_record "$cut_id" "$cut_version" rolled_back "The container stopped before the switch to $(named "$cut_version") began; nothing was changed."
    return 0
  fi
  if restore_config "$cut_snapshot"; then
    log "the switch to $(named "$cut_version") was cut short; restored /etc/dns from $cut_snapshot"
    switch_record "$cut_id" "$cut_version" rolled_back "The container stopped during the switch to $(named "$cut_version"); /etc/dns was restored from before the switch."
  else
    log "the switch to $(named "$cut_version") was cut short, and /etc/dns couldn't be restored from $cut_snapshot"
    switch_record "$cut_id" "$cut_version" rolled_back "The container stopped during the switch to $(named "$cut_version"), and /etc/dns couldn't be restored from $cut_snapshot."
  fi
}

# The controller's switch request, when it is new (its id isn't the last
# one taken, state/request-id): sets PENDING_ID and PENDING_VERSION. Not
# state/switch.json's id: select_version records switches of its own under
# new ids, and the controller's last request stays in requests/ after it ran.
pending_switch() {
  PENDING_ID=""
  PENDING_VERSION=""
  versions_enabled || return 1
  [ -f "$REQUESTS/switch.json" ] || return 1
  pending=$(json_text "$REQUESTS/switch.json" id)
  id_ok "$pending" || return 1
  [ "$pending" != "$(state_value request-id "")" ] || return 1
  PENDING_ID=$pending
  PENDING_VERSION=$(json_text "$REQUESTS/switch.json" version)
}

# Checks a switch request while the running version keeps answering: the
# target's sealed copies (sealed now, from the builder's output, when they
# aren't yet) and this image's .NET runtime. 0: stop Technitium and switch.
# Anything else is recorded in state/switch.json.
prepare_switch() {  # prepare_switch ID VERSION
  set_state request-id "$1"
  if [ "$2" = "$RUNNING" ]; then
    set_state current "$2"
    switch_record "$1" "$2" running "$(Named "$2") is already running."
    return 1
  fi
  if [ "$2" != "$BUNDLED" ]; then
    if ! version_ok "$2"; then
      switch_record "$1" "$2" failed "That isn't a Technitium version."
      return 1
    fi
    if ! ensure_sealed "$VERSIONS/dns/$2" "$ACTIVE/$2/app" "$(json_text "$REQUESTS/switch.json" app_sha256)" \
      || ! ensure_sealed "$VERSIONS/dns/plugins/$2/$IMAGE_BUILD_ID" "$ACTIVE/$2/plugin/$IMAGE_BUILD_ID" \
        "$(json_text "$REQUESTS/switch.json" plugin_sha256)"; then
      switch_record "$1" "$2" failed "Technitium $2's build doesn't match what was recorded when it finished, or was made for another OptiGate version; choose it again to rebuild it."
      return 1
    fi
    if ! missing=$(runtime_ok "$(runtime_needs "$ACTIVE/$2/app")"); then
      switch_record "$1" "$2" failed "Technitium $2 needs .NET $missing, which this OptiGate image doesn't have: update OptiGate first."
      return 1
    fi
  fi
  switch_record "$1" "$2" switching "Stopping Technitium to start $2."
}

# The watchdog stopped the server for a switch: /etc/dns is saved, and the
# next loop starts the target as a trial (TRIAL=switch).
begin_switch() {
  read -r SWITCH_ID SWITCH_TARGET < "$SWITCH_FLAG" || return 1
  SWITCH_FROM=$RUNNING
  if ! SWITCH_SNAPSHOT=$(snapshot_config "$SWITCH_FROM" "$SWITCH_TARGET"); then
    SWITCH_SNAPSHOT=""
    switch_record "$SWITCH_ID" "$SWITCH_TARGET" failed "Couldn't save /etc/dns before the switch; $(named "$SWITCH_FROM") runs again." || true
    return 0
  fi
  switch_record "$SWITCH_ID" "$SWITCH_TARGET" switching "Starting $(named "$SWITCH_TARGET")." || true
  use_version "$SWITCH_TARGET"
  install_plugin
  TRIAL=switch
}

# The start-up check of a version a switch just started. 0: it passed and
# is recorded, or a stop is under way. 1: the server was stopped, and the
# next loop starts what roll_back prepared.
trial_passed() {
  trial_result=0
  await_plugin "$SERVER_PID" || trial_result=$?
  [ -z "$STOPPING" ] || return 0
  if [ "$trial_result" -eq 0 ]; then
    finish_trial
    return 0
  fi
  stop_server "$SERVER_PID"
  if [ "$TRIAL" = switch ]; then
    roll_back "$trial_result"
    return 1
  fi
  switch_record "$SWITCH_ID" "$SWITCH_TARGET" failed "$(Named "$SWITCH_TARGET") failed its start-up check, and so did $(named "$RUNNING") after going back to it; the container restarts." || true
  exit 1
}

# The target failed its start-up check ($1: await_plugin's result):
# /etc/dns back to the snapshot, and the version before it on the next loop.
roll_back() {
  if [ "$1" -eq 2 ]; then
    SWITCH_REASON="$(Named "$SWITCH_TARGET") exited during its start-up check"
  else
    SWITCH_REASON="$(Named "$SWITCH_TARGET") failed its start-up check (the OptiGate DNS plugin didn't answer its probe)"
  fi
  SWITCH_REASON="$SWITCH_REASON; $(named "$SWITCH_FROM") runs again with the configuration from before the switch."
  if restore_config "$SWITCH_SNAPSHOT"; then
    log "restored /etc/dns from $SWITCH_SNAPSHOT"
  else
    log "couldn't restore /etc/dns from $SWITCH_SNAPSHOT"
  fi
  use_version "$SWITCH_FROM"
  install_plugin
  TRIAL=rollback
}

# The trial passed: a switch is recorded as running (after the clean-up, so
# the record is the last step), a rollback as rolled_back.
finish_trial() {
  SWITCH_SNAPSHOT=""
  if [ "$TRIAL" = switch ]; then
    set_state previous "$SWITCH_FROM" || true
    set_state current "$RUNNING" || true
    set_state start-failures 0 || true
    prune_active || true
    switch_record "$SWITCH_ID" "$RUNNING" running "$(Named "$RUNNING") passed its start-up check." || true
    log "switched from $(named "$SWITCH_FROM") to $(named "$RUNNING")"
  else
    switch_record "$SWITCH_ID" "$SWITCH_TARGET" rolled_back "$SWITCH_REASON" || true
    log "$SWITCH_REASON"
  fi
  TRIAL=""
}

# Sealed copies nothing will run again: versions that are neither current
# nor previous, and plugins built for another OptiGate version.
prune_active() {
  keep_current=$(state_value current "$BUNDLED")
  keep_previous=$(state_value previous "$BUNDLED")
  for dir in "$ACTIVE"/*; do
    [ -d "$dir" ] || continue
    if [ "${dir##*/}" != "$keep_current" ] && [ "${dir##*/}" != "$keep_previous" ]; then
      rm -rf "$dir"
      continue
    fi
    for plugin in "$dir"/plugin/*; do
      [ -d "$plugin" ] || continue
      [ "${plugin##*/}" = "$IMAGE_BUILD_ID" ] || rm -rf "$plugin"
    done
  done
}
