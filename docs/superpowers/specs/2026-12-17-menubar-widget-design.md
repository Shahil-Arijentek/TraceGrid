# Menu bar widget — design

Status: **approved** — approach A (native menu bar app) picked by Shahil on
2026-12-17.

## Intent

A real macOS menu bar app that shows the Hermes agent fleet's live state at a
glance — without opening the dashboard. The menu bar shows
`● <live agents> · <tokens today>`; clicking opens a popover with the same
information the HTML widget (`widget/fleet-widget.html`) shows, just in the
menu bar instead of a browser tab. Clicking a session row opens that session in
the dashboard.

## Why now

The recon doc (`docs/native-widget-recon.md`) parked this on 2026-12-09 because
full Xcode and signing identities were unavailable. Re-checked on 2026-12-17:

- `swiftc` 6.4.2 via Command Line Tools is enough for a standalone menu bar
  app (no Xcode / WidgetKit needed).
- 0 signing identities, so the app is ad-hoc signed (`codesign --force --sign -`).
  No Gatekeeper prompt is expected: the app is built locally and never gets the
  `com.apple.quarantine` attribute (that only applies to downloaded apps).

## Goals

- Live badge + tokens-today in the menu bar, refreshed every 5 s.
- Popover with fleet tree (root + subagents with model + tokens), 14-day
  sparkline, dispatch chips, models-by-tokens (top 5), tokens today / cache
  hit, and the orphan alert.
- "Open dashboard" and "Quit" in the popover footer. "Quit" must actually
  quit: it runs `launchctl bootout gui/<uid>/com.shahil.usage-dashboard.menubar`
  and then exits, otherwise `KeepAlive` brings it back ~10 s later and the
  button is a lie.
- Compiles with `swiftc` only (no Xcode project), ad-hoc signed, autostarted by
  a LaunchAgent that mirrors `docs/autostart.md`.
- Reuses the dashboard's existing `GET /api/stats` + `GET /api/orchestration`
  (read-only, loopback only).

## Non-goals

- Notification Center / WidgetKit widgets (needs full Xcode).
- Reading `state.db` directly — the dashboard owns that; the widget only talks
  to the loopback HTTP API.
- Config UI, cost editing, or session drill-down beyond "open in dashboard".
- Multi-instance support or a settings window.

## Anti-goals (a failure even if it technically works)

- A menu bar title that shows zeros or stale numbers while the dashboard is
  down. The offline state must be explicit: `⚠︎ offline`.
- Any write to `state.db` or to the dashboard server.
- Non-loopback network exposure — the widget only ever talks to `127.0.0.1`.
- A session row that does nothing, or opens the wrong session, when clicked.

## Approaches considered

| Option | What it is | Trade-off | Verdict |
|---|---|---|---|
| **A. Native menu bar app (Swift, MenuBarExtra)** | `swiftc`-built `.app` bundle; status item + popover | No Xcode previews or Instruments; `open -W` needed for launchd | **Picked** |
| B. Desktop always-on-top window (Chrome `--app`) | Borderless Chrome window pinned by a LaunchAgent | A browser window on the desktop; overlaps work; no menu bar presence | Rejected |
| C. Install Xcode, build a Notification Center widget | WidgetKit extension | ~10 GB download, signing setup, sandbox forbids reading `state.db` | Rejected |

## Design

### Build and bundle

- Source lives in `menubar/` in this repo: Swift sources plus a build script.
- Build command:
  `swiftc -O -parse-as-library menubar/src/*.swift -o <app>/Contents/MacOS/UsageMenuBar`
  with `-target arm64-apple-macos13` (MenuBarExtra needs macOS 13; this machine
  runs macOS 27.2.1).
- `.app` bundle layout:
  - `Contents/MacOS/UsageMenuBar` — binary
  - `Contents/Info.plist` — `CFBundleIdentifier`
    `com.shahil.usage-dashboard.menubar`, `CFBundleExecutable` `UsageMenuBar`,
    `CFBundleName` `UsageMenuBar`, `CFBundlePackageType` `APPL`,
    `CFBundleVersion`/`CFBundleShortVersionString` `1.0`,
    `LSMinimumSystemVersion` `13.0`, `LSUIElement = true` (no Dock icon)
  - `Contents/Resources/AppIcon.icns` — optional; skip in v1
- Ad-hoc sign: `codesign --force --sign - build/UsageMenuBar.app`
- Output: `build/UsageMenuBar.app` (gitignored).

### Menu bar title

- Live agent count = `orchestration.children.count` (mirrors the HTML widget's
  tree card, which shows `kids.length`). `live` = `orchestration.live &&
  root?.active`, same as the HTML widget. `live_root_count` and
  `summary.active_sessions` are NOT used for the title.
- Live: `● 3 · 1.2M` — live agent count, then tokens today.
- Idle: `○ 0 · 1.2M` — no live agents, but data is flowing.
- Offline (fetch failed, or no payload ever succeeded): `⚠︎ offline` — explicit,
  never a stale number presented as current.
- Updates only on each 5 s poll; never faster than the data.

### Popover window

- `MenuBarExtra` with `.menuBarExtraStyle(.window)` — the default `.menu` style
  cannot host rich SwiftUI content. Explicit frame ~`360 × 520`, with the fleet
  tree in a `ScrollView` so a long tree never clips.
- Deliberate divergence from the HTML widget: the orphan alert is **hidden when
  zero** (the HTML widget always renders that card). Anyone diffing the two
  will see this; it is intentional.

### Popover content (top to bottom)

1. **Header** — LIVE/IDLE badge, agent count, relative time of last update.
2. **Fleet tree** — root row (dot, label, model, tokens), then child rows
   indented (max 6 shown, then `+N more`). Clicking a row opens that session
   in the dashboard.
3. **Dispatch chips** — up to 8; colour by state (running / done / failed).
4. **Tokens today** — big number, `N running · M sessions`, cache hit %.
5. **14-day sparkline** — bars, last bar highlighted, date labels at both ends.
6. **Models by tokens** — top 5 with share bars.
7. **Orphan alert** — `⚠ N tokens lost (K reaped)`, hidden when zero.
8. **Footer** — `updated HH:MM:SS`, "Open dashboard", "Quit".

### Data flow

- Poll `GET http://127.0.0.1:8787/api/stats` and `GET .../api/orchestration`
  concurrently every 5 s; 6 s per-request timeout; an `inflight` guard skips a
  tick while the previous one is still running (the HTML widget does the same),
  so polls never queue up or interleave.
- Decode with `Codable` structs mirroring `lib/types.ts` (`StatsPayload`,
  `OrchestrationPayload`, `SessionRow`, `OrchestrationDispatch`). Only the
  fields actually rendered are declared; unknown fields are ignored.
- **Every declared field is `Optional`** (or has a default via a custom
  `init(from:)`), even where the TS types say non-null. Swift's synthesized
  `Decodable` throws on a missing key for a non-optional property, which would
  fail the whole `/api/stats` decode and flip the title to `⚠︎ offline`
  because of one field. Never let one bad field take the whole payload down.
- Before writing `Models.swift`, run `curl -s http://127.0.0.1:8787/api/stats |
  jq 'keys, .summary, .sessions[0]'` (and the same for `/api/orchestration`) to
  confirm the live wire shape matches `lib/types.ts`.
- Keep the last good payload. If a poll fails but a previous payload exists,
  keep showing it with a "stale" marker in the footer. If no payload has ever
  succeeded, show the offline state.
- `/api/orchestration` failing alone degrades gracefully: tree shows
  "orchestration unavailable" but stats cards stay live (same as the HTML widget).
- Formatting helpers ported from the HTML widget: `fmtK` (K/M/B), relative
  time, label fallback chain (title, then display_name, then source + id),
  state-to-chip-class regex.

### Session row → dashboard link

- The dashboard has **no session deep link today**: `inspectorId` in
  `components/Dashboard.tsx` is plain React state, never read from the URL
  (verified 2026-12-17).
- Add minimal deep-link support in `Dashboard.tsx`: `stats` is null until the
  first poll lands, so the URL must be read in a `useEffect` keyed on
  `stats?.sessions`, not at mount. Once `stats` has loaded, if
  `?session=<id>` is present in `window.location.search`, set `inspectorId` to
  it (no membership check: `SessionDrawer` fetches by id, so any id renders)
  and switch `activeNav` to `overview` so the drawer is visible. Run once:
  strip the param from the URL via `history.replaceState` after consuming it,
  so a later re-render or a manual drawer close does not re-open it. Do not
  push URL state on every selection; the query param is an entry point only.
- Widget side: build the URL with `URLComponents` (query item
  `session=<id>`, percent-encoded by `URLQueryItem`) — never string-concatenate
  the id — then `NSWorkspace.shared.open(url)`.
- Verification: `npm run build` still passes; a manual check that
  `http://127.0.0.1:8787/?session=<existing id>` opens the drawer on load.

### LaunchAgent

- Plist: `~/Library/LaunchAgents/com.shahil.usage-dashboard.menubar.plist`
- Label: `com.shahil.usage-dashboard.menubar`
- Program: `/usr/bin/open -W <absolute path to build/UsageMenuBar.app>` — NOT
  the raw binary. `-W` makes `open` wait for the app to exit, so the launchd
  job stays alive for as long as the app runs and `KeepAlive` relaunches it on
  crash instead of thrash-looping on an instantly-exiting `open`. Launching the
  bare binary under launchd can fail to give an LSUIElement app proper
  GUI/menu-bar presence.
- `RunAtLoad = true`, `KeepAlive = true`, `ThrottleInterval = 10`.
- Script `menubar/install.sh` builds, signs, re-bootstraps the agent
  (`bootout` if loaded, then `bootstrap`) so a rebuild actually replaces the
  running binary, and prints status. `menubar/uninstall.sh` bootouts and
  removes the plist.

### Files

- `menubar/src/main.swift` — app entry, `MenuBarExtra` scene, poll loop.
- `menubar/src/Models.swift` — Codable payloads + formatting helpers.
- `menubar/src/PopoverView.swift` — the SwiftUI popover content.
- `menubar/Info.plist` — bundle template.
- `menubar/build.sh` — compile, bundle, sign.
- `menubar/install.sh` / `menubar/uninstall.sh` — LaunchAgent management.
- `menubar/README.md` — build/install/uninstall, troubleshooting.
- `docs/native-widget-recon.md` — update status: Option A built.
- `.gitignore` — add `build/`.

### Edge cases

- Dashboard not running at login yet: offline title; first successful poll
  flips to live.
- `models` empty: "No model usage yet" instead of an empty block.
- `root` null with children present: show children only.
- Very long labels/models: truncate with ellipsis (SwiftUI `lineLimit(1)`).
- Trend missing days: zero-fill the last 14 calendar days, as the HTML widget
  does.
- Orphan alert hidden when zero.
- Popover closed: keep polling (cheap; keeps the title fresh).

### What is left to the builder

- Exact SwiftUI layout and styling within the content list above.
- Sparkline drawing approach (SwiftUI `Chart` vs. hand-drawn `Path`); match the
  HTML widget's look (bars, highlighted today, area fill optional).

### Files touched in the dashboard proper

- `components/Dashboard.tsx` — read `?session=<id>` on mount (only change to
  dashboard code; everything else lives under `menubar/`).
