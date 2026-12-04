# Hermes Token Usage Dashboard — Design (short)

Date: 2026-12-03 · Status: approved (approach picked in conversation)

## Intent & why
The user runs multiple agent models through Hermes (glm-5.3, qwen3.8-bolt, claude-fable-5.2, …)
and wants a live local dashboard that shows **all the models in use** and how many tokens each
is burning, updating as agents run.

## Goals
- One Python file (`dashboard.py`), stdlib only — zero installs.
- Live view: page auto-refreshes every 5 s from the source of truth.
- Per-model aggregates: sessions, input/output/cache/reasoning tokens, total, est. cost, last used.
- Session drill-down table (recent sessions) and a daily token trend (last 14 days) per model.
- Summary header: total tokens, session count, active sessions, est. cost.

## Non-goals / anti-goals
- No writes to any database — strictly read-only.
- No external CDNs, frameworks, or npm — must work offline.
- No auth/multi-user concerns — localhost, single user.

## Constraints
- Data source: `~/.hermes/state.db` (SQLite, WAL) — tables `sessions` and `session_model_usage`.
  Hermes writes this DB concurrently; we must never block or lock it.
- Bind to 127.0.0.1 only. Default port 8787, overridable via `--port`.
- Env quirk: npm has a root-owned cache problem on this machine — irrelevant here (no npm), which
  is exactly why stdlib-only was chosen.

## Approaches considered
1. **Live stdlib Python server (chosen)** — `http.server` + `sqlite3`, auto-refreshing page.
   Always current, dependency-free, ~300 lines. Chosen because the user wants to *track* usage.
2. Static HTML report — frozen snapshot; rejected for the same reason.
3. Next.js app — heavyweight for a single-user local viewer; rejected (also npm quirks).

## The how (decided)
- `GET /` serves one HTML page (embedded template string) with vanilla JS + SVG charts.
- `GET /api/stats` returns one JSON payload: summary, per-model rows, 14-day trend, recent sessions.
- Every DB read opens a fresh connection with `file:...?mode=ro` URI + short busy timeout;
  on `sqlite3.OperationalError` (locked/busy) retry with backoff, else serve last good payload
  flagged `degraded: true`.
- NULL costs/tokens treated as 0; timestamps are unixepoch REAL rendered in local time;
  numbers human-formatted (K/M).
- Empty DB → zeroed UI, never a crash.

## Left to the builder
- Exact SQL for aggregates (guideline: prefer `session_model_usage` for per-model truth,
  `sessions` for session rows/timestamps; document any divergence).
- Chart rendering details (inline SVG bars is enough; no animation required).

## Addendum (2026-12-04, user steering): UI upgrade — live line chart
User feedback after first build: replace the bar ("box") trend chart with a line chart, emphasize
live tracking, improve overall clarity. Decisions:
- Trend becomes a multi-series SVG line chart: one polyline per model (top 5 by total tokens,
  remainder aggregated as "other"), x = last 14 days including today, points dotted, color legend,
  light gridlines, y-axis labels in K/M. Today's partial bucket updates every poll — visible live
  movement.
- Summary cards gain a live delta: "+N tokens since last refresh" (computed client-side between
  polls), plus a pulsing live badge when data is fresh; degraded state keeps its banner.
- Per-model table gains an inline 14-day sparkline per model and a share-of-total bar.
- Sessions table highlights active rows and shows relative times ("3m ago").
- Constraints unchanged: stdlib-only, no CDN, textContent/DOM-only rendering, /api/stats payload
  shape unchanged (models/trend already carry everything needed).

## Addendum 2 (2026-12-04, user steering): moving live graph + calendar drill-down
User saw the line-chart UI and asked for: (a) a graph that MOVES with live usage rather than a
static daily trend, and (b) calendar-based usage with click-a-date drill-down. Decisions:
- LIVE MONITOR section (new, above the 14-day trend): client-side sampler records a snapshot of
  per-model total_tokens every poll; renders a continuously sliding window (last 15 minutes) with
  one line per top model, y = tokens accrued since page load, plus a tokens/min rate per line.
  Lines extend right every poll and the window slides left (page-lifetime data; labeled
  "since page load"). Rationale: the DB has no per-minute token history, so honest minute-
  resolution motion comes from sampling the live totals; no backend invention of fake history.
- CALENDAR HEATMAP (new, below the trend): last 6 months as month grids (GitHub-style), color
  intensity = that day's total tokens (from sessions + session_model_usage). Clicking a date
  opens a day detail panel: per-model token breakdown + that day's sessions.
- Backend additions (real, tested): usage_db.calendar(months=6) -> [{date, model, total_tokens}]
  and usage_db.day(date_iso) -> {models: [...], sessions: [...]}; dashboard.py serves
  GET /api/calendar and GET /api/day/YYYY-MM-DD as JSON, same error contract (503 missing DB,
  degraded on busy). /api/stats payload unchanged.
- Constraints unchanged: stdlib-only, offline page, textContent/DOM-only rendering, read-only DB.
