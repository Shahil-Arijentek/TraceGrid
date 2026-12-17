#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
BIN="${TMPDIR:-/tmp}/usage-menubar-test"
STAGE="${TMPDIR:-/tmp}/usage-menubar-test-src"

trap 'rm -f "$BIN"; rm -rf "$STAGE"' EXIT

# swiftc only allows top-level code in a file named main.swift, so concatenate
# all test sources (glob order: 00-Harness, tests, zz-Exit) into one main.swift.
rm -rf "$STAGE"
mkdir -p "$STAGE"
cat "$ROOT"/menubar/test/*.swift > "$STAGE/main.swift"

swiftc -target arm64-apple-macos13 \
  "$ROOT/menubar/src/Models.swift" \
  "$ROOT/menubar/src/Store.swift" \
  "$STAGE"/main.swift \
  -o "$BIN"

"$BIN"
