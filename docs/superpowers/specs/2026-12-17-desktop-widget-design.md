# Desktop widget (WidgetKit) — design

Status: **approved** — option A picked by Shahil on 2026-12-17 after the menu bar
app shipped. Supersedes the "parked" verdict in `docs/native-widget-recon.md`.

## Intent

A real macOS home-screen / Notification Center widget: a small tile on the
desktop showing `● 3 · 1.2M` (live agents · tokens today) with a 14-day
sparkline, tappable to open the dashboard. Same data, same formatting as the
menu bar app — the two share one Swift codebase.

## Why the earlier "parked" verdict, and what changed

Recon on 2026-12-09 and a live probe on 2026-12-17 both confirmed:

- WidgetKit **compiles** with Command Line Tools alone (verified: a full
  `WidgetBundle` → exit 0). Not the blocker.
- A bare `.appex` is **rejected by PlugInKit** (`pkd` → `-10814 "Unable to find
  this application extension record"`). A widget extension must be embedded in
  a host `.app` under `Contents/PlugIns/` by Xcode's build system.
- Extensions **cannot be ad-hoc signed** — `0 valid identities` on this machine.
  A free Apple ID "Personal Team" is enough; no paid developer account needed.
- Therefore: requires **Xcode** (App Store, ~10 GB + components). Shahil
  approved installing it.

## Goals

- `systemSmall` widget: LIVE/IDLE dot + agent count, tokens today (big), 14-day
  sparkline, "updated Xm ago". Tap → open dashboard.
- `systemMedium` adds: top-3 models with share bars + dispatch chips (≤4).
- Refresh: `TimelineProvider` with `.after(now + 5 min)` policy — WidgetKit
  will not honour 5 s; the widget is a glanceable snapshot, not live telemetry.
  The menu bar app remains the live view.
- Shares `Models.swift` + `Store.swift`-style decoding with the menu bar app
  via a **target membership** split — one source file, two targets.
- Sandbox-aware: the extension fetches `http://127.0.0.1:8787` over loopback
  (allowed for widgets with the outgoing-network entitlement); it does NOT
  read `state.db`.
- Host app is minimal: a window that says "widget installed — add it from the
  widget gallery", plus a "Open dashboard" button. Double-clicking the app is
  how you (re)install after a rebuild.

## Non-goals

- Live (5 s) refresh in the widget — WidgetKit budgets don't allow it.
- Editing anything from the widget.
- iOS / iPadOS targets.
- App Store distribution — local install only.

## Anti-goals (a failure even if it technically works)

- A widget that renders `⚠︎ offline` because the sandbox blocked loopback —
  the network entitlement must be present and verified in the built product.
- A widget whose "tokens today" disagrees with the menu bar title — both must
  use the same `todayKey`/`tokensToday`/`fmtK` from `Models.swift`.
- A host app that shows a Dock icon for no reason — it's `LSUIElement` too.
- Two copies of the formatting logic that drift.

## Design

### Xcode project layout

```
menubar-widget/
  UsageWidgets.xcodeproj           (generated; committed so the build is reproducible)
  Host/
    UsageWidgetsHost.app target    — LSUIElement, minimal window
    HostApp.swift
  Extension/
    UsageWidgets.appex target      — WidgetKit extension, sandboxed
    UsageWidgetBundle.swift        — @main WidgetBundle
    UsageWidget.swift              — small + medium StaticConfiguration
    WidgetViews.swift              — SwiftUI views for the tile(s)
    Timeline.swift                 — provider; fetch + decode + entry
  Shared/                          — target membership: BOTH targets
    (symlink or Xcode file reference to) ../../menubar/src/Models.swift
  Info.plist (host), Extension/Info.plist (appex)
  UsageWidgets.entitlements        — app sandbox + outgoing network (client)
```

`Store.swift` is NOT shared: it's `@MainActor` + `Combine` + `Timer`-driven —
wrong shape for a widget. The widget gets a tiny `WidgetStore` (fetch → decode
→ `Entry`) in `Timeline.swift`, reusing `Models.swift` types and formatters.

### Build & install

- `xcodebuild -project menubar-widget/UsageWidgets.xcodeproj -scheme UsageWidgetsHost -configuration Debug -derivedDataPath build/widget`
- Signing: `CODE_SIGN_STYLE=Automatic`, `DEVELOPMENT_TEAM=<Personal Team ID>`
  (read from Xcode once Shahil signs in; stored in `menubar-widget/team.local`
  which is gitignored, injected via `xcodebuild` arg).
- Install: copy `UsageWidgetsHost.app` to `~/Applications/`, `open` it once so
  LaunchServices registers the embedded extension; then the widget appears in
  the gallery (right-click desktop → Edit Widgets → search "Usage").
- Script `menubar-widget/build.sh` wraps the above; `install.sh` copies + opens.
- Verify: `pluginkit -m -v -i com.shahil.usage-dashboard.widgets` lists the
  appex (that's the check that failed for the bare appex — now must pass).

### Widget content

**Small (≈155×155):**
```
 ● LIVE · 3            ← dot + agent count
 1.2M                  ← tokens today (big, tabular)
 ▁▂▃▅▂▇▃▁▂▄▆▂▃▁        ← 14-day sparkline (Path, last bar highlighted)
 updated 2m ago        ← relTime
```
Offline: `⚠︎ offline` + "dashboard not reachable". Tapping any part opens
`http://127.0.0.1:8787/` via `widgetURL(URL)`.

**Medium (≈330×155):** left = the small tile; right = top-3 models with share
bars + up to 4 dispatch chips (colour by `chipState`).

### Data flow

- `TimelineProvider.getTimeline` → `URLSession` GET `/api/stats` +
  `/api/orchestration` concurrently (6 s timeout) → decode with the same
  `Codable` structs → `Entry(stats:orch:fetchedAt:)` → render.
- Failure with no prior entry → offline entry. WidgetKit keeps the last
  timeline, so a transient failure doesn't blank the widget.
- Policy `.after(Date + 300 s)`; also `.refresh` on dashboard-open via the host
  app calling `WidgetCenter.shared.reloadAllTimelines()` (nice-to-have).

### Files

- `menubar-widget/` — new directory, everything above.
- `docs/native-widget-recon.md` — status → built (Option C done via Xcode).
- `.gitignore` — `menubar-widget/team.local`, `build/widget/`.
- `menubar/src/Models.swift` — **no change**; it's referenced, not copied.

### Edge cases

- Dashboard down at refresh time → offline tile, never a stale number as fresh.
- `root == nil` with children → children only.
- Model names long → `lineLimit(1)` + tail truncation.
- Trend missing days → zero-filled via `trendSeries` (already tested).
- Widget added before host app ever opened → "waiting for data" placeholder
  until the first timeline lands.

### What's left to the builder

- Exact SwiftUI layout inside the tiles.
- Whether to add `systemLarge` (skip in v1).
- Host-app window copy.

### Prerequisite (user action, not the builder's)

Xcode installed from the App Store, opened once (components installed), Apple
ID signed in under Settings → Accounts so a Personal Team exists. Build script
reads the team ID from `menubar-widget/team.local`.
