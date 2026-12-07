# Next.js Conversion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the stdlib-only Python dashboard (`dashboard.py` + `usage_db.py`) with a behavior-parity Next.js App Router project — same JSON API contract, same UI behavior, same degraded/readonly semantics.

**Architecture:** Next.js at repo root. All six API endpoints become App Router route handlers (`app/api/**/route.ts`) over a TypeScript port of the read-only query layer (`lib/usage-db.ts`, Node's built-in `node:sqlite`). The embedded HTML/JS string becomes client React components polling the same routes on the same cadence. The Python app stays runnable alongside until the final cutover task.

**Tech Stack:** Next.js (latest stable 15.x), React 19, TypeScript, `node:sqlite` (Node ≥ 22.5 built-in — no sqlite npm package), `node --test` (native TS on Node 24) for tests.

**Spec:** `docs/superpowers/specs/2026-12-07-nextjs-conversion-design.md`

## Global Constraints

- Runtime dependencies limited to `next`, `react`, `react-dom`. No chart library, no sqlite npm package, no CSS framework.
- Bind `127.0.0.1` only, default port `8787`. DB path from `USAGE_DB` env, default `~/.hermes/state.db` (expand `~` with `os.homedir()`).
- Read-only guarantee: every DB open is `new DatabaseSync('file:' + uriEncodedPath + '?mode=ro')` + `PRAGMA busy_timeout = 2000`; fresh connection per read; close in `finally`. Never open writable.
- API JSON contract byte-compatible with the Python server: same keys, same values, same status codes (503 missing-DB, 404 bad input, degraded 200s with `degraded: true`).
- Timestamps: unixepoch REAL seconds → local-time strings `"YYYY-MM-DD HH:MM"` (`_iso` parity) or full seconds where the Python emits them (`generated_at`: `YYYY-MM-DD HH:MM:SS`). Local-day bucketing in JS, never SQL `date()`.
- npm installs on this machine must use a project-local cache: `npm install --cache .npm-cache` (root-owned `~/.npm` causes EACCES). `.npm-cache/` gitignored.
- Polling cadence unchanged: stats 5s, observability 15s, antigravity 60s.
- Gates: `node --test tests/` green and `npm run build` green at every commit; cutover only in the final task.
- Commits per task; never commit `node_modules/`, `.next/`, `.npm-cache/`.

## Review Focus

Likely-to-bite inputs the tests must pin:

1. **DB path containing `?` or `#`** — legal on macOS; unencoded URI breaks the `mode=ro` connection. → pinned in Task 2 (`uriEscaping` test, ported from Python).
2. **Degraded fallback identity** — after a read failure the payload must carry `degraded: true`, fresh `generated_at`, and last-good numbers; missing DB must 503 even when last-good exists. → pinned in Task 4.
3. **Malformed calendar dates** — `2026-02-30`, `2026-1-5`, empty string → 404, never crash. → pinned in Task 4.
4. **Legacy schema DBs** — `sessions` table without the optional columns must still render (schema-tolerant column detection). → pinned in Task 2.
5. **Non-GET verbs on API routes** — must return 405 with JSON body, not Next's default HTML. → pinned in Task 4.
6. **Empty database** — every section renders zeroed/empty state, never crashes. → pinned in Task 4 + manual parity check Task 8.

---

### Task 1: Project scaffolding

**Files:**
- Create: `package.json`, `tsconfig.json`, `next.config.ts`, `app/layout.tsx`, `app/globals.css`, `app/page.tsx`, `middleware.ts`
- Create: `.gitignore` (append entries)
- Test: `tests/scaffold.test.ts`

**Interfaces:**
- Produces: working `npm run dev` / `npm run build` / `npm test` on port 8787 bound to 127.0.0.1; `middleware.ts` exporting `middleware(req: Request) → Response | undefined` (405 contract, consumed by Task 4's test).

- [ ] **Step 1: Scaffold** — run `npm init -y`, then `npm install next@latest react@latest react-dom@latest --cache .npm-cache` and `npm install -D typescript @types/node @types/react @types/react-dom --cache .npm-cache`. (Use the exact project-local cache flag; if Next asks, decline Tailwind/ESLint extras — plain defaults only.)
- [ ] **Step 2: Config** — `package.json` scripts: `dev`/`start`: `next dev -H 127.0.0.1 -p 8787` / `next start -H 127.0.0.1 -p 8787`, `build`: `next build`, `test`: `node --test tests/`. `tsconfig.json`: Next.js defaults (strict true). `next.config.ts`: `export default { reactStrictMode: true }`. Append to `.gitignore`: `node_modules/`, `.next/`, `.npm-cache/`, `next-env.d.ts` only if generated.
- [ ] **Step 3: Failing test** — `tests/scaffold.test.ts`: read `middleware.ts` source, assert it contains a 405 branch returning `{"error": "method not allowed"}` with `Allow: GET` header; assert `package.json` scripts contain `test`.
- [ ] **Step 4: Implement `middleware.ts`** — matcher: `['/api/:path*']`; for any request whose method is not GET/HEAD, return `Response.json({error: 'method not allowed'}, {status: 405, headers: {Allow: 'GET'}})`. GET/HEAD pass through.
- [ ] **Step 5: Minimal page** — `app/layout.tsx`: `<html>` with Google Fonts `<link>` tags copied verbatim from `dashboard.py` lines 336-338 (JetBrains Mono + Plus Jakarta Sans); `app/globals.css`: copy the entire `:root {...}` token block and all CSS from `dashboard.py`'s `<style>` block verbatim into globals.css (pure port, no renaming). `app/page.tsx`: `'use client'` shell rendering `<h1>Agent Fleet</h1>` (placeholder for Task 5).
- [ ] **Step 6: Verify** — `npm run build` exits 0; `node --test tests/` passes; `npm run dev` serves `http://127.0.0.1:8787` (curl returns 200), then stop it.
- [ ] **Step 7: Commit** — `git add -A && git commit -m "feat: nextjs scaffolding with 405 middleware + ported css tokens"`

---

### Task 2: Query layer port (`lib/usage-db.ts`)

**Files:**
- Create: `lib/types.ts`, `lib/usage-db.ts`
- Test: `tests/fixtures.ts`, `tests/usage-db.test.ts`
- Reference: `usage_db.py` (entire), `tests/test_usage_db.py`

**Interfaces:**
- Consumes: nothing (leaf).
- Produces (Task 3/4 depend on these exact names):
  - `class UsageDB { constructor(path: string); summary(): Summary; perModel(): ModelRow[]; trend(days?: number): TrendRow[]; recentSessions(limit?: number): SessionRow[]; calendar(months?: number): TrendRow[]; day(dateIso: string): DayPayload; observability(days?: number): ObservabilityPayload; sessionDetail(id: string): SessionDetail | null; connect(): DatabaseSync /* exposed for retry tests */ }`
  - `formatTokens(n: number): string`
  - Types in `lib/types.ts`: `Summary, ModelRow, TrendRow, SessionRow, DayPayload {models, sessions}, ObservabilityPayload, SessionDetail {session, children, turns}`
- All numbers: SQLite returns REAL/INTEGER — keep JS numbers; token sums are integers (Math.round where Python used int()).

- [ ] **Step 1: Fixtures** — port `tests/test_usage_db.py`'s `FIXTURE_SCHEMA` + `build_fixture_db` into `tests/fixtures.ts` as `buildFixtureDb(path: string): void` (same rows: s1 ended 25101/2219/0.05; s2 zero-token NULL-cost; s3 open; three session_model_usage rows). Use `node:sqlite` for fixture creation (writable — it's a temp file, not the real DB).
- [ ] **Step 2: Failing tests** — `tests/usage-db.test.ts`, `node:test` + `node:assert`, porting every assertion class from `test_usage_db.py`: fmtTokens (zero/thousands/millions/boundaries/negative-float); summary totals+keys; per-model grouping/order/zero-row/keys/sort-desc; recentSessions active-flag/fields/limit; URI escaping (`dash?board#test.db` connects, 3 sessions); trend buckets+join, excludes old days (backdated 31d row: absent at days=30, present at days=60 with exact totals); calendar today-present/cutoff at months=6 vs 12/grouping-by-model; day filters (keys, model-a aggregates exact, sessions {s1,s2,s3}, active flags), excludes other dates, malformed dates raise (`not-a-date`, `2026-13-45`, `2026-02-30`, `2026-1-5`, `2026/12/04`, ``); write attempt on `connect()` throws; retry: monkey-patch/stub `connect` to throw, assert exactly 3 attempts then propagate.
- [ ] **Step 3: Run to verify fail** — `node --test tests/usage-db.test.ts` fails (module missing).
- [ ] **Step 4: Implement `lib/types.ts` + `lib/usage-db.ts`** — port `usage_db.py` 1:1:
  - `_read`: retry loop MAX_ATTEMPTS=3, backoff 100/300 ms (`await new Promise(r => setTimeout(r, ms))`), rethrow after final attempt; catch only busy/locked errors (`code === 'ERR_SQLITE_ERROR' && /locked|busy/i.test(message)`) — other errors propagate immediately.
  - `_connect`: `file:` URI with `encodeURIComponent(path)` preserving `/` (Python `quote(path, safe='/')`), `mode=ro`, `PRAGMA busy_timeout = 2000`.
  - Schema tolerance: `_tableColumns(conn, name)` via `PRAGMA table_info`; `_querySessions` builds SELECT from `_OPTIONAL_SESSION_COLS` ∩ actual columns; cache_hit_pct, duration_sec, active flag, health classification (`_session_health` logic: retry > loop > heavy > ok) — exact port.
  - `_iso(ts)`: `new Date(ts*1000)` → local `YYYY-MM-DD HH:MM` (minute precision); `null` → `null`.
  - `summary()`: single aggregate query — note SQLite `FILTER` clause works in node:sqlite; keep same SQL shape.
  - `perModel()`: GROUP BY model, sort by total_tokens desc.
  - `trend(days)`: cutoff = now − days·86400; local-day bucket via `new Date(started_at*1000)` → `toLocaleDateString('en-CA')` (yields YYYY-MM-DD local) — NOT SQL date(); sorted output.
  - `recentSessions(limit=50)`, `calendar(months=6)` (cutoff months·30.4375·86400), `day(dateIso)` (strict `YYYY-MM-DD` round-trip validation → throw `ValueError`-equivalent `Error` with `name='ValueError'`), `observability(days=14)` (top tools, hotspot files via the same file-path regex, alerts top-10 health≠ok, cache/reasoning/output stats; table_exists guards for `messages`), `sessionDetail(id)` (target + children + up to 150 turns with tool_calls JSON parse, preview 160 chars + ellipsis).
- [ ] **Step 5: Run to verify pass** — `node --test tests/usage-db.test.ts` green.
- [ ] **Step 6: Commit** — `git add lib/ tests/ && git commit -m "feat: port usage-db query layer to typescript with node:sqlite"`

---

### Task 3: agy subprocess + state cache (`lib/agy.ts`, `lib/state.ts`)

**Files:**
- Create: `lib/agy.ts`, `lib/state.ts`
- Test: `tests/agy.test.ts`

**Interfaces:**
- Consumes: Task 2 types.
- Produces:
  - `fetchAntigravityUsage(): Promise<AgyPayload>` where `AgyPayload = {available: boolean; error?: string; fetched_at?: string; description?: string; groups?: unknown[]; stale?: boolean}` — behavior of the SECOND `fetch_antigravity_usage` definition in `dashboard.py:87-112` (timeout=18, check=False, `~/.local/bin/agy` fallback).
  - `getAntigravity(force: boolean): Promise<AgyPayload>` — 60s TTL cache; force bypasses; on failure with cached payload returns `{...cached, stale: true, error}`; module-level cache stored on `globalThis` (dev HMR survival).
  - `lib/state.ts`: `lastGood = {stats, calendar, day: Map<string, DayPayload & {degraded: boolean}>}` on globalThis; `resetState()` for tests.

- [ ] **Step 1: Failing tests** — stub `child_process.execFile`/`spawn` (or inject a runner fn param defaulting to the real one — builder's choice, document it): success JSON `{command: {data: {description, groups}}}` → parsed payload; CLI missing → `{available: false, error: 'agy CLI not found'}`; nonzero exit → error string; invalid JSON → error; cache: second call within TTL doesn't re-run; after TTL it does; failure with warm cache → `stale: true` + old payload + error. State tests: set/get per route, day map keyed by date.
- [ ] **Step 2: Run to verify fail**, then **Step 3: implement**, then **Step 4: verify green** (`node --test tests/agy.test.ts`).
- [ ] **Step 5: Commit** — `git commit -am "feat: agy quota fetch with 60s cache + last-good state store"`

---

### Task 4: API route handlers

**Files:**
- Create: `app/api/stats/route.ts`, `app/api/calendar/route.ts`, `app/api/day/[date]/route.ts`, `app/api/observability/route.ts`, `app/api/session/[id]/route.ts`, `app/api/antigravity/route.ts`
- Test: `tests/routes.test.ts`
- Reference: `dashboard.py:158-298` (do_GET), `tests/test_dashboard.py`

**Interfaces:**
- Consumes: Task 2 `UsageDB`, Task 3 `getAntigravity`/`lastGood`.
- Produces: six `export function GET(req: Request): Promise<Response>` handlers; each route module must export ONLY GET (middleware covers 405).

Shared handler shape (write once in `lib/http.ts`, reuse in all six):
```ts
export function dbErrorResponse(e: unknown, lastGood: object | null): Response | null
// null → caller handles; FileNotFoundError-equivalent (code ENOENT) → 503 {error};
// other SQLITE/OS error → lastGood ? 200 {...lastGood, degraded: true} : 503 {error}
export function missingDbResponse(dbPath: string): Response // 503 {error: "database file not found: <expanded>"}
```

- [ ] **Step 1: Failing tests** — `tests/routes.test.ts`: import each GET handler, call with `new Request('http://x/api/...')` against a temp fixture DB (Task 1 fixtures; point `USAGE_DB`/constructor at it). Port every `test_dashboard.py` assertion: stats 200 keys/summary-shape/models-sorted/trend+sessions-shape; unknown route (call stats handler with `/nope` semantics — Next 404s unknown routes natively; pin the known routes only); missing DB 503 + error text; missing DB 503 even after a good payload; query error after retries → degraded 200 (stub UsageDB to throw post-retry); query error without last-good → 503; calendar 200 + `calendar` key + degraded marker test; day valid 200 models+sessions; day malformed 404; day out-of-range strict-format 404 (`2026/12/04` style); day degraded carries marker + same date; day degraded preserves other dates / 503 when no last-good; antigravity: force param, cache, stale path (via Task 3 stub); session 404 for missing id; observability 200 shape. Also: POST to each route returns 405 JSON — test via `next start` in a dedicated slow test OR assert middleware source covers it (middleware unit test from Task 1 counts; add one integration assertion if `next start` is flaky in CI-less env — builder's call, document).
- [ ] **Step 2: Run to verify fail.**
- [ ] **Step 3: Implement all six routes + `lib/http.ts`** — per-route logic exactly as `dashboard.py:158-298`: expand+check DB file (`fs.statSync` isFile) BEFORE query; `generated_at` fresh on every stats response (even degraded) with format `YYYY-MM-DD HH:MM:SS`; day route validates `params.date` round-trip (`new Date` parse + reformat compare) → 404; session route 404 `session not found: <id>`; observability has NO degraded fallback (503 on error — parity with Python lines 263-273); antigravity supports `?refresh=1`.
- [ ] **Step 4: Run full suite green** — `node --test tests/`.
- [ ] **Step 5: Smoke** — `npm run dev`; curl `127.0.0.1:8787/api/stats` against the real `~/.hermes/state.db` → 200 JSON with all keys; curl `-X POST` → 405 JSON; `curl /api/day/not-a-date` → 404. Record outputs. Stop server.
- [ ] **Step 6: Commit** — `git commit -am "feat: six api route handlers with degraded fallback parity"`

---

### Task 5: UI shell + polling hooks

**Files:**
- Create: `components/Banners.tsx`, `components/Sidebar.tsx`, `components/Shell.tsx` (or fold into `app/page.tsx` — builder's call), `lib/hooks.ts`, `lib/format-client.ts`
- Modify: `app/page.tsx`
- Test: `tests/format.test.ts`

**Interfaces:**
- Consumes: Task 4 routes.
- Produces: `usePoll<T>(url: string, ms: number): {data: T | null; error: string | null; degraded: boolean; reload: () => void}`; `formatTokens/formatCost/fmtDateKey/relTime/fmtHm/lastNDays/datesBetween/modelIndexMap/colorFor` (pure ports of the JS helpers at `dashboard.py:1042-1140`); shell with nav state `activeNav: 'overview'|'flow'|'tokens'|'models'|'sessions'`, `selectedDate`, `rangeStart`, `rangeEnd`, `trendRangeDays` (7/14/30/180, default 14) lifted to the shell and passed down (spec decision).

- [ ] **Step 1: Port pure helpers to `lib/format-client.ts`** and write `tests/format.test.ts` asserting: fmtTokens parity (incl. Task 2 cases), fmtCost `$` formatting, fmtDateKey local YYYY-MM-DD, lastNDays count, datesBetween inclusive, modelIndexMap stable order, colorFor deterministic per model index.
- [ ] **Step 2: Implement `usePoll`** — fetch → parse JSON; non-ok: parse `{error}` → throw path sets `error`; ok: set data, clear error; `degraded` from payload field; `setInterval` at `ms`; cleanup on unmount; `reload()` immediate.
- [ ] **Step 3: Implement shell** — sidebar nav (5 items + badges), header (page title, search box, live badge, `generatedAt`, range pills 7D/14D/1M/6M, calendar trigger popover, reset button), degraded/error banners, footer. Port markup from `dashboard.py:770-1018` into JSX; CSS is already global from Task 1. Nav switching: show/hide sections via `data-section` membership (port `switchNav`), keyboard shortcuts 1-5 (skip when INPUT/TEXTAREA/SELECT focused or meta/ctrl held), `/` focuses search, Escape closes calendar/drawer.
- [ ] **Step 4: Verify** — `node --test tests/format.test.ts` green; `npm run dev` renders shell (sidebar + empty sections, no console errors); `npm run build` green.
- [ ] **Step 5: Commit** — `git commit -am "feat: ui shell with sidebar nav, banners, polling hooks"`

---

### Task 6: Data panels — summary, models, sessions, antigravity

**Files:**
- Create: `components/SummaryCards.tsx`, `components/ModelsTable.tsx`, `components/SessionsTable.tsx`, `components/AntigravityPanel.tsx`, `components/TierStrip.tsx`, `components/FleetInsights.tsx`
- Modify: `app/page.tsx` (wire with `usePoll('/api/stats', 5000)` and `/api/antigravity` 60s)

**Interfaces:**
- Consumes: Task 5 hooks/helpers; `/api/stats`, `/api/antigravity`.
- Produces: props-typed components; `SessionRow` click → `onInspect(id)` callback prop (Task 7 drawer).

- [ ] **Step 1: Port renderers 1:1** — `renderSummary` (`dashboard.py:1224-1332`, incl. KPI deltas vs previous payload — keep a `prevSummary` ref), tier strip (1165), fleet insights bullets (1197), models table (1334-1388: share bar, sparkline column, last-seen relTime), sessions table (1754-1903: tree/flat view pills, source filter pills, health pills `renderHealthPill`, live ● marker, time relTime, row click → onInspect), antigravity panel (3032-3095: grid of groups, description, updated-at, Refresh button → reload(force=true), stale badge).
- [ ] **Step 2: Wire + verify** — dev server renders real data from `~/.hermes/state.db` (compare numbers against `python3 dashboard.py --port 8790` side by side — same summary totals, same model rows); `npm run build` green.
- [ ] **Step 3: Commit** — `git commit -am "feat: summary, models, sessions, antigravity panels"`

---

### Task 7: Charts — trend chart, live monitor, orchestration flow, fleet health, live activity

**Files:**
- Create: `components/charts.ts` (pure: `monotonePath`, `areaPath`, `niceCeil`, `fmtAxisTokens`, palette/OTHER_COLOR), `components/TrendChart.tsx`, `components/LiveMonitor.tsx`, `components/OrchestrationFlow.tsx`, `components/FleetHealth.tsx`, `components/LiveActivity.tsx`
- Modify: `app/page.tsx`
- Reference: `dashboard.py:1389-1740` (trend), `1946-2076` (live math), `2077-2308` (live monitor), `2734-2899` (flow/health/activity)

**Interfaces:**
- Consumes: Task 5 helpers, `/api/stats` payload trend + sessions; shell range state (`trendRangeDays`, `selectedDate`, `rangeStart/End`).
- Produces: `TrendChart` with click-to-select-day behavior (single click → selectedDate, two-click → range) and tooltip overlay; `LiveMonitor` with sample-rate math ported exactly (`recordLiveSample`, `liveAccruedAt`, `liveRate` at 1946-1990 — client-side sample buffer in a ref).

- [ ] **Step 1: Port chart math to `components/charts.ts`** + unit tests in `tests/charts.test.ts`: monotonePath/areaPath produce valid SVG path strings for known inputs (golden strings from current implementation — compute once by running the Python dashboard's functions via node port equivalence on 3 fixed point sets), niceCeil axis steps, fmtAxisTokens.
- [ ] **Step 2: Port renderers** — trend chart (stacked daily bars per model, legend, overlay tooltip with per-model values, reset button, range label; `renderTrend` 1453-1740), live monitor (15-min buckets, now/since-load KPIs, running sessions list), orchestration flow DAG (parent→children SVG edges from sessions; `renderOrchestrationFlow` 2734-2808 + window pills 15m/1h/24h/All; node click → onInspect), fleet health gauge+bars (2809-2875), live activity feed (2876-2899).
- [ ] **Step 3: Verify** — dev server: charts render with real data, tooltips work, clicking a trend bar filters sessions (parity with Python behavior); `npm run build` green.
- [ ] **Step 4: Commit** — `git commit -am "feat: trend/live/flow/fleet charts as react components"`

---

### Task 8: Calendar, day drill-down, observability, session drawer, CSV export, search

**Files:**
- Create: `components/CalendarHeatmap.tsx`, `components/DayDetail.tsx`, `components/ObservabilityPanel.tsx`, `components/SessionDrawer.tsx`
- Modify: `app/page.tsx`
- Reference: `dashboard.py:2309-2733` (calendar/day), `3110-3190` (observability), `3191-3359` (drawer), `3394-3417` (CSV), `3419-3437` (search)

**Interfaces:**
- Consumes: `/api/calendar`, `/api/day/[date]`, `/api/observability` (15s poll), `/api/session/[id]`; shell `selectedDate/rangeStart/rangeEnd`.
- Produces: calendar popover (locale select en-US/ar-SA/he-IL, month grids, per-model tooltip, day click → loadDay → DayDetail replaces Sessions section view), stale-note, observability panels (top tools, hotspot files), drawer (session meta, children, turns list, close button + backdrop + Escape), CSV export (exact header/row format from `dashboard.py:3398-3413`, filename `agent-fleet-telemetry-<date>.csv`), global search (filter sessions+models rows by substring, case-insensitive).

- [ ] **Step 1: Implement all five components** — port behavior 1:1 (calendar stale-note on degraded; day-detail models+sessions tables; drawer turn previews with compacted/reasoning/tool badges; CSV identical quoting; search hides non-matching `<tr>`s).
- [ ] **Step 2: Parity check** — run `python3 dashboard.py --port 8790` and `npm run dev` (8787) side by side; verify: identical summary cards, model rows, session rows, calendar intensity colors, day drill-down content, drawer turns, CSV content (diff the downloaded files), search filtering, degraded banner behavior (kill nothing — just confirm code path via curl against a bad USAGE_DB path). Record findings.
- [ ] **Step 3: Gates** — `node --test tests/` green; `npm run build` green.
- [ ] **Step 4: Commit** — `git commit -am "feat: calendar, day drill-down, observability, drawer, csv export, search"`

---

### Task 9: Cutover + docs

**Files:**
- Delete: `dashboard.py`, `usage_db.py`, `tests/test_dashboard.py`, `tests/test_usage_db.py`, `__pycache__/`
- Modify: `README.md` (full rewrite: run via `npm run dev`, `USAGE_DB` env, API table, test command `npm test`, ported the two documented divergences + python-side bucketing note), `.gitignore` final pass

**Interfaces:** none — final task.

- [ ] **Step 1: Remove Python files** — `git rm dashboard.py usage_db.py tests/test_dashboard.py tests/test_usage_db.py` (leave `__pycache__` removal untracked-ignored).
- [ ] **Step 2: Rewrite README** — mirror the Python README's sections (what it shows, run, flags→env, data source, read-only guarantee, refresh behavior, API, timestamps/bucketing notes, troubleshooting, tests) with Next.js commands. Keep the two divergence notes.
- [ ] **Step 3: Final gates** — `node --test tests/` green, `npm run build` green, `npm run dev` serves the full dashboard on 8787 against the real DB (curl `/`, all six API routes 200/expected codes).
- [ ] **Step 4: Commit** — `git commit -am "feat: cutover — retire python dashboard, nextjs is the app"`

---

## Self-review notes

- Spec coverage: every spec section maps to a task — scaffolding/405 (T1), query layer+readonly (T2), agy+state (T3), routes+degraded+405+404 (T4), shell/state-lifting/keyboard (T5), panels (T6), charts+polling cadence (T7), calendar/observability/drawer/CSV/search (T8), cutover+README (T9). Google Fonts decision → T1. npm cache constraint → Global + T1.
- The 4 obsolete Python HTML-scaffolding tests are intentionally unported (spec "Builder check — Minor").
- Review Focus items 1-6 all have owning tasks/tests: T2 (1, 4), T4 (2, 3, 5, 6), T7-T8 manual parity covers 6's UI side.
