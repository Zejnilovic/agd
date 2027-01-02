#!/usr/bin/env bash
# Builds agd <version>'s Windows packages, agd-<version>-windows-x64.zip and -arm64.zip, in <folder>. Each holds the
# launcher agd.exe, built from launcher/, bin/agd as agd.sh, which the launcher runs, and the license.
# The Release workflow runs it. Needs Go and zip, on any system.
#
# Usage: bash scripts/windows_zips.sh <version> <folder>

set -eu
[ $# = 2 ] || { echo "Usage: bash scripts/windows_zips.sh <version> <folder>" >&2; exit 2; }
version=$1
root=$(cd "$(dirname "$0")/.." && pwd)
out=$(cd "$2" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

cp "$root/bin/agd" "$tmp/agd.sh"
cp "$root/LICENSE" "$tmp/LICENSE"
for arch in x64 arm64; do
  case "$arch" in x64) goarch=amd64 ;; *) goarch=$arch ;; esac
  (cd "$root/launcher" && GOOS=windows GOARCH=$goarch go build -trimpath -o "$tmp/agd.exe" .)
  zip="$out/agd-$version-windows-$arch.zip"
  rm -f "$zip"
  (cd "$tmp" && zip -q -X "$zip" agd.exe agd.sh LICENSE)
done
