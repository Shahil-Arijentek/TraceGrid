#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
APP="$ROOT/build/UsageMenuBar.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$ROOT/menubar/Info.plist" "$APP/Contents/Info.plist"
swiftc -O -parse-as-library -target arm64-apple-macos13 \
  "$ROOT"/menubar/src/*.swift \
  -o "$APP/Contents/MacOS/UsageMenuBar"
codesign --force --sign - "$APP"
echo "built $APP"
