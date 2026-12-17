#!/usr/bin/env bash
set -euo pipefail

# Install the UsageMenuBar LaunchAgent:
#   1. build the app (./menubar/build.sh)
#   2. write ~/Library/LaunchAgents/com.shahil.usage-dashboard.menubar.plist
#   3. bootout any previously loaded copy, then bootstrap the new one
#
# ProgramArguments use `/usr/bin/open -W <abs app path>`: `-W` makes `open`
# wait for the app to exit, so the launchd job stays alive while the app runs
# and KeepAlive does not thrash-loop. `/usr/bin/open` is absolute, so no PATH
# env is needed (launchd does not inherit the shell PATH).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
APP="$ROOT/build/UsageMenuBar.app"
LABEL="com.shahil.usage-dashboard.menubar"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG_DIR="$HOME/Library/Logs/Usage"
UID_NUM="$(id -u)"

# 1. Build the app.
"$SCRIPT_DIR/build.sh"

# 2. Write the plist with the absolute app path.
mkdir -p "$(dirname "$PLIST")" "$LOG_DIR"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>

    <!-- "open -W" waits for the app to exit so KeepAlive sees a live job. -->
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/open</string>
        <string>-W</string>
        <string>$APP</string>
    </array>

    <!-- Start at login (and right now via launchctl bootstrap). -->
    <key>RunAtLoad</key>
    <true/>

    <!-- Restart if the process exits, but not faster than every 10s. -->
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>10</integer>

    <key>StandardOutPath</key>
    <string>$LOG_DIR/menubar.log</string>
    <key>StandardErrorPath</key>
    <string>$LOG_DIR/menubar.log</string>

    <key>ProcessType</key>
    <!-- Interactive is deliberate: foreground-style scheduling for a GUI launcher. -->
    <string>Interactive</string>
</dict>
</plist>
EOF

# 3. (Re)load the agent.
# bootout SIGTERMs the `open -W` job, but the app itself is reparented to
# pid 1 in its own process group — it SURVIVES bootout. Without killing it,
# the next `open -W` would attach to the already-running OLD instance
# (open only exits when that one exits), so the rebuilt binary never loads.
launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null || true
pkill -x UsageMenuBar 2>/dev/null || true     # bootout doesn't reach the reparented app
sleep 1                                        # let the old instance exit before open -W
launchctl bootstrap "gui/$UID_NUM" "$PLIST"

# 4. Report state (sleep so `open` has spawned the app; otherwise we may
#    transiently print `state = xpcproxy` while the job is still spawning).
sleep 2
launchctl print "gui/$UID_NUM/$LABEL" | grep -E 'state =|pid =' || true
echo "installed $LABEL (plist: $PLIST)"
