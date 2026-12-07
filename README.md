# Hermes Token Usage Dashboard

A live, read-only local web dashboard for the Hermes agent's token usage.
It shows every model in use, how many tokens each is burning, and a recent
per-model trend — refreshing automatically.

Single user, localhost only. Next.js 16 (App Router) with React 19 client
components; Node's built-in `node:sqlite` module for read-only DB access.
No native dependencies, no external services.

## What it shows

- **Summary cards** — total tokens, input/output split, cache read/write,
  session count, active sessions, estimated cost.
- **Per-model table** — sessions, API calls, input/output tokens, total
  tokens, estimated cost, last-seen timestamp. Cache read/write and
  reasoning tokens are included in the JSON API response but are not
  rendered as table columns.
- **14-day trend** — stacked daily token bars per model (local-time days),
  with hover tooltips and click-to-select-day.
- **Calendar heatmap** — 12-month month-grid with per-day usage dots,
  range selection, and locale support (en-US, ar-SA, he-IL).
- **Tool & file observability** — top tools bar chart, health alerts,
  hotspot files, 14d cache hit + reasoning tokens.
- **Session inspector drawer** — session meta, context growth sparkline,
  spawned subagents, turn-by-turn trace with role/tool chips.
- **Recent sessions** — last 50 sessions with tokens, cost, start/end, and a
  live "● live" marker for sessions that are still open.

## Run it

```sh
npm install
npm run dev
```

Then open http://127.0.0.1:8787/ in a browser.

### Environment variables

| Variable   | Default              | Meaning                                  |
|------------|----------------------|------------------------------------------|
| `USAGE_DB` | `~/.hermes/state.db` | Path to the Hermes state database        |

Examples:

```sh
USAGE_DB=/path/to/state.db npm run dev
```

## Data source

All numbers come from the Hermes SQLite database (`~/.hermes/state.db` by
default), specifically two tables:

- **`sessions`** — one row per agent session. `summary()` totals, the
  session count/active sessions, and the recent-sessions table are sourced
  from here.
- **`session_model_usage`** — one row per (session, model) pair. The
  per-model table (tokens, API calls, cost, last seen) is sourced from
  here. The trend buckets are also sourced from here (token sums joined
  with **`sessions`** via `session_id` to get `started_at` for the date
  bucket).

> **Why summary totals differ from the per-model table:** the two tables
> were deliberately kept separate. `summary()` sums the session-level
> `sessions` rows (input/output/cache/cost), which is the session-level
> aggregate. Per-model rows come from the finer-grained
> `session_model_usage` breakdown, which is the per-model truth. The two
> are not expected to add up to the same number and neither is rounded in
> favour of the other; both are documented as-is.

## Read-only guarantee

The dashboard never writes to the database. Every read opens a fresh
connection with `file:<path>?mode=ro` (SQL `mode=ro`) and a 2-second busy
timeout. Hermes may be writing to the DB concurrently; the dashboard must
never block or lock it. On locked/busy errors, the query is retried up to
3 times with short backoff, then the server falls back to the last good
payload (flagged `degraded: true`) or, if no payload has ever succeeded,
returns 503.

All `/api/*` routes are GET-only. Anything else (POST, PUT, DELETE, …)
returns 405 with `{"error":"method not allowed"}` and an `Allow: GET`
header.

## Refresh behavior

The page auto-refreshes every 5 seconds: it re-fetches `/api/stats` and
re-renders. The header shows the last-updated timestamp. If a subsequent
fetch fails, the error banner is shown; if the server returns a degraded
payload (stale data with `degraded: true`), a warning banner is shown and
the last good numbers remain visible.

## API

| Route | Response |
|-------|----------|
| `GET /api/stats` | `{summary, models, trend, sessions, generated_at, degraded}` |
| `GET /api/calendar` | `{calendar, degraded}` — 6 months of per-day-per-model token sums |
| `GET /api/day/<date>` | `{models, sessions, degraded}` — strict `YYYY-MM-DD`, 404 on invalid date |
| `GET /api/observability` | top tools, hotspot files, alerts, cache hit %, reasoning tokens — **no degraded fallback** (503 on error) |
| `GET /api/session/<id>` | `{session, children, turns}` or 404 `session not found: <id>` |
| `GET /api/antigravity` | quota groups from `agy usage --json`; `?refresh=1` bypasses the 60s cache; stale branch on fetch failure |

### Timestamps and timezones

All timestamps in the DB are unixepoch REAL (seconds since epoch). They
are rendered in the server's local timezone.

### Trend bucketing

The trend is bucketed by local calendar day (JS `Date` local getters), not
via SQL `date()`. SQLite's `date()` on a `REAL` unixepoch value returns
NULL without an explicit `unixepoch` modifier, so the bucketing happens
in application code. Each bucket is one `(date, model)` pair; the frontend
stacks them per day.

## Troubleshooting

### Database file not found

`/api/stats` returns **503 JSON**:

```json
{"error": "database file not found: /Users/shahil/.hermes/state.db"}
```

Check the `USAGE_DB` path and that the file exists. The `/` page will show the
error banner with the same message.

### Locked / busy database

If another process holds the DB and the dashboard cannot read it (after
retries), and a previous good payload exists in memory, the server
returns the **last good payload with `degraded: true`** and a fresh
`generated_at` timestamp — the UI shows a yellow "Showing last good data"
banner while keeping the numbers visible. If no payload has ever succeeded
(cold start), the server returns **503 JSON** with the error message.

This is expected transient behavior, not a crash. If you see it
persistently, re-check whether Hermes is running or the DB is being
used by another tool.

### Empty database

A fresh/empty DB renders zeroed summary cards and an "No model usage
recorded yet" / "No trend data" / "No sessions recorded yet" table state.
Never a crash.

### Errors other than missing DB

Any other SQL/OS error that survives retries behaves like the locked-DB
path: degraded 200 if a last-good payload exists, otherwise 503.

Note: a missing-file error from the read path still returns **503** even
if a last-good payload exists — it is never degraded.

## Tests

```sh
npm test
```

73 tests cover the query layer (summary/per-model/trend/sessions,
read-only enforcement, retry/backoff), HTTP routes (503 missing-DB path,
degraded fallback, 404 invalid date, 405 method not allowed), agy quota
fetch (60s TTL, stale branch, error folding), and client format helpers.

## Notes

- The dashboard binds to `127.0.0.1` only — it is not exposed to the
  network.
- All numbers are estimated where cost data may be missing (cost fields
  are 0 in current deployments); the dashboard does not invent costs.
- README documents the two adjudicated divergences between the plan and
  the shipped behavior:
  1. Summary totals come from the `sessions` table; per-model rows come
     from `session_model_usage`.
  2. Trend days are bucketed in application code (local timezone) rather
     than SQL `date()`, because SQLite's `date()` on unixepoch REAL
     returns NULL without a modifier.
