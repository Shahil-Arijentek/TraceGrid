#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
APP="$ROOT/build/UsageDesktopWidget.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$ROOT/desktop-widget/Info.plist" "$APP/Contents/Info.plist"
swiftc -O -parse-as-library -target arm64-apple-macos13 \
  "$ROOT/menubar/src/Models.swift" \
  "$ROOT/menubar/src/Store.swift" \
  "$ROOT"/desktop-widget/src/*.swift \
  -o "$APP/Contents/MacOS/UsageDesktopWidget"
codesign --force --sign - "$APP"
echo "built $APP"
