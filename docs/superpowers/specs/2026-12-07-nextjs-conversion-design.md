# Next.js Conversion — Design

Date: 2026-12-07
Status: awaiting approval
Driver: easier UI iteration — the current 3,100-line embedded HTML/JS string in
`dashboard.py` is painful to iterate on; React components replace it.

## Intent

Convert the Hermes token-usage dashboard from a stdlib-only Python app
(`dashboard.py` 3,452 lines + `usage_db.py` 495 lines, 28 unittests) to a single
TypeScript Next.js App Router project. **Behavior parity, not a redesign**: same
JSON API contract, same look, same polling cadence, same degraded-fallback
semantics. The win is maintainability of the UI, not new features.

## Goals

1. One Next.js project (repo root) serving the dashboard on
   `http://127.0.0.1:8787` — identical dev workflow to today's
   `python3 dashboard.py`.
2. Byte-compatible JSON API contract for all 6 endpoints (same keys, same
   shapes, same status codes incl. 503/404/405 paths).
3. Read-only DB guarantee preserved: `node:sqlite` (`DatabaseSync`) opened as
   `file:<path>?mode=ro` URI — **verified on Node 24.16**: writes fail with
   `attempt to write a readonly database`. No `sqlite3` npm package, no native
   deps.
4. Degraded/last-good fallback, 3-attempt retry with 100/300 ms backoff on
   busy/locked, GET-only API — all preserved.
5. Tests ported to Node's built-in runner: `node --test` (verified: runs
   `.ts` natively on Node 24; erasable-TS-syntax-only rule applies).
6. UI rebuilt as React client components with the same visuals, charts (vanilla
   SVG — no chart library), calendar heatmap, tabs, and polling intervals
   (stats 5 s, observability 15 s, antigravity 60 s).

## Non-goals

- No visual redesign, no new charts/tabs/metrics.
- No auth, no multi-user, no network exposure (stays 127.0.0.1).
- No SSR/streaming fanciness — one client-rendered page (same as today).
- No chart/UI libraries beyond what Next.js itself pulls in.

## Anti-goals

- **Any write to the state DB, ever.** A code path that opens the DB without
  `mode=ro` fails review.
- Breaking the API contract (the frontend and any curl scripts keep working).
- Growing scope: features get added after the port ships, not during.

## Constraints

- Node v24.16.0 / npm 11.13.0 on this machine (node:sqlite needs ≥ 22.5).
- npm on this machine: root-owned files in `~/.npm` cache cause EACCES —
  installs must use a project-local cache (`.npm-cache/`, gitignored) via
  `npm_config_cache` env or `--cache` flag.
- Next.js latest stable (15.x), App Router, TypeScript.
- Runtime deps limited to `next`, `react`, `react-dom` (+ their peer dev deps
  for build/lint/types). Nothing else.
- Google Fonts stay as runtime `<link>` CDN tags in the layout (same as today;
  avoids build-time network dependency of `next/font`).
- Uncommitted WIP currently sits on `main` (`dashboard.py`,
  `tests/test_dashboard.py`, `usage_db.py` modified). It must be committed as a
  pre-conversion checkpoint before the rewrite starts (user's call to confirm).

## Approaches considered

1. **Full Next.js rewrite (chosen).** One TS codebase; API route handlers
   replace the Python HTTP server; `lib/usage-db.ts` ports the query layer;
   React components replace the HTML string. Trades away "zero npm deps"
   identity — accepted, the whole point is UI iteration.
2. **Hybrid (Next frontend + Python API).** Keeps proven query layer and its
   tests; two processes and two runtimes forever; degraded logic splits across
   languages. Rejected.
3. **Static export served by Python.** Single process, but every UI change
   needs a rebuild — worst iteration experience, defeats the driver. Rejected.

## The design

### Repo layout (Next.js at repo root)

```
package.json            # next, react, react-dom; scripts: dev/start/build/test
next.config.ts          # dev/start bind 127.0.0.1, port 8787
tsconfig.json
.gitignore              # + node_modules/, .next/, .npm-cache/
app/
  layout.tsx            # fonts <link>, global CSS vars (ported from :root)
  globals.css           # ported design tokens + component styles
  page.tsx              # shell: sidebar nav + tab routing + polling hooks
  api/
    stats/route.ts      # GET
    calendar/route.ts   # GET
    day/[date]/route.ts # GET
    observability/route.ts
    session/[id]/route.ts
    antigravity/route.ts
lib/
  usage-db.ts           # UsageDB port: all 8 read methods + retry/ro logic
  agy.ts                # `agy usage --json` subprocess + 60 s cache + stale fallback
  state.ts              # per-route last-good payload store (globalThis-cached)
  format.ts             # fmtTokens/fmtCost/relTime/iso-minute helpers (server+client)
  types.ts              # payload interfaces shared by routes and components
components/
  SummaryCards.tsx  ModelsTable.tsx  TrendChart.tsx  CalendarHeatmap.tsx
  SessionsTable.tsx  LiveMonitor.tsx  AntigravityPanel.tsx
  Observability.tsx  SessionDetail.tsx  Banners.tsx  charts/svg.ts
tests/
  usage-db.test.ts      # query layer parity (ported from test_usage_db.py)
  routes.test.ts        # route handlers called directly with Request objects
  format.test.ts
docs/superpowers/specs/ (this file)
```

### Data layer port (`lib/usage-db.ts`)

- `DatabaseSync('file:' + encodedPath + '?mode=ro')`, `PRAGMA busy_timeout =
  2000`, fresh connection per read, closed in `finally`.
- Retry ×3 on busy/locked (`SQLITE_BUSY`) with 100/300 ms backoff, then throw —
  same as Python.
- **Schema tolerance ported**: `PRAGMA table_info(sessions)` column detection
  drives the optional-columns SELECT (old/new DB shapes both work).
- Timestamps: unixepoch REAL seconds → local-time `"YYYY-MM-DD HH:MM"`
  (`_iso` parity). Trend/calendar/day bucketing by **local calendar day in JS**
  (same reason as Python: SQLite `date()` on REAL returns NULL without
  modifier).
- The two documented divergences stay: summary from `sessions` table; per-model
  from `session_model_usage`; neither rounded.

### API routes (App Router route handlers)

- Each `route.ts` exports **only** `GET` → Next answers 405 for other methods
  automatically (parity with `_method_not_allowed`).
- Missing-DB file → `503 {"error": "database file not found: <path>"}`.
- SQL/OS error after retries → last-good payload with `degraded: true` and
  fresh `generated_at` (200), else 503. `FileNotFoundError`-equivalent
  (ENOENT between check and open) → always 503, never degraded.
- `/api/day/[date]`: strict `YYYY-MM-DD` validation → 404 on invalid; per-date
  last-good keyed by date.
- `/api/session/[id]`: 404 `session not found` when absent.
- `/api/antigravity`: `?refresh=1` bypasses the 60 s cache; on subprocess
  failure with a cached payload → cached + `stale: true` + error. The known
  duplicate-definition wart in `dashboard.py` (two `fetch_antigravity_usage`
  defs, second wins) resolves to the second implementation's behavior
  (`timeout=18`, `check=False`, `~/.local/bin/agy` fallback).
- DB path from `USAGE_DB` env (default `~/.hermes/state.db`), expanded with
  `os.homedir()`. No CLI flags in prod; `npm run dev -- -p <port>` covers the
  `--port` flag.

### Frontend

- `app/page.tsx`: one client component shell — sidebar (ported nav with badge
  counts), tab sections, banners (error/degraded), `generatedAt` footer.
- Polling hooks: `usePoll(url, ms)` with the fetch/error/degraded handling
  ported from `load()`.
- Charts: port `monotonePath`, `areaPath`, `niceCeil`, tooltip overlay logic
  into `TrendChart`/`LiveMonitor` as vanilla SVG React components — pixel-equal
  to today, zero chart deps.
- Calendar heatmap: month grids, per-model tooltip, day click → drill-down
  (fetch `/api/day/<date>`), stale-note behavior ported.
- Session detail: fetch `/api/session/<id>` on row click, turn list render.
- All CSS ported from the embedded `<style>` into `globals.css` (same tokens,
  same class names where sensible).

### Tests

- `node --test tests/` (native TS, verified). Route handlers are exercised by
  constructing `Request` objects directly — no server spawn needed.
- Fixture: temp SQLite DB created via `node:sqlite` in each test's setup,
  covering full schema and legacy-schema variants (ports the Python fixtures).
- Parity assertions mirror the 28 Python tests: summary/per-model/trend/
  sessions/calendar/day/observability/session-detail, read-only enforcement
  (write attempt throws), retry/backoff, 503 missing-DB, degraded fallback,
  GET-only 405.
- Gates: `npm test` (node --test) and `npm run build` must pass.

### Migration / cutover

1. Commit current WIP on `main` as pre-conversion checkpoint (ask user first —
   repo has "don't commit unless asked" standing rule).
2. Build the Next.js app in-repo (Python files untouched, still runnable) until
   parity: same endpoints, tests green, visual check against
   `python3 dashboard.py --port 8790` side by side.
3. Cutover commit: `git rm dashboard.py usage_db.py tests/test_*.py`, rewrite
   README (run instructions, API docs, new test commands). History keeps the
   Python era.
4. `.superpowers/` ledger and docs/ plans stay untouched.

## Decisions made by the builder's call (not user-approved)

- Tests ported to `node:test`; Python files retired at cutover (user skipped
  this question; full-rewrite choice implies it, git history preserves them).
- Repo root (not a nested `webapp/`) for the Next.js project.
- Google Fonts via runtime CDN link, not `next/font` (avoids build-time net).
- No ESLint config beyond Next defaults; `next build` is the lint gate.
- Port semantics: `USAGE_DB` env replaces `--db`; `-p` replaces `--port`.

## Builder check (done by orchestrator — delegation backend 403)

Questions a fresh builder would raise, sorted:

**Answered already** (by doc/source):
- Where degraded state lives → `lib/state.ts`, globalThis cache, survives
  across requests in one server process (same as Python `_State`).
- Read-only enforcement → verified on Node 24: `mode=ro` URI blocks writes.
- How to test routes without a server → `Request` objects into route handlers.
- agy subprocess in Next runtime → route handlers run on Node, `child_process`
  is fine.

**Minor (settled by builder, marked below)**:
- The four Python tests that assert HTML *scaffolding strings* in the embedded
  page (`test_index_contains_*`) don't port — they become obsolete with React;
  replaced by component-level tests / manual visual check. The remaining 24
  tests all port.
- Next.js 405 behavior for non-GET on route handlers: pin with a test; if
  Next's default body differs from `{"error": "method not allowed"}`, add a
  catch-all or middleware to match the contract.
- Shared cross-panel state (selectedDate/rangeStart drive trend chart AND
  sessions table AND calendar) → lifted to the `page.tsx` shell, passed down
  as props. That's the React translation of the current module-scope globals.
- `next build` runs type-check; ESLint optional beyond Next defaults.

**Theirs (user)**:
- Commit the uncommitted WIP on `main` as the pre-conversion checkpoint?
  (Nothing gets committed without their say-so; the rewrite commits are
  separate and also gated.)

## Open for the user

- Confirm committing the uncommitted WIP on `main` as the pre-conversion
  checkpoint (nothing is committed without your say-so).
