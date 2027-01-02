#!/usr/bin/env bash
# Writes the WinGet manifests of agd <version>, package Zejnilovic.agd, into <folder>. The checksums of its Windows
# zips come from the release's <SHA256SUMS> file. The WinGet workflow checks the manifests and submits them to
# microsoft/winget-pkgs.
#
# Usage: bash scripts/winget.sh <version> <SHA256SUMS> <folder>

set -eu
[ $# = 3 ] || { echo "Usage: bash scripts/winget.sh <version> <SHA256SUMS> <folder>" >&2; exit 2; }
version=$1 sums=$2 out=$3 id=Zejnilovic.agd repo=https://github.com/Zejnilovic/agd
# The oldest schema with all the fields below: an older WinGet warns about a schema it doesn't know.
schema=1.10.0

checksum() { # <file>: its SHA-256 in capitals, as in WinGet's manifests
  local sum
  sum=$(awk -v file="$1" '$2 == file { print toupper($1) }' "$sums")
  [ -n "$sum" ] || { echo "no checksum for $1 in $sums" >&2; return 1; }
  echo "$sum"
}

x64=$(checksum "agd-$version-windows-x64.zip")
arm64=$(checksum "agd-$version-windows-arm64.zip")

manifest() { # <file ending> <type>: writes a manifest with the fields on stdin
  { echo "# yaml-language-server: \$schema=https://aka.ms/winget-manifest.$2.$schema.schema.json"
    echo
    echo "PackageIdentifier: $id"
    echo "PackageVersion: $version"
    cat
    echo "ManifestType: $2"
    echo "ManifestVersion: $schema"
  } >"$out/$id$1.yaml"
}

mkdir -p "$out"
manifest "" version <<EOF
DefaultLocale: en-US
EOF

manifest .installer installer <<EOF
InstallerType: zip
NestedInstallerType: portable
NestedInstallerFiles:
- RelativeFilePath: agd.exe
  PortableCommandAlias: agd
Commands:
- agd
Dependencies:
  PackageDependencies:
  - PackageIdentifier: Git.Git
Installers:
- Architecture: x64
  InstallerUrl: $repo/releases/download/v$version/agd-$version-windows-x64.zip
  InstallerSha256: $x64
- Architecture: arm64
  InstallerUrl: $repo/releases/download/v$version/agd-$version-windows-arm64.zip
  InstallerSha256: $arm64
EOF

manifest .locale.en-US defaultLocale <<EOF
PackageLocale: en-US
Publisher: Sasa Zejnilovic
PublisherUrl: https://github.com/Zejnilovic
PublisherSupportUrl: $repo/issues
PackageName: agd
PackageUrl: https://zejnilovic.github.io/agd/
License: MIT
LicenseUrl: $repo/blob/v$version/LICENSE
ShortDescription: Install, update and combine agentic setups from git repositories (experimental on Windows)
Description: |-
  agd installs agentic setups (instructions, agents, skills and hooks for coding agents) from git repositories into your projects, and updates them without overwriting what your project changed. It runs with the Git Bash of Git for Windows.
  Windows support is experimental.
Tags:
- agents-md
- ai-agents
- claude-code
- cli
- coding-agents
- developer-tools
- github-copilot
ReleaseNotesUrl: $repo/releases/tag/v$version
InstallationNotes: |-
  agd's Windows support is experimental: its questions in a terminal aren't tested on Windows. Commit your project before you run agd, review its changes with git diff, and report what breaks: $repo/issues
EOF
