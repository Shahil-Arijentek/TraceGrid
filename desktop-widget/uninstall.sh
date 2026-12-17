#!/usr/bin/env bash
set -euo pipefail

LABEL="com.shahil.usage-dashboard.desktop-widget"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UID_NUM="$(id -u)"

launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null || true
pkill -x UsageDesktopWidget 2>/dev/null || true
rm -f "$PLIST"
echo "uninstalled $LABEL"
