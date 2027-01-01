# Sourced by technitium/entrypoint.sh. The ports, the DNS volume, the API
# token and the admin password.

check_ports() {
  for port in "$DNS_PORT" "$API_PORT"; do
    case "$port" in
      ''|*[!0-9]*) log "DNS_PORT and TECHNITIUM_API_PORT must be port numbers"; exit 1 ;;
    esac
  done
}

valid_token() {  # valid_token VALUE: 64 lowercase hex characters
  [ "${#1}" -eq 64 ] || return 1
  case "$1" in *[!0-9a-f]*) return 1 ;; esac
}

# /config/dns and sets/ are 0755 root:root; events/ and counts/ are 2775
# root:13, so the dashboard (uid/gid 13) can delete the files it has read.
# Without CAP_FSETID a setgid bit only sticks while the group is root's own,
# so events/ and counts/ get their mode before their group.
prepare_dns_dir() {
  mkdir -p "$DNS_DIR/sets" "$DNS_DIR/events" "$DNS_DIR/counts"
  chown root:root "$DNS_DIR" "$DNS_DIR/sets" "$DNS_DIR/events" "$DNS_DIR/counts"
  chmod 0755 "$DNS_DIR" "$DNS_DIR/sets"
  chmod 2775 "$DNS_DIR/events" "$DNS_DIR/counts"
  chown root:13 "$DNS_DIR/events" "$DNS_DIR/counts"
}

# Writes stdin to FILE with MODE and OWNER: a temporary file in the same
# directory, renamed into place, so a reader never sees half a secret.
# The umask is set in a subshell: Technitium inherits this script's umask,
# and the files it writes on /config/dns must stay readable to the dashboard.
write_secret() {  # write_secret FILE MODE OWNER VALUE
  tmp="$1.tmp.$$"
  # Inside `if`, set -e is off: a failed step removes the temporary copy
  # instead of leaving a secret behind.
  if ! { ( umask 077 && printf '%s' "$4" > "$tmp" ) && chown "$3" "$tmp" && chmod "$2" "$tmp" && mv -f "$tmp" "$1"; }; then
    rm -f "$tmp"
    return 1
  fi
}

# The API token OptiGate uses: 64 lowercase hex characters in
# /auth/api-token, 0440 root:13, so the controller (root) and the dashboard
# (gid 13) can read it and nothing else can. Made at the first start, and
# again whenever the file is missing (that is how it is rotated) or damaged.
ensure_api_token() {
  mkdir -p "$AUTH_DIR"
  chown root:13 "$AUTH_DIR"
  chmod 0750 "$AUTH_DIR"
  rm -f "$AUTH_DIR"/*.tmp.*
  if [ -f "$TOKEN_FILE" ]; then
    API_TOKEN=$(cat "$TOKEN_FILE")
    valid_token "$API_TOKEN" && return 0
    log "the API token file is damaged; making a new one"
  else
    log "making a new API token"
  fi
  API_TOKEN=$(head -c 32 /dev/urandom | od -An -v -tx1 | tr -d ' \n')
  if ! valid_token "$API_TOKEN"; then
    log "could not make an API token"
    exit 1
  fi
  write_secret "$TOKEN_FILE" 0440 root:13 "$API_TOKEN"
}

# Technitium's admin password, kept on its own volume (0400 root) so a first
# start that is repeated uses the same one. Only the bootstrap start reads
# it; an admin who needs the console reads the file (docs/server/technitium.md).
# A damaged file is replaced only while Technitium has no admin yet (no
# auth.config); after that the password Technitium holds can't change here.
ensure_admin_password() {
  rm -f "$CONFIG"/optigate-admin-password.tmp.*
  ADMIN_PASSWORD=""
  if [ -f "$PASSWORD_FILE" ]; then
    ADMIN_PASSWORD=$(cat "$PASSWORD_FILE")
  fi
  if [ "${#ADMIN_PASSWORD}" -ge 16 ]; then
    return 0
  fi
  if [ -f "$CONFIG/auth.config" ]; then
    log "the admin password file is missing or damaged after Technitium made its admin; remove the optigate_technitium volume to start Technitium over (docs/server/technitium.md)"
    exit 1
  fi
  ADMIN_PASSWORD=$(head -c 18 /dev/urandom | base64 | tr -d '\n')
  write_secret "$PASSWORD_FILE" 0400 root:root "$ADMIN_PASSWORD"
}
