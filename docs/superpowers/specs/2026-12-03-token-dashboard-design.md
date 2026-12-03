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
