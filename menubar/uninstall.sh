#!/usr/bin/env bash
set -euo pipefail

# Uninstall the UsageMenuBar LaunchAgent:
#   1. bootout the agent (the app quits when its job is booted out)
#   2. delete ~/Library/LaunchAgents/com.shahil.usage-dashboard.menubar.plist
#
# The built app in build/ is left in place; re-run menubar/install.sh to use it.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
LABEL="com.shahil.usage-dashboard.menubar"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UID_NUM="$(id -u)"

# Ignore failure if the agent was not loaded.
launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null || true

# Belt and braces: Quit the app if it is somehow still running
# (bootout kills the `open -W` job; the app should go with it).
pkill -x UsageMenuBar 2>/dev/null || true

rm -f "$PLIST"
echo "uninstalled $LABEL (removed $PLIST)"
