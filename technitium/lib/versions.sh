# Sourced by technitium/entrypoint.sh. Which Technitium runs: sealed copies of
# builds, their runtime check, and the choice at start.

# 0 when this image's .NET runs every framework in $1 ("NAME/X.Y.Z" words):
# the same major version, at least that minor and patch. Prints the first
# one it can't run. controller/technitium_switch.py's RuntimeCheck uses
# the same rule before it asks for a switch.
runtime_ok() {
  "$DOTNET" --list-runtimes 2>/dev/null | awk -v needs="$1" '
    { split($2, v, "."); have[$1] = have[$1] " " (v[1] + 0) "." (v[2] + 0) "." (v[3] + 0) }
    END {
      n = split(needs, want, " ")
      if (n == 0) { print "an unknown runtime"; exit 1 }
      for (i = 1; i <= n; i++) {
        split(want[i], w, "/"); split(w[2], x, ".")
        found = 0
        m = split(have[w[1]], list, " ")
        for (j = 1; j <= m; j++) {
          split(list[j], y, ".")
          if (y[1] + 0 == x[1] + 0 && (y[2] + 0 > x[2] + 0 || (y[2] + 0 == x[2] + 0 && y[3] + 0 >= x[3] + 0))) found = 1
        }
        if (!found) { print w[1] " " w[2]; exit 1 }
      }
    }'
}

# state/switch.json: what became of switch ID (to VERSION), for the
# controller (controller/technitium_switch.py).
switch_record() {  # switch_record ID VERSION STATE DETAIL
  json="{\"id\": \"$1\", \"version\": \"$(json_string "$2")\", \"state\": \"$3\""
  json="$json, \"detail\": \"$(json_string "$4")\", \"running\": \"$RUNNING\""
  json="$json, \"previous\": \"$(state_value previous "$BUNDLED")\", \"snapshot\": \"$SWITCH_SNAPSHOT\""
  json="$json, \"updated_at\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}"
  write_json "$STATE/switch.json" "$json"
}

# state/running.json: what this start runs, rewritten at every start.
write_running() {
  versions_enabled || return 0
  runtimes=$("$DOTNET" --list-runtimes 2>/dev/null | awk '{ printf "%s\"%s %s\"", (NR > 1 ? ", " : ""), $1, $2 }')
  json="{\"version\": \"$RUNNING\", \"bundled_version\": \"$BUNDLED_VERSION\""
  json="$json, \"plugin_build_id\": \"$IMAGE_BUILD_ID\", \"started_at\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\""
  json="$json, \"runtime\": [$runtimes]}"
  write_json "$STATE/running.json" "$json"
}

# Anything in a tree but plain files and directories (links, devices).
tree_has_specials() {
  [ -n "$(find "$1" ! -type f ! -type d -print 2>/dev/null | head -n 1)" ]
}

# 0: DIR is a sealed copy whose files still hash to its seal.
sealed_ok() {
  [ -f "$1/.sealed" ] && ! tree_has_specials "$1" && [ "$(tree_sha256 "$1")" = "$(cat "$1/.sealed")" ]
}

# A root-owned copy of SRC at DST that must hash to HASH; DST is replaced
# only once the copy checks out.
seal_tree() {  # seal_tree SRC DST HASH
  sealing="$2.sealing"
  rm -rf "$sealing"
  if [ ! -d "$1" ]; then
    log "$1 doesn't exist: nothing to seal"
    return 1
  fi
  mkdir -p "$sealing"
  cp -R "$1"/. "$sealing"/
  chown -R "$ROOT_OWNER" "$sealing"
  chmod -R u=rwX,go=rX "$sealing"
  sealed_hash=$(tree_sha256 "$sealing")
  if tree_has_specials "$sealing" || [ "$sealed_hash" != "$3" ]; then
    log "$1 isn't the build recorded when it finished (hash $sealed_hash, expected $3); not using it"
    rm -rf "$sealing"
    return 1
  fi
  printf '%s\n' "$sealed_hash" > "$sealing/.sealed"
  rm -rf "$2"
  mv "$sealing" "$2"
}

# DST as a sealed copy: the one already there while it matches its seal
# (and HASH, when one is given), else a new copy of SRC that hashes to HASH.
ensure_sealed() {  # ensure_sealed SRC DST HASH
  if sealed_ok "$2" && { [ -z "$3" ] || [ "$(cat "$2/.sealed")" = "$3" ]; }; then
    return 0
  fi
  if [ -z "$3" ]; then
    log "$2 isn't sealed, and nothing names the hash to seal it with"
    return 1
  fi
  seal_tree "$1" "$2" "$3"
}

# 0: VERSION's sealed copies still match their seals, and this image's .NET runs it.
version_runnable() {
  sealed_ok "$ACTIVE/$1/app" && sealed_ok "$ACTIVE/$1/plugin/$IMAGE_BUILD_ID" \
    && runtime_ok "$(runtime_needs "$ACTIVE/$1/app")" > /dev/null
}

# What the next start runs: the bundled Technitium or a sealed version.
use_version() {  # use_version bundled|X.Y.Z
  RUNNING=$1
  if [ "$1" = "$BUNDLED" ]; then
    APP=$BUNDLED_APP
    PLUGIN_SOURCE=$BUNDLED_PLUGIN
  else
    APP="$ACTIVE/$1/app/DnsServerApp.dll"
    PLUGIN_SOURCE="$ACTIVE/$1/plugin/$IMAGE_BUILD_ID"
  fi
}

# The versions volume's root-owned half (requests/, state/, active/,
# backups/) and this image's plugin build id. Without the volume or the id,
# only the bundled Technitium runs.
prepare_versions() {
  [ -d "$VERSIONS" ] || return 0
  build_id=$(cat "$BUNDLED_PLUGIN/.build-id" 2>/dev/null || true)
  if ! printf '%s\n' "$build_id" | grep -Eq '^[0-9a-f]{64}$'; then
    log "WARNING: the image has no plugin build id, so only the bundled Technitium can run"
    return 0
  fi
  IMAGE_BUILD_ID=$build_id
  chown "$ROOT_OWNER" "$VERSIONS"
  chmod 0755 "$VERSIONS"
  mkdir -p "$STATE" "$REQUESTS" "$ACTIVE" "$BACKUPS"
  chown "$ROOT_OWNER" "$STATE" "$REQUESTS" "$ACTIVE" "$BACKUPS"
  chmod 0755 "$STATE" "$REQUESTS" "$ACTIVE"
  # The snapshots hold the admin password, and technitium-builder mounts this volume.
  chmod 0700 "$BACKUPS"
}

# What this start runs: the bundled Technitium, or the version selected in
# state/current from its sealed copy. A selected version without a sealed
# plugin for this image (OptiGate was updated) waits for the controller to
# build one ("needs_build"); one that failed its start-up check
# START_FAILURES_MAX times in a row gives way to the version before it.
select_version() {
  use_version "$BUNDLED"
  versions_enabled || return 0
  recover_interrupted_switch
  wanted=$(state_value current "$BUNDLED")
  [ "$wanted" != "$BUNDLED" ] || return 0
  if ! version_ok "$wanted"; then
    log "state/current holds '$wanted', which isn't a version; running the bundled Technitium"
    set_state current "$BUNDLED"
    return 0
  fi

  failures=$(state_value start-failures 0)
  case "$failures" in ''|*[!0-9]*) failures=0 ;; esac
  if [ "$failures" -ge "$START_FAILURES_MAX" ]; then
    fallback=$(state_value previous "$BUNDLED")
    if [ "$fallback" = "$wanted" ] || { [ "$fallback" != "$BUNDLED" ] && ! version_runnable "$fallback"; }; then
      fallback=$BUNDLED
    fi
    log "Technitium $wanted failed its start-up check $failures times in a row; going back to $(named "$fallback")"
    set_state current "$fallback"
    set_state start-failures 0
    use_version "$fallback"
    switch_record "$(new_id)" "$wanted" rolled_back "Technitium $wanted failed its start-up check $failures times in a row; $(named "$fallback") runs again."
    return 0
  fi

  if version_runnable "$wanted"; then
    use_version "$wanted"
    set_state start-failures $((failures + 1))
    return 0
  fi
  if [ ! -f "$ACTIVE/$wanted/plugin/$IMAGE_BUILD_ID/.sealed" ]; then
    if [ "$(json_text "$STATE/switch.json" state)" != needs_build ] \
      || [ "$(json_text "$STATE/switch.json" version)" != "$wanted" ]; then
      log "Technitium $wanted has no plugin built for this OptiGate version; the bundled $BUNDLED_VERSION runs until the controller has one built"
      switch_record "$(new_id)" "$wanted" needs_build "OptiGate was updated, so Technitium $wanted needs its OptiGate DNS App built again. The bundled $BUNDLED_VERSION runs until then."
    fi
    return 0
  fi
  log "Technitium $wanted can't run here (its sealed copy changed, or this image's .NET can't run it); running the bundled $BUNDLED_VERSION"
  set_state current "$BUNDLED"
  switch_record "$(new_id)" "$wanted" failed "Technitium $wanted couldn't start: its sealed copy no longer matches, or this image's .NET can't run it. The bundled $BUNDLED_VERSION runs; choose $wanted again to rebuild it."
}
