#!/bin/sh
# technitium-builder's main loop (docs/server/technitium.md, "Technitium
# versions"). It starts as root only to create its own directories on the
# versions volume (dns/, status/, cache/, owned by BUILDER_UID). Then it runs
# as that user with no capabilities and hands each new build request from the
# controller to build-version.sh, one at a time.
set -eu

VERSIONS=${TECHNITIUM_VERSIONS_DIR:-/opt/technitium/versions}
BUILDER_UID=1000
POLL_SECONDS=5
HERE=$(dirname "$0")

if [ "$(id -u)" = 0 ]; then
  # Root here holds CHOWN but neither FOWNER nor DAC_OVERRIDE: it can't chmod
  # or write into a directory once BUILDER_UID owns it. So each directory is
  # made while root still owns it (0755, from the umask) and only then given
  # away; a restart only gives them away again. dns/plugins/ is made below,
  # by its owner.
  umask 022
  mkdir -p "$VERSIONS/dns" "$VERSIONS/status" "$VERSIONS/cache"
  chown "$BUILDER_UID:$BUILDER_UID" "$VERSIONS/dns" "$VERSIONS/status" "$VERSIONS/cache"
  exec setpriv --reuid="$BUILDER_UID" --regid="$BUILDER_UID" --clear-groups --inh-caps=-all --no-new-privs "$0" "$@"
fi

mkdir -p "$VERSIONS/dns/plugins"
trap 'exit 0' TERM INT
"$HERE/build-version.sh" announce
while :; do
  "$HERE/build-version.sh" next || true
  sleep "$POLL_SECONDS"
done
