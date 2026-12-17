# UsageMenuBar — native macOS menu bar app

A small Swift menu bar app (`LSUIElement`, no Dock icon) that shows dashboard
health at a glance:

- The menu bar title shows a live/idle marker and today's dashboard
  tokens: a filled circle with the live children count and tokens-today
  (e.g. `● 3 · 1.2M`) while orchestration is live, a hollow circle when idle
  (e.g. `○ 0 · 1.2M`), or `⚠︎ offline` when the dashboard cannot be reached.
- Clicking the title opens the popover: the fleet tree, dispatch chips,
  tokens today, a 14-day sparkline, top models, the orphan alert, and a
  **Quit** button.
- It polls `http://127.0.0.1:8787/` every 5 seconds.

Runs as a per-user **LaunchAgent** (`com.shahil.usage-dashboard.menubar`), so
it starts at login and restarts on crash — a sibling of the dashboard's own
agent documented in [`docs/autostart.md`](../docs/autostart.md).

## Build

```bash
./menubar/build.sh
```

Compiles `menubar/src/*.swift` into `build/UsageMenuBar.app` (arm64,
ad-hoc signed).

## Install / uninstall

```bash
./menubar/install.sh      # build + write plist + load the LaunchAgent
./menubar/uninstall.sh    # bootout the agent + delete the plist
```

`install.sh` writes `~/Library/LaunchAgents/com.shahil.usage-dashboard.menubar.plist`
with:

- `ProgramArguments` = `/usr/bin/open -W <abs path>/build/UsageMenuBar.app`
  (`-W` keeps the launchd job alive while the app runs, so `KeepAlive` works
  without thrash-looping)
- `RunAtLoad` + `KeepAlive` true, `ThrottleInterval` 10
- Logs via `StandardOutPath`/`StandardErrorPath`

Check status:

```bash
launchctl print gui/$(id -u)/com.shahil.usage-dashboard.menubar | grep -E 'state =|pid ='
```

## How to quit

Click the menu bar icon → **Quit** in the popover. Quit first boots out the
LaunchAgent (`launchctl bootout gui/<uid>/com.shahil.usage-dashboard.menubar`)
so `KeepAlive` will **not** relaunch it during this login session, and then
exits. Note: Quit does **not** delete the plist — it is still in
`~/Library/LaunchAgents/`, so the app **will come back at your next login**.
To stop that permanently, run `./menubar/uninstall.sh` (or
`./menubar/install.sh` to reinstall/rebuild right away).

## Troubleshooting

- **Title shows "offline"** → the dashboard dev server is not running. Check
  the dashboard agent (`docs/autostart.md`) or start `npm run dev` yourself.
- **Menu bar item missing after a rebuild** → the running app is the old
  binary. Re-run `./menubar/install.sh` (it rebuilds, reloads the agent).
- **Agent broken after `git clean -fdx` or moving the repo** → `build/` is
  gitignored and the plist points into it, so a clean or move deletes the app
  the agent launches. Re-run `./menubar/install.sh` to rebuild and re-point.
- **Agent status/logs**:

  ```bash
  launchctl print gui/$(id -u)/com.shahil.usage-dashboard.menubar | grep -E 'state =|pid ='
  tail -f ~/Library/Logs/Usage/menubar.log
  ```

## Logs

`~/Library/Logs/Usage/menubar.log` (both stdout and stderr; the directory is
shared with the dashboard agent's logs).
