# Usage Widget — Shortcuts desktop widget (click-to-open launcher)

> [!NOTE]
> **macOS limitation:** Shortcuts desktop widgets on macOS only display the
> shortcut's icon and name—they **cannot** render shell script output as a live
> widget body. For a real live desktop widget on this Mac, use
> [`desktop-widget/`](../desktop-widget/README.md) (`./desktop-widget/install.sh`),
> or [`menubar/`](../menubar/README.md) for the menu bar app.

Why manual: importing a `.shortcut` file silently fails on this Mac. Shortcuts
logs `Extracting an old shortcut format file` and strips every action, so the
import lands as an **empty** shortcut (`"Usage Widget" contains no actions`).
Tried: plain XML plist, binary plist, ad-hoc signed, `open`, `shortcuts://`
— all the same. Building it in the app is 3 actions and can't silently fail.

## What you'll get

A desktop tile showing `● LIVE · 0 — 13.7M today`, refreshed by Shortcuts
(~every 15 min). Clicking it opens the dashboard.

## Steps

1. Open **Shortcuts**. If the empty **Usage Widget** is still there,
   right-click it → **Delete** first (it's a broken import).
2. Click **+** (top-left) to create a new shortcut.
3. Right panel: search **Run Shell Script** → double-click it.
   Set **Shell** to **zsh**. Paste the script below (also saved at
   `menubar/widget-snippet.sh`).
4. Search **URL** → double-click **URL** → paste `http://127.0.0.1:8787/`.
   Search **Open URLs** → double-click it.
   *(This makes the widget open the dashboard when clicked.)*
5. Click the name at the top → rename to **Usage Widget**. Close the editor.
6. Double-click **Usage Widget** in All Shortcuts → **Allow** the
   "run shell script" prompt. It should print `● LIVE · 0 — 13.7M today`.
7. **Right-click desktop → Edit Widgets → Shortcuts** → pick
   **Usage Widget** → **small** size → drag it onto the desktop.

## The script (tested; also at `menubar/widget-snippet.sh`)

```zsh
TOK=$(curl -s --max-time 8 http://127.0.0.1:8787/api/stats | python3 -c 'import json,sys
d=json.load(sys.stdin); t=d.get("summary",{}).get("total_tokens") or 0
print(f"{t/1e6:.1f}M" if t>=1e6 else f"{t/1e3:.1f}K")' 2>/dev/null)
AG=$(curl -s --max-time 5 http://127.0.0.1:8787/api/orchestration | python3 -c 'import json,sys
d=json.load(sys.stdin); n=len(d.get("children",[]))
print(("LIVE" if d.get("live") else "idle") + " · " + str(n))' 2>/dev/null)
[ -z "$TOK" ] && { echo "⚠︎ offline"; exit 0; }
echo "● ${AG:-?} — ${TOK} today"
```

## Verify

- Running the shortcut prints `● LIVE · 0 — 13.7M today` (number moves with
  your usage; the `0` is active subagents right now).
- Clicking the widget opens `http://127.0.0.1:8787/` in your browser.

## Notes

- Refresh cadence is Apple's budget (~15 min), not 5 s. The menu bar app
  (`● 3 · 1.2M`, 5 s, survives reboots) remains the live view.
- Shortcuts widgets show the shortcut **name** as the tile title and the
  script output as the body.
- The widget gallery can take ~30 s to notice a new shortcut. If it's not
  listed, close and reopen Edit Widgets.
