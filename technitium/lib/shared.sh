# Sourced by technitium/entrypoint.sh. Written the same in
# technitium/builder/build-version.sh (tests/test_technitium_builder.py).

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
