# UsageDesktopWidget — native macOS desktop widget

A borderless, frosted-glass macOS desktop widget (`LSUIElement`, no Dock icon) that sits on your desktop (above the wallpaper, below app windows) and shows live dashboard usage:

- **Live / Idle status** + active agent count + last updated time + `↗` button to open `http://127.0.0.1:8787/`.
- **Tokens today** (with active & total session counts) and **Cache hit %**.
- **14-day usage** bar sparkline (today highlighted).
- **Top 3 models** by token volume with share bars.
- **Live fleet** tree when an orchestration run or subagents are active.
- **Draggable** anywhere on the desktop (position saved in `UserDefaults`). Right-click for **Refresh Now**, **Open Dashboard**, **Reset Position**, or **Quit**.

Polls `http://127.0.0.1:8787/api/stats` and `/api/orchestration` every 5 seconds, sharing `menubar/src/Models.swift` and `menubar/src/Store.swift` with the menu bar app.

## Build & Install

```bash
./desktop-widget/install.sh    # build + write LaunchAgent + start now
```

To uninstall:

```bash
./desktop-widget/uninstall.sh  # bootout LaunchAgent + remove plist
```

Logs: `~/Library/Logs/Usage/desktop-widget.log`
