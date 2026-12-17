# Menu bar widget — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A native macOS menu bar app (`build/UsageMenuBar.app`) that shows `● <live agents> · <tokens today>` in the menu bar and opens a popover with the fleet's live state, fed by the dashboard's loopback API and autostarted by a LaunchAgent.

**Architecture:** A single-process SwiftUI app compiled with `swiftc` (no Xcode project), targeting macOS 13. A poll loop fetches `/api/stats` and `/api/orchestration` every 5 s into an observable store; `MenuBarExtra` renders the title from the store and a `.window`-style popover with the detailed view. Pure logic (decoding, formatting, title derivation, trend bucketing) lives in one file with no SwiftUI dependency so it can be unit-tested with a plain `swiftc`-compiled test runner. The only dashboard change is a `?session=<id>` deep link in `Dashboard.tsx`.

**Tech Stack:** Swift 6.4 (toolchain via Command Line Tools), SwiftUI `MenuBarExtra`, `Codable`, `URLSession`; Next.js 16 / React 19 for the deep-link change; `node:test` for the TS side; `swiftc` + a tiny assertion harness for the Swift side.

**Spec:** `docs/superpowers/specs/2026-12-17-menubar-widget-design.md`

## Global Constraints

- Build with `swiftc -O -parse-as-library -target arm64-apple-macos13`; no Xcode project, no external Swift packages.
- The widget only ever talks to `http://127.0.0.1:8787`; it never reads `state.db` and never writes anything.
- Every decoded field is `Optional` so one missing key cannot fail the whole payload decode.
- Live agent count in the title = `orchestration.children.count`; `live` = `orchestration.live && root?.active == true`.
- Offline title is `⚠︎ offline`; a stale-but-once-good payload is shown with a stale marker, never as fresh.
- Orphan alert is hidden when zero tokens were lost.
- LaunchAgent program is `/usr/bin/open -W <app>` with `RunAtLoad`, `KeepAlive`, `ThrottleInterval = 10`; the popover's Quit button runs `launchctl bootout` before exiting.
- `build/` is gitignored; the bundle id is `com.shahil.usage-dashboard.menubar`; `LSUIElement = true`.
- Verify with `npm run test` and `npm run build` for the dashboard change; `menubar/test.sh` for Swift.

## Review Focus

1. **Dashboard not running at app launch** — title shows `⚠︎ offline` (not `● 0 · 0`), popover shows a "waiting for dashboard" state, and it flips to live on the first successful poll. Pinned in Task 2 (`titleText` offline) and Task 5 (`offline state renders`).
2. **A payload with one unexpected null or missing key** — the rest of the payload still decodes and renders. Pinned in Task 2 (`decodes when a non-optional-looking field is missing`).
3. **Midnight rollover / timezone** — "today" uses the local calendar day, and a trend row dated today in local time counts as today. Pinned in Task 3 (`tokensToday uses local date key`).
4. **A very long task label or model name** — truncates with an ellipsis, never breaks the layout. Pinned in Task 5 (`long labels truncate`).
5. **Quit while the LaunchAgent is loaded** — the app exits and does not come back until next login or `install.sh`. Pinned in Task 6 (manual verification, since it needs launchd).

---

### Task 1: Project scaffolding and build script

**Files:**
- Create: `menubar/Info.plist`
- Create: `menubar/build.sh`
- Modify: `.gitignore`

**Interfaces:**
- Produces: `build/UsageMenuBar.app` from `menubar/src/*.swift`; the script is the only build entry point (`./menubar/build.sh`), exit 0 on success.

- [ ] **Step 1: Add `build/` to `.gitignore`**

Append the line `build/` after `tsconfig.tsbuildinfo`.

- [ ] **Step 2: Write `menubar/Info.plist`**

XML plist with exactly these keys:

| Key | Value |
|---|---|
| `CFBundleIdentifier` | `com.shahil.usage-dashboard.menubar` |
| `CFBundleExecutable` | `UsageMenuBar` |
| `CFBundleName` | `UsageMenuBar` |
| `CFBundlePackageType` | `APPL` |
| `CFBundleShortVersionString` | `1.0` |
| `CFBundleVersion` | `1` |
| `LSMinimumSystemVersion` | `13.0` |
| `LSUIElement` | `<true/>` |

- [ ] **Step 3: Write `menubar/build.sh`**

Bash, `set -euo pipefail`. Resolve `ROOT` as the directory containing the script's parent (the repo root) and `APP="$ROOT/build/UsageMenuBar.app"`. Steps: `rm -rf "$APP"`; `mkdir -p "$APP/Contents/MacOS"`; `cp menubar/Info.plist "$APP/Contents/Info.plist"`; compile with
`swiftc -O -parse-as-library -target arm64-apple-macos13 menubar/src/*.swift -o "$APP/Contents/MacOS/UsageMenuBar"`;
then `codesign --force --sign - "$APP"`; then `echo "built $APP"`.

- [ ] **Step 4: Write a stub `menubar/src/main.swift` so the script can be proven**

Minimal `@main struct` with `MenuBarExtra("●", systemImage: "circle") { Text("stub") }` — it will be replaced in Task 5.

- [ ] **Step 5: Run the build and verify the bundle**

Run: `./menubar/build.sh && ls build/UsageMenuBar.app/Contents/MacOS && plutil -lint build/UsageMenuBar.app/Contents/Info.plist && codesign -dv build/UsageMenuBar.app 2>&1 | grep -E 'Identifier|Signature'`
Expected: exit 0; `UsageMenuBar` listed; `Info.plist: OK`; `Identifier=com.shahil.usage-dashboard.menubar` and `Signature=adhoc`.

- [ ] **Step 6: Commit**

```bash
git add .gitignore menubar/Info.plist menubar/build.sh menubar/src/main.swift
git commit -m "feat(menubar): scaffold app bundle and swiftc build script"
```

---

### Task 2: Codable models, decoding, formatting, and title derivation

**Files:**
- Create: `menubar/src/Models.swift`
- Create: `menubar/test/ModelsTest.swift`
- Create: `menubar/test.sh`

**Interfaces:**
- Produces (all `public`, no SwiftUI import):
  - `struct Summary: Decodable` with `let total_tokens, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, sessions, active_sessions: Double?`, `let estimated_cost_usd: Double?`
  - `struct ModelRow: Decodable` with `let model: String?`, `let total_tokens: Double?`
  - `struct TrendRow: Decodable` with `let date: String?`, `let model: String?`, `let total_tokens: Double?`
  - `struct SessionRow: Decodable` with `let id, source, model, display_name, title, end_reason: String?`, `let input_tokens, output_tokens, total_tokens: Double?`, `let active: Bool?`
  - `struct StatsPayload: Decodable` with `let summary: Summary?, models: [ModelRow]?, trend: [TrendRow]?, sessions: [SessionRow]?, generated_at: String?`, `let degraded: Bool?`
  - `struct OrchestrationDispatch: Decodable` with `let delegation_id, state, task_label, task_route: String?`
  - `struct OrchestrationPayload: Decodable` with `let root: SessionRow?, children: [SessionRow]?, live: Bool?, dispatches: [OrchestrationDispatch]?`, `let live_root_count: Int?`
  - `enum ChipState { case running, done, failed }`
  - `func chipState(_ raw: String?) -> ChipState` — lowercase contains `running|started|pending|queued` → `.running`; else `fail|error|cancel` → `.failed`; else `.done`
  - `func fmtK(_ n: Double) -> String` — `< 1000` → integer string; `< 1e6` → one decimal + `K`; `< 1e9` → one decimal + `M`; else two decimals + `B`. Trailing `.0` is dropped (`1200 → "1.2K"`, `1000000 → "1M"`).
  - `func relTime(_ iso: String?, now: Date = Date()) -> String` — parses the timestamp as local time, trying `yyyy-MM-dd HH:mm:ss` first and falling back to `yyyy-MM-dd HH:mm` (the live API's `nowStamp()` always emits seconds; `started_at_iso` does not — both shapes occur in production). `< 60s` → `Ns ago`; `< 1h` → `Nm ago`; `< 1d` → `Nh ago`; else `Nd ago`; empty string when nil or unparseable.
  - `func todayKey(now: Date = Date()) -> String` — local `yyyy-MM-dd`.
  - `func tokensToday(_ trend: [TrendRow], now: Date = Date()) -> Double` — sum of `total_tokens` for rows whose `date == todayKey(now)`.
  - `func isLive(_ orch: OrchestrationPayload?) -> Bool` — `orch?.live == true && orch?.root?.active == true`.
  - `func titleText(stats: StatsPayload?, orch: OrchestrationPayload?) -> String` — if `stats == nil` → `"⚠︎ offline"`; else `"\(isLive(orch) ? "●" : "○") \(orch?.children?.count ?? 0) · \(fmtK(tokensToday(stats!.trend ?? [])))"`.
  - `func sessionLabel(_ s: SessionRow) -> String` — trimmed `title`, else trimmed `display_name`, else `"\(source ?? "session") \(String(id.prefix(18)))"`; a title that is only punctuation/whitespace (1–3 chars matching `[\s.\-–—_~#*·•|/\\:,;!?]`) is treated as absent.
  - `func dispatchLabel(_ d: OrchestrationDispatch) -> String` — `task_label` trimmed, else `delegation_id.prefix(12)`.

- [ ] **Step 1: Write `menubar/test.sh`**

Bash, `set -euo pipefail`; compiles `menubar/src/Models.swift` together with `menubar/test/*.swift` into `$TMPDIR/usage-menubar-test` with `swiftc -target arm64-apple-macos13`, runs it, and removes the binary on exit via a trap. Exit code is the test binary's.

- [ ] **Step 2: Write the failing tests in `menubar/test/ModelsTest.swift`**

Use a tiny harness in the same file: `var failures = 0`, `func check(_ name: String, _ cond: Bool)` prints `ok`/`FAIL` and increments `failures`; `exit(failures == 0 ? 0 : 1)` at the end of the top-level code. Tests:

```swift
let json = """
{"summary":{"total_tokens":8883916,"input_tokens":7654336,"output_tokens":1229580,"cache_read_tokens":86575248,"cache_write_tokens":0,"sessions":107,"active_sessions":2,"estimated_cost_usd":0},
 "models":[{"model":"glm-5.4","total_tokens":5000000},{"model":"qwen4-35b-a3b","total_tokens":3883916}],
 "trend":[{"date":"2026-12-17","model":"qwen4-35b-a3b","total_tokens":384667},{"date":"2026-12-16","model":"glm-5.4","total_tokens":100}],
 "sessions":[{"id":"local-abc","source":"cron","model":"glm-5.4","display_name":null,"title":"glm-loop · Dec 17","input_tokens":23229,"output_tokens":2845,"total_tokens":26074,"active":false,"end_reason":"cron_complete"}],
 "generated_at":"2026-12-17 10:49","degraded":false}
"""
```

- `decodes a real-shaped stats payload` — `JSONDecoder().decode(StatsPayload.self, from: json)` succeeds; `summary?.cache_read_tokens == 86575248`; `sessions?.count == 1`.
- `decodes when a non-optional-looking field is missing` — decoding `{"summary":{"total_tokens":1},"sessions":[{"id":"x"}]}` succeeds; `models == nil`; `sessions?[0].title == nil`.
- `fmtK` — `0→"0"`, `999→"999"`, `1200→"1.2K"`, `1000000→"1M"`, `1_250_000→"1.2M"` (C `printf` rounds half-to-even, so 1.25 → `1.2`; the HTML widget's JS `toFixed(1)` would give `1.3` — the Swift side follows `printf` and the test pins the Swift behaviour), `2_500_000_000→"2.50B"`.
- `chipState` — `"completed"→.done`, `"running"→.running`, `"failed"→.failed`, `nil→.done`, `"QUEUED"→.running`.
- `relTime parses space-separated timestamps` — `now` fixed at `2026-12-17 12:00:00` local built from `DateComponents`; `"2026-12-17 11:58"→"2m ago"`; `"2026-12-17 11:59:40"→"20s ago"`; `nil→""`; `"garbage"→""`.
- `tokensToday uses local date key` — with `now` = `2026-12-17 15:00` local, result is `384667`; with `now` = `2026-12-18 00:01` local, result is `0`.
- `titleText` — `(nil, nil)→"⚠︎ offline"`; live orch with 1 child and the trend above → `"● 1 · 384.7K"`; same orch but `live: false` → `"○ 1 · 384.7K"`.
- `isLive requires live and active root` — `live: true, root.active: false → false`; `live: true, root.active: true → true`; `nil → false`.
- `sessionLabel` — title wins over display_name; `"..."` title falls through to display_name; both nil → `"cron local-abc4dd55d825"` for id `local-abc4dd55d8256457fa9dd` and source `cron` (18-char prefix, matching `lib/session-label.ts:19`).
- `dispatchLabel` — `task_label` trimmed of surrounding whitespace; nil label → first 12 chars of `delegation_id`.

- [ ] **Step 3: Run the tests and verify they fail**

Run: `./menubar/test.sh`
Expected: compile error — `cannot find 'StatsPayload' in scope` (or similar), non-zero exit.

- [ ] **Step 4: Implement `menubar/src/Models.swift`**

`import Foundation` only. All structs use synthesized `Decodable`; no custom initializers are needed because every stored property is Optional. `titleText` and `tokensToday` take default `now: Date = Date()` where listed. `relTime` uses two `DateFormatter`s with `locale = Locale(identifier: "en_US_POSIX")`, `timeZone = .current`, dateFormats `yyyy-MM-dd HH:mm:ss` then `yyyy-MM-dd HH:mm` — try the first, fall back to the second. `fmtK` formats with `String(format: "%.1f", value)` and strips a trailing `.0`.

- [ ] **Step 5: Run the tests and verify they pass**

Run: `./menubar/test.sh`
Expected: every line `ok`, exit 0.

- [ ] **Step 6: Commit**

```bash
git add menubar/src/Models.swift menubar/test/ModelsTest.swift menubar/test.sh
git commit -m "feat(menubar): add Codable models, formatters, and title derivation with tests"
```

---

### Task 3: Trend bucketing (14-day series)

**Files:**
- Modify: `menubar/src/Models.swift`
- Modify: `menubar/test/ModelsTest.swift`

**Interfaces:**
- Produces: `struct TrendPoint { let key: String; let value: Double }` and `func trendSeries(_ trend: [TrendRow], days: Int = 14, now: Date = Date()) -> [TrendPoint]` — exactly `days` points ending today (local), zero-filled; multiple rows for the same date are summed; `key` is local `yyyy-MM-dd`.

- [ ] **Step 1: Write the failing tests**

- `trendSeries zero-fills and orders last 14 local days` — for the `json` trend from Task 2 and `now` = `2026-12-17 15:00` local: `series.count == 14`; `series.last?.key == "2026-12-17"` and `.value == 384667`; `series[12].key == "2026-12-16"` and `.value == 100`; `series[0].key == "2026-12-04"` and `.value == 0`.
- `trendSeries sums same-day rows` — two rows dated today with `100` and `50` → `series.last?.value == 150`.
- `trendSeries handles empty input` — `[]` → 14 points, all zero.

- [ ] **Step 2: Run the tests and verify they fail**

Run: `./menubar/test.sh`
Expected: compile error — `cannot find 'trendSeries' in scope`.

- [ ] **Step 3: Implement `trendSeries`**

Build a `[String: Double]` by summing `total_tokens` per `date`, then walk back `days - 1 … 0` with `Calendar.current.date(byAdding: .day, value: -offset, to: now)` and format each with the same local key used by `todayKey`.

- [ ] **Step 4: Run the tests and verify they pass**

Run: `./menubar/test.sh`
Expected: all `ok`, exit 0.

- [ ] **Step 5: Commit**

```bash
git add menubar/src/Models.swift menubar/test/ModelsTest.swift
git commit -m "feat(menubar): add 14-day trend bucketing with tests"
```

---

### Task 4: Poll store (fetch, last-good, inflight guard)

**Files:**
- Create: `menubar/src/Store.swift`
- Modify: `menubar/test.sh` (add `Store.swift` to the compiled sources)
- Create: `menubar/test/StoreTest.swift`

**Interfaces:**
- Consumes: `StatsPayload`, `OrchestrationPayload` (Task 2).
- Produces:
  - `final class Store: ObservableObject` with `@Published private(set) var stats: StatsPayload?`, `@Published private(set) var orch: OrchestrationPayload?`, `@Published private(set) var lastError: String?`, `@Published private(set) var lastUpdated: Date?`, `@Published private(set) var inflight = false`
  - `init(baseURL: URL = Store.defaultBaseURL, session: URLSession = Store.makeSession())`
  - `static var defaultBaseURL: URL` — `ProcessInfo.processInfo.environment["USAGE_MENUBAR_BASE_URL"].flatMap(URL.init(string:)) ?? URL(string: "http://127.0.0.1:8787")!` (the env override exists so the offline state can be tested by pointing at a dead port).
  - `static func makeSession() -> URLSession` — `URLSession(configuration: .ephemeral)` with `timeoutIntervalForRequest = 6` and `timeoutIntervalForResource = 6`.
  - `func refresh() async` — never throws; sets `inflight` true for the duration and returns immediately if already true; fetches both endpoints concurrently with `session.data(from:)`. On success of `/api/stats`, set `stats` and `lastUpdated`; on success of `/api/orchestration`, set `orch`. If stats fails and `stats` was already non-nil, keep the old value and set `lastError` to the error's `localizedDescription`; if stats fails and `stats == nil`, set `lastError`. Orchestration failure alone sets `lastError = "orchestration: <desc>"` and leaves `stats` untouched. Clear `lastError` to nil when stats succeeds and orchestration also succeeds.
  - `var isStale: Bool { lastError != nil && stats != nil }`

- [ ] **Step 1: Write the failing tests in `menubar/test/StoreTest.swift`**

Use a `URLProtocol` subclass that records requests and returns canned `(status, body)` pairs keyed by `URL.path`, registered on an `URLSessionConfiguration.ephemeral` whose `protocolClasses = [MockURLProtocol.self]`. Tests (each `async`, awaited from a top-level `await` with `RunLoop` pumping as needed — if top-level async is awkward under `swiftc`, use `semaphore` wrapping):

- `first successful refresh populates stats and orch` — both endpoints return the Task 2 fixture and an orchestration fixture `{"root":{"id":"r","active":true},"children":[{"id":"c"}],"live":true,"live_root_count":1,"dispatches":[]}`; after `await store.refresh()`: `stats != nil`, `orch != nil`, `lastError == nil`, `lastUpdated != nil`, `inflight == false`.
- `stats failure with no prior payload keeps stats nil and sets lastError` — `/api/stats` returns 500; after refresh: `stats == nil`, `lastError != nil`, `isStale == false`.
- `stats failure after a good payload keeps the old payload and marks stale` — first refresh good, then stats returns 500; after second refresh: `stats` is still non-nil, `isStale == true`.
- `orchestration failure alone keeps stats live` — stats 200, orchestration 500; `stats != nil`, `lastError?.hasPrefix("orchestration:") == true`.
- `concurrent refresh calls are coalesced` — call `refresh()` twice without awaiting in between; the mock records exactly one `/api/stats` request.

- [ ] **Step 2: Run the tests and verify they fail**

Run: `./menubar/test.sh`
Expected: compile error — `cannot find 'Store' in scope`.

- [ ] **Step 3: Implement `menubar/src/Store.swift`**

`import Foundation` + `import Combine` (for `ObservableObject`/`@Published`; SwiftUI is not needed here). Use `async let` for the two fetches and `JSONDecoder` with no custom strategy. Decode errors are surfaced through the same `lastError` path as transport errors.

- [ ] **Step 4: Update `menubar/test.sh` to compile `Store.swift` too**

Add `menubar/src/Store.swift` to the `swiftc` source list in `menubar/test.sh`. Staging already concatenates every `menubar/test/*.swift` into one `main.swift` (fixed in Task 2's fix round). Verify by confirming output contains `ok - ` lines from BOTH test files.

- [ ] **Step 5: Run the tests and verify they pass**

Run: `./menubar/test.sh`
Expected: all `ok`, exit 0.

- [ ] **Step 6: Commit**

```bash
git add menubar/src/Store.swift menubar/test/StoreTest.swift menubar/test.sh
git commit -m "feat(menubar): add poll store with last-good fallback and tests"
```

---

### Task 5: SwiftUI app — MenuBarExtra, popover, open-in-dashboard

**Files:**
- Replace: `menubar/src/main.swift`
- Create: `menubar/src/PopoverView.swift`

**Interfaces:**
- Consumes: `Store` (Task 4), all formatters (Task 2), `trendSeries` (Task 3).
- Produces:
  - `func dashboardURL(sessionID: String?) -> URL` — `http://127.0.0.1:8787/` with query item `session` only when `sessionID` is non-nil, built with `URLComponents`.
  - `@main struct UsageMenuBarApp: App` — `@StateObject private var store = Store()`; `MenuBarExtra(store.title) { PopoverView(store: store) }.menuBarExtraStyle(.window)`; on appear schedules `Timer` every 5 s calling `Task { await store.refresh() }` and fires one immediately.
  - `extension Store { var title: String { titleText(stats: stats, orch: orch) } }`
  - `struct PopoverView: View` — frame `360 × 520`, sections in a `ScrollView` in the spec's order: header, fleet tree (root + up to 6 children, `+N more`), dispatch chips (up to 8), tokens today + cache hit, `TrendBars`, models top 5, orphan alert when `> 0`, footer.
  - `struct TrendBars: View` — `let points: [TrendPoint]`; draws bars with `Path`/`Rectangle` in an `HStack`-free `GeometryReader`; the last bar is full-opacity, others 35 %; zero-value bars have height 0.
  - Row tap → `NSWorkspace.shared.open(dashboardURL(sessionID: row.id))`.
  - Footer "Quit" → `launchctl bootout gui/<uid>/com.shahil.usage-dashboard.menubar` via `Process`, then `NSApp.terminate(nil)`.

- [ ] **Step 1: Build with the stub replaced by the real app and verify it compiles**

Run: `./menubar/build.sh`
Expected: exit 0. (No unit test is possible for SwiftUI layout under `swiftc` alone; the compile plus the manual check in Step 3 is the gate.)

- [ ] **Step 2: Verify `dashboardURL` with a unit test**

Add to `menubar/test/ModelsTest.swift`: `dashboardURL(sessionID: "local-abc")?.absoluteString == "http://127.0.0.1:8787/?session=local-abc"` and `dashboardURL(sessionID: nil)?.absoluteString == "http://127.0.0.1:8787/"`. Move `dashboardURL` into `Models.swift` so it stays testable without SwiftUI. Run `./menubar/test.sh` → all `ok`.

- [ ] **Step 3: Launch the built app and verify visually**

Run: `open build/UsageMenuBar.app; sleep 3; pgrep -x UsageMenuBar`
Expected: a PID is printed and a `● 1 · …` (or `○ …`) item appears in the menu bar. Click it: popover shows LIVE/IDLE badge, fleet tree, tokens today, sparkline, models. Click a session row: the default browser opens `http://127.0.0.1:8787/?session=<id>` (the drawer opens only after Task 6). Close the popover.

- [ ] **Step 4: Kill the app and check the offline title**

Run: `pkill -x UsageMenuBar; USAGE_MENUBAR_BASE_URL=http://127.0.0.1:1 build/UsageMenuBar.app/Contents/MacOS/UsageMenuBar & sleep 3`
Expected: the menu bar item reads `⚠︎ offline`. Then `pkill -x UsageMenuBar`. (Launch the binary directly rather than via `open`: `open` goes through LaunchServices and does not reliably forward the caller's environment. The override is read by `Store.defaultBaseURL`, Task 4.)

- [ ] **Step 5: Commit**

```bash
git add menubar/src/main.swift menubar/src/PopoverView.swift menubar/src/Models.swift menubar/test/ModelsTest.swift
git commit -m "feat(menubar): add MenuBarExtra app with fleet popover and open-in-dashboard"
```

---

### Task 6: Dashboard `?session=` deep link

**Files:**
- Modify: `components/Dashboard.tsx`

**Interfaces:**
- Produces: no exported change. On first loaded `stats`, if `window.location.search` has `session=<id>`, set `inspectorId` to it and `activeNav` to `overview`, then strip the param with `history.replaceState`. Runs once per page load.

- [ ] **Step 1: Write the failing test**

Add `tests/deep-link.test.ts` using `node:test`. Since `Dashboard.tsx` is a client component with hooks, test the pure helper that will be extracted: create `lib/deep-link.ts` exporting `consumeSessionParam(search: string): string | null` (returns the decoded `session` value, or null). Tests: `"?session=abc"→"abc"`; `"?x=1&session=a%2Fb"→"a/b"`; `"?session="→null`; `"?foo=1"→null`; `""→null`.

- [ ] **Step 2: Run the test and verify it fails**

Run: `npm run test`
Expected: FAIL — `Cannot find module '../lib/deep-link.ts'`.

- [ ] **Step 3: Implement `lib/deep-link.ts` and wire it in `Dashboard.tsx`**

Helper: parse with `new URLSearchParams(search)`, `const v = p.get('session'); return v ? v : null`. In `Dashboard.tsx`, add a `useRef(false)` guard and a `useEffect` keyed on `stats?.sessions` that, when `stats` is non-nil and the guard is unset, calls the helper with `window.location.search`, sets `inspectorId`/`activeNav` if non-null, strips `session` (and a leading `?`/`&` if it leaves an empty search) via `history.replaceState(null, '', nextPath)`, and sets the guard.

- [ ] **Step 4: Run the tests and verify they pass**

Run: `npm run test`
Expected: all tests pass, including `deep-link`.

- [ ] **Step 5: Verify end-to-end in the browser**

The dev server autostarts and hot-reloads. Run: `curl -s 'http://127.0.0.1:8787/?session=<real id from /api/stats>' -o /dev/null -w '%{http_code}\n'`
Expected: `200`. Then open that URL in a browser and confirm the session drawer opens on load and the URL loses the `session` param.

- [ ] **Step 6: Run `npm run build` and verify it passes**

Run: `npm run build`
Expected: exit 0, no type errors.

- [ ] **Step 7: Commit**

```bash
git add lib/deep-link.ts tests/deep-link.test.ts components/Dashboard.tsx
git commit -m "feat(dashboard): open session drawer from ?session= deep link"
```

---

### Task 7: LaunchAgent install/uninstall scripts, README, docs

**Files:**
- Create: `menubar/install.sh`
- Create: `menubar/uninstall.sh`
- Create: `menubar/README.md`
- Modify: `docs/native-widget-recon.md` (status line)

**Interfaces:**
- Produces: `./menubar/install.sh` builds, writes `~/Library/LaunchAgents/com.shahil.usage-dashboard.menubar.plist` (ProgramArguments `[/usr/bin/open, -W, <abs app path>]`, `RunAtLoad` true, `KeepAlive` true, `ThrottleInterval` 10), bootouts if loaded, bootstraps, prints `launchctl print` state/pid. `./menubar/uninstall.sh` bootouts and deletes the plist. Both `set -euo pipefail` and resolve the repo root from the script location.

- [ ] **Step 1: Write the two scripts and the README**

README sections: what it is, build (`./menubar/build.sh`), install/uninstall, how to quit, troubleshooting (offline title → dashboard not running; item missing after rebuild → re-run install), where logs go (`~/Library/Logs/Usage/menubar.log` via `StandardOutPath`/`StandardErrorPath` in the plist).

- [ ] **Step 2: Install and verify the agent is running**

Run: `./menubar/install.sh && launchctl print gui/$(id -u)/com.shahil.usage-dashboard.menubar | grep -E 'state =|pid =' && pgrep -x UsageMenuBar`
Expected: `state = running`, a pid, and a `UsageMenuBar` process.

- [ ] **Step 3: Verify KeepAlive relaunch on crash**

Run: `pkill -x UsageMenuBar; sleep 12; pgrep -x UsageMenuBar`
Expected: a (new) pid — launchd restarted it.

- [ ] **Step 4: Verify Quit actually quits**

Open the popover, click Quit, then: `sleep 3; pgrep -x UsageMenuBar; launchctl print gui/$(id -u)/com.shahil.usage-dashboard.menubar 2>&1 | head -1`
Expected: no pid; `Could not find service` — the agent is gone, not restarted.

- [ ] **Step 5: Re-install so the final state is running**

Run: `./menubar/install.sh && pgrep -x UsageMenuBar` → pid.

- [ ] **Step 6: Update `docs/native-widget-recon.md` status line**

Change line 3 to: `Status: **built** — Option A (native menu bar app) shipped 2026-12-17 as \`menubar/\`; see \`menubar/README.md\`.`

- [ ] **Step 7: Commit**

```bash
git add menubar/install.sh menubar/uninstall.sh menubar/README.md docs/native-widget-recon.md
git commit -m "feat(menubar): add LaunchAgent install/uninstall scripts and README"
```

---

### Task 8: Final verification

- [ ] **Step 1: Run the full suite**

Run: `./menubar/test.sh && npm run test && npm run build`
Expected: all pass.

- [ ] **Step 2: Confirm clean tree**

Run: `git status --short`
Expected: only pre-existing unrelated modifications (the `litellm-telemetry` work-in-progress files), nothing from this feature.

- [ ] **Step 3: Confirm the agent is loaded and the app is live**

Run: `launchctl print gui/$(id -u)/com.shahil.usage-dashboard.menubar | grep -E 'state =|pid =' && pgrep -x UsageMenuBar`
Expected: running, with a pid.
