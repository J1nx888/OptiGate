#!/bin/sh
# Puts the Technitium DLLs the OptiGate DNS plugin compiles and tests against
# into dns-plugin/refs/ (gitignored), for the version technitium/Dockerfile
# runs (tests/test_technitium_pins.py). First choice: Technitium's release
# archive for that version, checked by SHA-256. If that fails, or with
# TECHNITIUM_REFS_FROM_SOURCE=1, it builds them from Technitium's source at
# the release's commits. Needs curl, tar and sha256sum (or shasum); the
# source build also needs git and the .NET SDK.
set -eu

VERSION=15.6.0
ARCHIVE_URL="https://download.technitium.com/dns/archive/$VERSION/DnsServerPortable.tar.gz"
ARCHIVE_SHA256=928f1fe28241395a6f527aa2f1921293b78fcb5b69e7e7c74f889aadd85055f3
# The release tags' commits: DnsServer v$VERSION, TechnitiumLibrary dns-server-v$VERSION.
SERVER_COMMIT=70495af5b3caddb1244c2608514987b1622b1594
LIBRARY_COMMIT=a3d0ad691707094b766269f2d122b257f160819f
DLLS="DnsServerCore.ApplicationCommon TechnitiumLibrary TechnitiumLibrary.Net TechnitiumLibrary.IO BouncyCastle.Cryptography"

cd "$(dirname "$0")/.."
work=$(mktemp -d)

cleanup() {
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

warn() {
  echo "fetch-technitium-refs: $1" >&2
  if [ "${GITHUB_ACTIONS:-}" = true ]; then
    echo "::warning::fetch-technitium-refs: $1"
  fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d ' ' -f 1
  else
    shasum -a 256 "$1" | cut -d ' ' -f 1
  fi
}

# Copies each DLL found under $1 (build intermediates in obj/ skipped) into refs/.
copy_dlls() {
  for dll in $DLLS; do
    found=$(find "$1" -path '*/obj' -prune -o -type f -name "$dll.dll" -print | head -n 1)
    if [ -z "$found" ]; then
      warn "$dll.dll isn't in $2"
      return 1
    fi
    cp "$found" "refs/$dll.dll" || return 1
  done
}

# Runs as an if condition, where set -e doesn't apply: every step says how it failed.
from_archive() {
  curl -fsSL --retry 3 -o "$work/portable.tar.gz" "$ARCHIVE_URL" || {
    warn "couldn't download $ARCHIVE_URL"
    return 1
  }
  actual=$(sha256_of "$work/portable.tar.gz")
  if [ "$actual" != "$ARCHIVE_SHA256" ]; then
    warn "$ARCHIVE_URL has SHA-256 $actual, not the pinned $ARCHIVE_SHA256; not using it"
    return 1
  fi
  mkdir "$work/archive" && tar -xzf "$work/portable.tar.gz" -C "$work/archive" || {
    warn "couldn't unpack $ARCHIVE_URL"
    return 1
  }
  copy_dlls "$work/archive" "Technitium $VERSION's release archive"
}

# Clones $1 at tag $2 into $3 and stops unless the tag is still commit $4.
clone_at() {
  git clone --quiet --depth 1 --branch "$2" "$1" "$3"
  head=$(git -C "$3" rev-parse HEAD)
  if [ "$head" != "$4" ]; then
    echo "fetch-technitium-refs: $1 tag $2 is commit $head, not the pinned $4" >&2
    exit 1
  fi
}

from_source() {
  # The clones are outside dns-plugin/, so its nuget.config (nuget.org only)
  # wouldn't reach their restore: copy it above both. A machine whose own
  # NuGet settings name no feed still restores, and no other feed can supply
  # a package of the same name.
  mkdir -p "$work/src"
  cp nuget.config "$work/src/nuget.config"
  clone_at https://github.com/TechnitiumSoftware/TechnitiumLibrary.git "dns-server-v$VERSION" "$work/src/TechnitiumLibrary" "$LIBRARY_COMMIT"
  clone_at https://github.com/TechnitiumSoftware/DnsServer.git "v$VERSION" "$work/src/DnsServer" "$SERVER_COMMIT"
  dotnet build "$work/src/TechnitiumLibrary/TechnitiumLibrary.Net/TechnitiumLibrary.Net.csproj" -c Release -p:CopyLocalLockFileAssemblies=true --nologo -v quiet
  dotnet build "$work/src/DnsServer/DnsServerCore.ApplicationCommon/DnsServerCore.ApplicationCommon.csproj" -c Release --nologo -v quiet
  copy_dlls "$work/src" "the source build" || exit 1
}

mkdir -p refs
if [ "${TECHNITIUM_REFS_FROM_SOURCE:-}" != 1 ] && from_archive; then
  echo "Copied 5 Technitium DLLs from Technitium $VERSION's release archive into dns-plugin/refs/"
else
  warn "building Technitium $VERSION's DLLs from source instead"
  from_source
  echo "Copied 5 Technitium DLLs from a source build of Technitium $VERSION into dns-plugin/refs/"
fi
