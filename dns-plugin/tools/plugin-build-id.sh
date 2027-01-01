#!/bin/sh
# Prints the OptiGate DNS App's plugin build id: one SHA-256 over the plugin's
# inputs (global.json, Directory.Build.props, Directory.Packages.props and
# src/, build outputs left out) in sorted path order. technitium/Dockerfile and
# technitium/builder/Dockerfile both run it, so a plugin built on the box runs
# only with the source the technitium image carries (docs/server/technitium.md,
# "Technitium versions").
# Usage: plugin-build-id.sh [DIR]   (DIR holds those inputs; default: dns-plugin/)
set -eu

cd "${1:-$(dirname "$0")/..}"
for input in global.json Directory.Build.props Directory.Packages.props src; do
  if [ ! -e "$input" ]; then
    echo "plugin-build-id: $(pwd)/$input is missing" >&2
    exit 1
  fi
done

find global.json Directory.Build.props Directory.Packages.props src \
  \( -name bin -o -name obj -o -name TestResults \) -prune -o -type f -print0 \
  | LC_ALL=C sort -z \
  | xargs -0 -r sha256sum \
  | sha256sum \
  | cut -c1-64
