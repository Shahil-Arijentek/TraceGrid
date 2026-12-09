# Running the dashboard automatically at login (macOS LaunchAgent)

The dashboard is registered as a per-user LaunchAgent so it starts at login,
restarts on crash, and never needs a manual `npm run dev`.

- Plist: `~/Library/LaunchAgents/com.shahil.usage-dashboard.plist`
- Label: `com.shahil.usage-dashboard`
- Command: `/usr/local/bin/npm run dev` (cwd = this repo) → `http://127.0.0.1:8787/`
- Logs: `~/Library/Logs/Usage/dashboard.log` and `dashboard.err.log`
- `RunAtLoad` + `KeepAlive` (min 10 s between restarts)

launchd does not inherit your shell PATH, so the plist hard-codes
`PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin`. If you move Node (e.g. to a
version manager), update that line or the agent will fail to start.

## Commands

```bash
LABEL=com.shahil.usage-dashboard
PLIST=~/Library/LaunchAgents/$LABEL.plist

# start now (also what happens at login)
launchctl bootstrap gui/$(id -u) "$PLIST"

# restart
launchctl kickstart -k gui/$(id -u)/$LABEL

# stop and unload (survives nothing; it will NOT come back at login until re-bootstrapped)
launchctl bootout gui/$(id -u)/$LABEL

# status (state / pid / run count)
launchctl print gui/$(id -u)/$LABEL | grep -E 'state =|pid =|runs ='

# tail logs
tail -f ~/Library/Logs/Usage/dashboard.log
```

## Gotchas

- Only **one** `next dev` per project directory. If you run `npm run dev` by hand
  while the agent is running, Next.js refuses ("Another next dev server is
  already running"). Stop the agent first (`bootout`) or just use the one the
  agent runs — it hot-reloads on file changes exactly like a manual run.
- After editing `package.json` scripts or installing dependencies, restart with
  `launchctl kickstart -k` so the agent picks them up.
- Port change: edit the `dev` script in `package.json` and the port in this doc.
- To disable autostart without deleting anything: `launchctl bootout` then move
  the plist out of `~/Library/LaunchAgents/`.
