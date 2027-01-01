#!/bin/sh
# One step of technitium-builder (docs/server/technitium.md, "Technitium
# versions"), run by build-loop.sh as the builder's own user:
#   announce  status/builder.json (its plugin build id and .NET SDK); a build
#             a restart cut short is reported failed
#   next      the controller's requests/build.json, when it is new: Technitium
#             <version> into dns/<version>/ (its release archive from
#             download.technitium.com, or a source build at the release tags
#             when the request says "from_source": true), then the OptiGate
#             DNS App published against it into
#             dns/plugins/<version>/<plugin build id>/
# Progress goes to status/build.json. What this script writes never runs
# before technitium/entrypoint.sh has copied it into root-owned active/ and
# checked it against the hashes reported here.
set -eu
umask 022

VERSIONS=${TECHNITIUM_VERSIONS_DIR:-/opt/technitium/versions}
BUILDER_DIR=${TECHNITIUM_BUILDER_DIR:-/opt/builder}
PLUGIN_SRC="$BUILDER_DIR/plugin"
KNOWN="$BUILDER_DIR/versions.json"
REQUEST="$VERSIONS/requests/build.json"
STATUS="$VERSIONS/status/build.json"
CACHE="$VERSIONS/cache"
KEEP_BUILDS=3
MIN_FREE_KB=1048576
ARCHIVE_BASE=https://download.technitium.com/dns/archive
SERVER_REPO=https://github.com/TechnitiumSoftware/DnsServer.git
LIBRARY_REPO=https://github.com/TechnitiumSoftware/TechnitiumLibrary.git

export HOME="$CACHE/home"
export DOTNET_CLI_HOME="$CACHE/home"
export NUGET_PACKAGES="$CACHE/nuget"
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_NOLOGO=1

# The request being handled, and what its build found out.
ID=""
VERSION=""
FROM_SOURCE=0
WORK=""
LOG=""
BUILD_ID=""
EXPECT_SHA=""
ARCHIVE_PROBLEM=""
ARCHIVE_TRUST=""
COMMIT_TRUST=""
SOURCE=""
TRUST=""
ARCHIVE_SHA=""
SERVER_COMMIT=""
LIBRARY_COMMIT=""
RUNTIME=""
APP_SHA=""
PLUGIN_SHA=""
APP_BUILT=0

# json_text, json_string, tree_sha256 and runtime_needs are written the same
# in technitium/entrypoint.sh (tests/test_technitium_builder.py).

# One string field of a one-line JSON file, or nothing.
json_text() {
  sed -n 's/.*"'"$2"'": *"\([^"]*\)".*/\1/p' "$1" 2>/dev/null | head -n 1
}

# Text for inside a JSON string: control characters dropped, backslashes
# and quotes escaped.
json_string() {
  printf '%s' "$1" | tr -d '\000-\037' | sed 's/\\/\\\\/g; s/"/\\"/g'
}

# One SHA-256 over a tree's regular files, paths and contents, in sorted
# path order; the seal and the build metadata are left out.
tree_sha256() {
  (cd "$1" && find . -type f ! -name .sealed ! -name .optigate.json -print0 \
    | LC_ALL=C sort -z | xargs -0 -r sha256sum | sha256sum | cut -c1-64)
}

# The .NET frameworks an app folder's DnsServerApp.runtimeconfig.json asks
# for, as "NAME/X.Y.Z" words.
runtime_needs() {
  tr -d ' \t\r\n' 2>/dev/null < "$1/DnsServerApp.runtimeconfig.json" \
    | grep -o '"name":"[A-Za-z.]*","version":"[0-9.]*"' \
    | sed 's/"name":"\([^"]*\)","version":"\([^"]*\)"/\1\/\2/' \
    | paste -sd ' ' -
}

note() {
  printf '%s\n' "$1" >> "$LOG"
}

# A JSON string, or null for nothing.
json_value() {
  if [ -z "$1" ]; then
    printf 'null'
  else
    printf '"%s"' "$(json_string "$1")"
  fi
}

# 0 when FIELD of a one-line JSON file is the literal true.
json_true() {  # json_true FILE FIELD
  grep -Eq "\"$2\": *true" "$1" 2> /dev/null
}

# The last 40 lines of this build's log, as a JSON array of strings.
log_tail_json() {
  if [ -z "$LOG" ] || [ ! -f "$LOG" ]; then
    printf '[]'
    return 0
  fi
  tail -n 40 "$LOG" | tr -d '\000-\010\013-\037' | tr '\011' ' ' | cut -c1-300 \
    | sed 's/\\/\\\\/g; s/"/\\"/g' \
    | awk 'BEGIN { printf "[" } { printf "%s\"%s\"", (NR > 1 ? ", " : ""), $0 } END { printf "]" }'
}

# status/build.json for the request being handled.
status() {  # status STATE DETAIL
  {
    printf '{"id": "%s", "version": %s, "state": "%s", "detail": %s, ' "$ID" "$(json_value "$VERSION")" "$1" "$(json_value "$2")"
    printf '"source": %s, "trust": %s, "archive_sha256": %s, ' "$(json_value "$SOURCE")" "$(json_value "$TRUST")" "$(json_value "$ARCHIVE_SHA")"
    printf '"server_commit": %s, "library_commit": %s, "runtime": %s, ' "$(json_value "$SERVER_COMMIT")" "$(json_value "$LIBRARY_COMMIT")" "$(json_value "$RUNTIME")"
    printf '"app_sha256": %s, "plugin_sha256": %s, "plugin_build_id": %s, ' "$(json_value "$APP_SHA")" "$(json_value "$PLUGIN_SHA")" "$(json_value "$BUILD_ID")"
    printf '"log_tail": %s, "updated_at": "%s"}\n' "$(log_tail_json)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  } > "$STATUS.tmp"
  mv -f "$STATUS.tmp" "$STATUS"
}

# Keeps this build's log as status/build.log and removes its work folders.
finish() {
  [ -z "$LOG" ] || cp "$LOG" "$VERSIONS/status/build.log" 2> /dev/null || true
  [ -z "$ID" ] || rm -rf "$CACHE/work/$ID" "$CACHE/src/$ID"
}

# The build failed: reported, its log kept, its work removed.
fail() {
  note "failed: $1"
  status failed "$1"
  finish
  exit 1
}

announce() {
  BUILD_ID=$(cat "$BUILDER_DIR/plugin-build-id")
  sdk=$(dotnet --version 2> /dev/null || echo unknown)
  printf '{"plugin_build_id": "%s", "sdk": %s, "started_at": "%s"}\n' \
    "$BUILD_ID" "$(json_value "$sdk")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$VERSIONS/status/builder.json.tmp"
  mv -f "$VERSIONS/status/builder.json.tmp" "$VERSIONS/status/builder.json"
  case "$(json_text "$STATUS" state)" in
    downloading|building)
      ID=$(json_text "$STATUS" id)
      VERSION=$(json_text "$STATUS" version)
      status failed "technitium-builder restarted during this build; choose the version again."
      ;;
  esac
}

next() {
  [ -f "$REQUEST" ] || return 0
  ID=$(json_text "$REQUEST" id)
  printf '%s\n' "$ID" | grep -Eq '^[0-9a-f]{32}$' || return 0
  [ "$ID" != "$(json_text "$STATUS" id)" ] || return 0
  VERSION=$(json_text "$REQUEST" version)
  FROM_SOURCE=0
  if json_true "$REQUEST" from_source; then
    FROM_SOURCE=1
  fi
  BUILD_ID=$(cat "$BUILDER_DIR/plugin-build-id")
  WORK="$CACHE/work/$ID"
  rm -rf "$WORK"
  mkdir -p "$WORK"
  LOG="$WORK/build.log"
  : > "$LOG"

  check_request
  if app_ready; then
    note "Technitium $VERSION is already built"
  else
    if [ "$FROM_SOURCE" = 1 ]; then
      from_source
    elif ! from_archive; then
      fail "Technitium $VERSION's release archive couldn't be used: $ARCHIVE_PROBLEM. Nothing was built; tick Build from source in the switch dialog to build it from its GitHub release tags instead."
    fi
    install_app
  fi
  if [ "$APP_BUILT" = 0 ] && plugin_ready; then
    note "the OptiGate DNS App is already built for Technitium $VERSION"
  else
    build_plugin
  fi
  status ready "Technitium $VERSION and its OptiGate DNS App are built."
  prune
  finish
}

# The version, the floor, free space, and what OptiGate knows about this
# release (versions.json) against what the request says.
check_request() {
  printf '%s\n' "$VERSION" | grep -Eq '^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,6}$' \
    || fail "'$VERSION' isn't a Technitium version (X.Y.Z)."
  floor=$(sed -n 's/.*"floor": *"\([0-9.]*\)".*/\1/p' "$KNOWN" | head -n 1)
  [ -n "$floor" ] || fail "$KNOWN names no floor."
  if [ "$(printf '%s\n%s\n' "$floor" "$VERSION" | sort -V | head -n 1)" != "$floor" ]; then
    fail "Technitium $VERSION is older than $floor, the oldest version OptiGate runs."
  fi
  free_kb=$(df -Pk "$VERSIONS" | awk 'NR == 2 { print $4 }')
  [ "${free_kb:-0}" -ge "$MIN_FREE_KB" ] || fail "Less than 1 GiB is free on the versions volume."

  request_sha=$(json_text "$REQUEST" archive_sha256)
  request_server=$(json_text "$REQUEST" server_commit)
  request_library=$(json_text "$REQUEST" library_commit)
  known=$(grep -F "\"version\": \"$VERSION\"" "$KNOWN" | head -n 1)
  if [ -n "$known" ]; then
    EXPECT_SHA=$(printf '%s\n' "$known" | sed -n 's/.*"archive_sha256": *"\([0-9a-f]*\)".*/\1/p')
    SERVER_COMMIT=$(printf '%s\n' "$known" | sed -n 's/.*"server_commit": *"\([0-9a-f]*\)".*/\1/p')
    LIBRARY_COMMIT=$(printf '%s\n' "$known" | sed -n 's/.*"library_commit": *"\([0-9a-f]*\)".*/\1/p')
    for pair in "$request_sha=$EXPECT_SHA" "$request_server=$SERVER_COMMIT" "$request_library=$LIBRARY_COMMIT"; do
      asked=${pair%%=*}
      if [ -n "$asked" ] && [ "$asked" != "${pair#*=}" ]; then
        fail "The request's checksum or commits for $VERSION differ from the ones OptiGate knows."
      fi
    done
    ARCHIVE_TRUST=known
    COMMIT_TRUST=known
  else
    EXPECT_SHA=$request_sha
    SERVER_COMMIT=$request_server
    LIBRARY_COMMIT=$request_library
    if [ -n "$EXPECT_SHA" ]; then
      ARCHIVE_TRUST=recorded
    else
      ARCHIVE_TRUST=first_use
    fi
    COMMIT_TRUST=tags
  fi
}

# An earlier build of VERSION that is complete and unchanged. A source
# request takes only a source build; an archive request takes either kind
# (an archive build only while it matches the checksum expected). Its
# metadata becomes this request's.
app_ready() {
  meta="$VERSIONS/dns/$VERSION/.optigate.json"
  [ -f "$meta" ] || return 1
  recorded=$(json_text "$meta" tree_sha256)
  if [ -z "$recorded" ] || [ "$(tree_sha256 "$VERSIONS/dns/$VERSION")" != "$recorded" ]; then
    return 1
  fi
  built_from=$(json_text "$meta" source)
  built_sha=$(json_text "$meta" archive_sha256)
  if [ "$FROM_SOURCE" = 1 ] && [ "$built_from" != source ]; then
    return 1
  fi
  if [ "$built_from" = archive ] && [ -n "$EXPECT_SHA" ] && [ "$built_sha" != "$EXPECT_SHA" ]; then
    return 1
  fi
  APP_SHA=$recorded
  SOURCE=$built_from
  ARCHIVE_SHA=$built_sha
  TRUST=$(json_text "$meta" trust)
  RUNTIME=$(json_text "$meta" runtime)
}

# Technitium's release archive for VERSION from download.technitium.com,
# checked against EXPECT_SHA when there is one, unpacked into WORK/app.
# 1: it can't be used, and ARCHIVE_PROBLEM says why.
from_archive() {
  url="$ARCHIVE_BASE/$VERSION/DnsServerPortable.tar.gz"
  status downloading "Downloading Technitium $VERSION's release archive."
  note "downloading $url"
  if ! curl -fsSL --proto =https --proto-redir =https --retry 3 --max-time 600 --max-filesize 209715200 \
      -o "$WORK/portable.tar.gz" "$url" >> "$LOG" 2>&1; then
    note "couldn't download $url"
    ARCHIVE_PROBLEM="the download from download.technitium.com failed (see the log)"
    return 1
  fi
  actual=$(sha256sum "$WORK/portable.tar.gz" | cut -c1-64)
  if [ -n "$EXPECT_SHA" ] && [ "$actual" != "$EXPECT_SHA" ]; then
    note "$url has SHA-256 $actual, not $EXPECT_SHA; not using it"
    if [ "$ARCHIVE_TRUST" = known ]; then
      ARCHIVE_PROBLEM="its SHA-256 is $actual, not $EXPECT_SHA as technitium/versions.json lists"
    else
      ARCHIVE_PROBLEM="its SHA-256 is $actual, not $EXPECT_SHA as recorded at its first download"
    fi
    return 1
  fi
  safe_unpack "$WORK/portable.tar.gz" "$WORK/app" || return 1
  for file in DnsServerApp.dll DnsServerApp.runtimeconfig.json DnsServerCore.ApplicationCommon.dll TechnitiumLibrary.dll TechnitiumLibrary.Net.dll; do
    if [ ! -f "$WORK/app/$file" ]; then
      note "$url has no $file at its top; not using it"
      ARCHIVE_PROBLEM="it has no $file at its top"
      return 1
    fi
  done
  SOURCE=archive
  ARCHIVE_SHA=$actual
  TRUST=$ARCHIVE_TRUST
}

# Unpacks a .tar.gz into DIR only when every member is a plain file or a
# directory, with a relative path and no ".."; ARCHIVE_PROBLEM says why not.
safe_unpack() {  # safe_unpack ARCHIVE DIR
  if ! members=$(tar -tzf "$1" 2>> "$LOG"); then
    note "couldn't list $1"
    ARCHIVE_PROBLEM="it isn't a readable .tar.gz"
    return 1
  fi
  if printf '%s\n' "$members" | grep -Eq '^/|(^|/)\.\.(/|$)'; then
    note "$1 has absolute paths or '..'; not using it"
    ARCHIVE_PROBLEM="it holds absolute paths or '..'"
    return 1
  fi
  if tar -tvzf "$1" 2>> "$LOG" | cut -c1 | grep -q '[^-d]'; then
    note "$1 has links or special files; not using it"
    ARCHIVE_PROBLEM="it holds links or special files"
    return 1
  fi
  rm -rf "$2"
  mkdir -p "$2"
  if ! tar -xzf "$1" -C "$2" --no-same-owner --no-same-permissions >> "$LOG" 2>&1; then
    note "couldn't unpack $1"
    ARCHIVE_PROBLEM="it couldn't be unpacked"
    return 1
  fi
  if [ -n "$(find "$2" ! -type f ! -type d -print | head -n 1)" ]; then
    note "$1 unpacked links or special files; not using it"
    ARCHIVE_PROBLEM="it unpacked links or special files"
    return 1
  fi
}

# Technitium VERSION built from its source at the release tags (DnsServer
# vX.Y.Z, TechnitiumLibrary dns-server-vX.Y.Z), each checked against its
# commit, the way Technitium's build.md builds it. Only when the request
# asks for it.
from_source() {
  if [ -z "$SERVER_COMMIT" ] || [ -z "$LIBRARY_COMMIT" ]; then
    fail "There are no release commits for Technitium $VERSION to check a source build against; choose Check for versions, then try again."
  fi
  status building "Building Technitium $VERSION from its source."
  note "building Technitium $VERSION from its source"
  src="$CACHE/src/$ID"
  rm -rf "$src" "$WORK/app"
  mkdir -p "$src"
  clone_at "$LIBRARY_REPO" "dns-server-v$VERSION" "$src/TechnitiumLibrary" "$LIBRARY_COMMIT"
  clone_at "$SERVER_REPO" "v$VERSION" "$src/DnsServer" "$SERVER_COMMIT"
  for project in TechnitiumLibrary.ByteTree TechnitiumLibrary.Net TechnitiumLibrary.Security.OTP; do
    dotnet_run build "$src/TechnitiumLibrary/$project/$project.csproj" -c Release || fail "Building $project failed."
  done
  dotnet_run publish "$src/DnsServer/DnsServerApp/DnsServerApp.csproj" -c Release || fail "Publishing DnsServerApp failed."
  cp -R "$src/DnsServer/DnsServerApp/bin/Release/publish" "$WORK/app"
  rm -rf "$src"
  SOURCE=source
  ARCHIVE_SHA=""
  TRUST=$COMMIT_TRUST
}

clone_at() {  # clone_at REPO TAG DIR COMMIT
  timeout 900 git clone --quiet --depth 1 --branch "$2" "$1" "$3" >> "$LOG" 2>&1 \
    || fail "Couldn't clone $1 at $2."
  head=$(git -C "$3" rev-parse HEAD)
  [ "$head" = "$4" ] || fail "$1 tag $2 is commit $head, not $4."
}

dotnet_run() {  # dotnet_run COMMAND ARGUMENTS...: logged, bounded, no build servers left running
  timeout 1800 dotnet "$@" --nologo --disable-build-servers -nodeReuse:false >> "$LOG" 2>&1
}

# WORK/app becomes dns/VERSION: a usable Technitium (the server, the three
# DLLs the plugin compiles against, a runtime requirement, no links) with
# its .optigate.json.
install_app() {
  for file in DnsServerApp.dll DnsServerApp.runtimeconfig.json DnsServerCore.ApplicationCommon.dll TechnitiumLibrary.dll TechnitiumLibrary.Net.dll; do
    [ -f "$WORK/app/$file" ] || fail "Technitium $VERSION's build has no $file."
  done
  if [ -n "$(find "$WORK/app" ! -type f ! -type d -print | head -n 1)" ]; then
    fail "Technitium $VERSION's build holds links or special files."
  fi
  RUNTIME=$(runtime_needs "$WORK/app")
  [ -n "$RUNTIME" ] || fail "Technitium $VERSION's DnsServerApp.runtimeconfig.json names no .NET runtime."
  APP_SHA=$(tree_sha256 "$WORK/app")
  FORMAT='{"version": "%s", "source": "%s", "trust": "%s", "archive_sha256": %s, '
  FORMAT="$FORMAT"'"server_commit": %s, "library_commit": %s, "runtime": %s, '
  FORMAT="$FORMAT"'"tree_sha256": "%s", "built_at": "%s"}\n'
  # shellcheck disable=SC2059  # the format is the three lines above
  printf "$FORMAT" \
    "$VERSION" "$SOURCE" "$TRUST" "$(json_value "$ARCHIVE_SHA")" "$(json_value "$SERVER_COMMIT")" "$(json_value "$LIBRARY_COMMIT")" \
    "$(json_value "$RUNTIME")" "$APP_SHA" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$WORK/app/.optigate.json"
  # Two renames on the same volume, so no reader sees a half-written
  # dns/VERSION; the tree it replaces leaves with WORK (finish).
  if [ -e "$VERSIONS/dns/$VERSION" ]; then
    mv "$VERSIONS/dns/$VERSION" "$WORK/replaced"
  fi
  mv "$WORK/app" "$VERSIONS/dns/$VERSION"
  APP_BUILT=1
}

plugin_ready() {
  dir="$VERSIONS/dns/plugins/$VERSION/$BUILD_ID"
  recorded=$(json_text "$dir/.optigate.json" tree_sha256)
  if [ -z "$recorded" ] || [ "$(tree_sha256 "$dir")" != "$recorded" ]; then
    return 1
  fi
  PLUGIN_SHA=$recorded
}

# The OptiGate DNS App published against VERSION's own DLLs, with the image's
# layout check (technitium/Dockerfile, stage plugin-build).
build_plugin() {
  status building "Building the OptiGate DNS App for Technitium $VERSION."
  note "publishing the OptiGate DNS App against Technitium $VERSION"
  rm -rf "$WORK/plugin-src" "$WORK/plugin"
  cp -R "$PLUGIN_SRC" "$WORK/plugin-src"
  dotnet_run publish "$WORK/plugin-src/src/OptiGate.Dns.App/OptiGate.Dns.App.csproj" -c Release \
    -o "$WORK/plugin" "-p:TechnitiumRefs=$VERSIONS/dns/$VERSION" \
    || fail "The OptiGate DNS App didn't build against Technitium $VERSION (see the log)."
  for file in OptiGate.Dns.App.dll OptiGate.Dns.App.deps.json OptiGate.Dns.Core.dll dnsApp.config; do
    [ -f "$WORK/plugin/$file" ] || fail "The published OptiGate DNS App has no $file."
  done
  if ls "$WORK/plugin" | grep -Eq '^(DnsServerCore|TechnitiumLibrary)'; then
    fail "The published OptiGate DNS App carries Technitium's own DLLs."
  fi
  PLUGIN_SHA=$(tree_sha256 "$WORK/plugin")
  sdk=$(dotnet --version 2> /dev/null || echo unknown)
  printf '{"version": "%s", "plugin_build_id": "%s", "sdk": %s, "tree_sha256": "%s", "built_at": "%s"}\n' \
    "$VERSION" "$BUILD_ID" "$(json_value "$sdk")" "$PLUGIN_SHA" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$WORK/plugin/.optigate.json"
  mkdir -p "$VERSIONS/dns/plugins/$VERSION"
  rm -rf "$VERSIONS/dns/plugins/$VERSION/$BUILD_ID"
  mv "$WORK/plugin" "$VERSIONS/dns/plugins/$VERSION/$BUILD_ID"
}

# Keeps the selected and the previous version (the entrypoint's state/), the
# KEEP_BUILDS newest builds and this one; plugins only for this build id.
prune() {
  current=$(cat "$VERSIONS/state/current" 2> /dev/null || true)
  previous=$(cat "$VERSIONS/state/previous" 2> /dev/null || true)
  newest=$(ls -1t "$VERSIONS/dns" | grep -Ev '^plugins$' | head -n "$KEEP_BUILDS")
  for dir in "$VERSIONS"/dns/*; do
    name=${dir##*/}
    if [ "$name" = plugins ] || [ ! -d "$dir" ]; then
      continue
    fi
    if [ "$name" = "$VERSION" ] || [ "$name" = "$current" ] || [ "$name" = "$previous" ] \
      || printf '%s\n' "$newest" | grep -qxF "$name"; then
      continue
    fi
    note "removing the build of Technitium $name"
    rm -rf "$dir" "$VERSIONS/dns/plugins/$name"
  done
  for dir in "$VERSIONS"/dns/plugins/*; do
    [ -d "$dir" ] || continue
    if [ ! -d "$VERSIONS/dns/${dir##*/}" ]; then
      rm -rf "$dir"
      continue
    fi
    for plugin in "$dir"/*; do
      [ -d "$plugin" ] || continue
      [ "${plugin##*/}" = "$BUILD_ID" ] || rm -rf "$plugin"
    done
  done
}

case "${1:-}" in
  announce) announce ;;
  next) next ;;
  *)
    echo "usage: build-version.sh announce|next" >&2
    exit 2
    ;;
esac
