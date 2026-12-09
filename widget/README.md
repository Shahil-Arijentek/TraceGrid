# Fleet widget

A self-contained HTML widget (`fleet-widget.html`) that shows the live state of
your Hermes agent fleet. Meant for the **Hermes desktop preview pane** (it
inherits the app theme via the frame's CSS vars) but works in any browser.

## Show it

- Hermes preview pane: open `widget/fleet-widget.html` as a file tab
  (`desktop_preview(action="open", url="file:///…/widget/fleet-widget.html")`).
- Inline in a chat reply: put `::preview{file="/Users/shahil/Desktop/Usage/widget/fleet-widget.html"}`
  on its own line.
- Plain browser: open the file directly (`file://…`), or serve the folder.

## What it shows

| Card | Data |
|---|---|
| Live orchestration | `GET /api/orchestration` — live/idle badge, root + subagent tree (model + tokens), dispatch chips |
| Tokens today / cache hit | `GET /api/stats` — today's tokens from `trend`, running sessions, cache-read ratio |
| 14-day token usage | `trend` aggregated per day (SVG bars, CSS-stretched to any width) |
| Models by tokens | `models` top 5 with share bars |
| Orphan alert | sessions with `end_reason` `*_orphan_reap` → tokens lost |

Polls every 5 s. Refreshes automatically; no build step, no dependencies.

## Requirements

- The dashboard dev server must be running on `http://127.0.0.1:8787` (it
  autostarts via the LaunchAgent — see `docs/autostart.md`).
- `/api/*` allows cross-origin reads from **local origins only** (`file://`,
  `null`, `127.0.0.1`, `localhost`, desktop-shell schemes). That is enforced in
  `proxy.ts` (`LOCAL_ORIGIN_RE`); foreign websites are refused.

## Implementation notes (pitfalls learned)

- **Do not gate the first paint on `requestAnimationFrame`.** rAF never fires in
  a hidden/background tab — which the preview pane often is — so the widget
  would render blank. Paint synchronously; let CSS handle layout.
- **Never measure pixel widths in JS for SVGs.** A fixed `viewBox` with
  `preserveAspectRatio="none"` + `width:100%` scales to any frame width and
  sidesteps the measure-then-render feedback loop.
- The grid is an explicit 2-column layout; `auto-fit` would shrink the tree and
  sparkline cards into narrow columns.
