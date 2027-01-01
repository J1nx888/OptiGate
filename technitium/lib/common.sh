# Sourced by technitium/entrypoint.sh. Names, ids, logging and the state files
# every part uses.

# A release in a sentence: "Technitium 16.0.0", or "the bundled Technitium"
# (never "Technitium bundled"). Named starts a sentence.
named() { if [ "$1" = "$BUNDLED" ]; then echo "the bundled Technitium"; else echo "Technitium $1"; fi; }

Named() { if [ "$1" = "$BUNDLED" ]; then echo "The bundled Technitium"; else echo "Technitium $1"; fi; }

versions_enabled() {
  [ -n "$IMAGE_BUILD_ID" ]
}

id_ok() {
  printf '%s\n' "$1" | grep -Eq '^[0-9a-f]{32}$'
}

version_ok() {
  printf '%s\n' "$1" | grep -Eq '^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,6}$'
}

# A new id for a switch this script records on its own.
new_id() {
  sed 's/-//g' /proc/sys/kernel/random/uuid
}

state_value() {  # state_value NAME DEFAULT
  value=$(cat "$STATE/$1" 2>/dev/null || true)
  printf '%s\n' "${value:-$2}"
}

set_state() {  # set_state NAME VALUE
  printf '%s\n' "$2" > "$STATE/$1.tmp" && mv -f "$STATE/$1.tmp" "$STATE/$1"
}

write_json() {  # write_json FILE JSON: replaced whole, mode 0644
  printf '%s\n' "$2" > "$1.tmp" && chmod 0644 "$1.tmp" && mv -f "$1.tmp" "$1"
}

log() {
  echo "technitium: $*" >&2
}

# Exits without the marker, so the next container start tries again.
fail() {
  log "first start failed: $1"
  stop_bootstrap_server || true
  exit 1
}
