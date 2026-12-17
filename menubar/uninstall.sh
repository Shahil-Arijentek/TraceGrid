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

# Sanity check: if bootout failed for a reason other than "not loaded",
# the agent is still registered and will relaunch the app every ~10 s.
launchctl print "gui/$UID_NUM/$LABEL" >/dev/null 2>&1 \
  && echo "warning: agent still loaded after bootout" >&2 || true

# Belt and braces: quit the app if it is somehow still running
# (bootout doesn't reach the app — it is reparented to pid 1).
pkill -x UsageMenuBar 2>/dev/null || true

rm -f "$PLIST"
echo "uninstalled $LABEL (removed $PLIST)"
