#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
BIN="${TMPDIR:-/tmp}/usage-menubar-test"
STAGE="${TMPDIR:-/tmp}/usage-menubar-test-src"

trap 'rm -f "$BIN"; rm -rf "$STAGE"' EXIT

# swiftc only allows top-level code in a file named main.swift, so stage the
# test sources there under that name (repo keeps the ModelsTest.swift name).
rm -rf "$STAGE"
mkdir -p "$STAGE"
for f in "$ROOT"/menubar/test/*.swift; do
  cp "$f" "$STAGE/main.swift"
done

swiftc -target arm64-apple-macos13 \
  "$ROOT/menubar/src/Models.swift" \
  "$STAGE"/main.swift \
  -o "$BIN"

"$BIN"