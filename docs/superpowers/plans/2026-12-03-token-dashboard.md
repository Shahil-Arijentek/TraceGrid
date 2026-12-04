# Hermes Token Usage Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A live, dependency-free local web dashboard showing every model's token usage across all Hermes agent sessions.

**Architecture:** Single Python stdlib server (`dashboard.py`) serving one HTML page plus a `/api/stats` JSON endpoint, backed by a read-only query layer (`usage_db.py`) over `~/.hermes/state.db` (tables `sessions`, `session_model_usage`). Page polls the API every 5 s and renders tables + inline SVG charts with vanilla JS.

**Tech Stack:** Python 3 standard library only (`http.server`, `sqlite3`, `argparse`, `json`, `unittest`). No external packages, no npm, no CDNs.

**Spec:** `docs/superpowers/specs/2026-12-03-token-dashboard-design.md`

## Global Constraints

- Read-only DB access: every connection uses URI `file:<path>?mode=ro` with `busy_timeout <= 2000` ms; the code must never write to the DB.
- Bind to `127.0.0.1` only; default port `8787`, overridable `--port`; DB path overridable `--db` (default `~/.hermes/state.db`, expanded).
- NULL token/cost values are read as 0 (`COALESCE` or Python `or 0`); timestamps are unixepoch REAL rendered as local time.
- Zero installs: `python3 -m unittest` is the test runner; no pytest, no pip.
- No `# type: ignore`, no broad `except:` swallows; failures surface as a `degraded`/error JSON field, not a stack trace to the browser.
- HTML rendering is client-side via `textContent` / DOM APIs (no `innerHTML` with model/session strings) so odd names can't inject markup.

## Review Focus

1. DB busy/locked while Hermes writes → retry with backoff, then serve last good payload with `degraded: true`; never an unhandled 500.
2. Zero-token sessions (several models show 0) → row still appears with 0s / "—", never dropped or rendered `NaN`/`undefined`.
3. NULL `estimated_cost_usd` → shown as `$0.00` or "—", no crash.
4. DB file missing/unreadable → HTTP 503 JSON `{"error": ...}`, clean log line, server stays up.
5. Long/odd model & display names (unicode) → escaped-safe rendering and no layout blowout (CSS `text-overflow: ellipsis` on name cells).

---

### Task 1: Read-only query layer `usage_db.py`

**Files:**
- Create: `usage_db.py`
- Test: `tests/test_usage_db.py`
- Create repo first: `git init` in `/Users/shahil/Desktop/Usage` (plus `.gitignore` with `__pycache__/`, `*.pyc`)

**Interfaces:**
- Consumes: SQLite schema of `~/.hermes/state.db` (below).
- Produces:
  - `fmt_tokens(n) -> str` — `1234`→`1.2K`, `22649423`→`22.6M`, `0`→`0`.
  - `class UsageDB` with `__init__(self, path: str)`; `summary() -> dict` (keys `total_tokens, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, sessions, active_sessions, estimated_cost_usd`); `per_model() -> list[dict]` (keys `model, sessions, api_calls, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, total_tokens, estimated_cost_usd, last_seen_iso`), sorted `total_tokens` desc; `trend(days=14) -> list[dict]` (keys `date, model, total_tokens`); `recent_sessions(limit=50) -> list[dict]` (keys `id, source, model, display_name, input_tokens, output_tokens, total_tokens, estimated_cost_usd, started_at_iso, ended_at_iso, active`).
  - Reading methods open a fresh ro connection per call; on `sqlite3.OperationalError` retry up to 3 times (0.1/0.3 s backoff), then raise.

Schema the queries rely on (verified live):
`sessions(id TEXT PK, source, display_name, model, started_at REAL, ended_at REAL, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_cost_usd)` and
`session_model_usage(session_id REFERENCES sessions, model, api_call_count, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_cost_usd, first_seen REAL, last_seen REAL)`.

- [ ] **Step 1: Write failing tests** — fixture helper builds a temp DB with the two tables (subset of columns above), inserts: a session with 25101 in / 2219 out; a NULL-cost zero-token session; two rows in `session_model_usage` for different models (one model used by 2 sessions); a still-open session (`ended_at NULL`). Assert `summary()` totals, `per_model()` grouping/order/zero-row presence, `recent_sessions()` `active` flag, `fmt_tokens` cases, and that a write attempt on a UsageDB-opened connection raises (ro proof). Also a test that 3 consecutive `OperationalError`s from a monkeypatched connect propagate after retries.
- [ ] **Step 2: Run** `python3 -m unittest discover -s tests -v` → FAIL (module missing).
- [ ] **Step 3: Implement `usage_db.py`** — per Global Constraints; per-model truth from `session_model_usage` (sessions counted via `COUNT(DISTINCT session_id)`), trend bucketed by `date(s.started_at)` joined on session_id, timestamps via `datetime.fromtimestamp(...).isoformat(sep=' ', timespec='minutes')` local time.
- [ ] **Step 4: Run tests** → all PASS.
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: read-only usage query layer over hermes state.db"`

### Task 2: HTTP server + dashboard page `dashboard.py`

**Files:**
- Create: `dashboard.py`
- Test: `tests/test_dashboard.py`

**Interfaces:**
- Consumes: `UsageDB`, `fmt_tokens` from `usage_db`.
- Produces: `build_payload(db: UsageDB) -> dict` (keys `summary, models, trend, sessions, generated_at, degraded`); `main(argv=None)` (argparse `--port` default 8787, `--db` default `~/.hermes/state.db`); serves `GET /` (HTML) and `GET /api/stats` (JSON); anything else → 404.

- [ ] **Step 1: Write failing tests** — start server thread on ephemeral port with fixture DB: `GET /api/stats` returns 200 JSON with all top-level keys and degraded==False; unknown path → 404; monkeypatched UsageDB raising FileNotFoundError → 503 with `error` key. Assert HTML at `/` contains `/api/stats` and no template placeholders.
- [ ] **Step 2: Run** `python3 -m unittest discover -s tests -v` → new tests FAIL.
- [ ] **Step 3: Implement** — `ThreadingHTTPServer` bound to 127.0.0.1; embedded HTML template string (dark theme, CSS vars-agnostic plain styles); JS: `fetch('/api/stats')` every 5 s, render summary cards, per-model table (name cell ellipsized), 14-day SVG stacked bar trend, recent-sessions table; all dynamic strings via `textContent`. Missing DB → 503 JSON; query error after retries → last good payload + `degraded: true` (or 503 if none yet).
- [ ] **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: live token usage dashboard server"`

### Task 3: README + end-to-end verification

**Files:**
- Create: `README.md`

**Interfaces:**
- Consumes: working `dashboard.py`.
- Produces: usage docs (run command, flags, port, data source, refresh behavior, troubleshooting for locked/missing DB).

- [ ] **Step 1: Write README** — what it shows, how to run (`python3 dashboard.py`, `--port`, `--db`), where data comes from, that it's read-only.
- [ ] **Step 2: Verify end-to-end against the real DB** — start `python3 dashboard.py --port 8790` in background, `curl -sf http://127.0.0.1:8790/api/stats | python3 -m json.tool | head -40` shows real models (glm-5.3 etc.), `curl -sf http://127.0.0.1:8790/ | head -5` returns HTML; stop server. Include outputs in report.
- [ ] **Step 3: Run full test suite once more** → PASS.
- [ ] **Step 4: Commit** `git add -A && git commit -m "docs: dashboard readme and e2e verification"`

### Task 4: UI upgrade — live line chart + clarity pass (user steering 2026-12-04)

**Files:**
- Modify: `dashboard.py` (embedded HTML/CSS/JS only — no Python handler/query changes)
- Modify: `tests/test_dashboard.py` (add HTML-scaffolding assertions)

**Interfaces:**
- Consumes: unchanged `/api/stats` payload (summary, models, trend, sessions, generated_at, degraded).
- Produces: same endpoints, same payload; new client-side rendering only.

- [ ] **Step 1: Write failing test** — HTML at `/` contains line-chart scaffolding (`id="linechart"`), legend container, live-delta element (`id="liveDelta"`), and per-model sparkline class; no `{{`/`%s` placeholders still holds.
- [ ] **Step 2: Run** `python3 -m unittest discover -s tests -v` → new test FAILS.
- [ ] **Step 3: Implement** per spec addendum: SVG multi-line trend (top-5 models + "other", 14 days incl. today, dots, legend, gridlines, K/M y-labels); summary-card live deltas between polls + fresh-data badge; per-model sparkline + share bar; sessions table active-row highlight + relative times; overall typography/spacing polish. All dynamic strings still via textContent/DOM; no external assets.
- [ ] **Step 4: Run full suite** → PASS (28+).
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: line-chart trend with live deltas and clarity pass"`

### Task 5: Moving live graph + calendar drill-down (user steering 2026-12-04 #2)

**Files:**
- Modify: `usage_db.py` (add `calendar(months=6)`, `day(date_iso)`)
- Modify: `dashboard.py` (two new GET endpoints; live-monitor + calendar UI)
- Modify: `tests/test_usage_db.py`, `tests/test_dashboard.py` (new tests)

**Interfaces:**
- Produces: `UsageDB.calendar(months=6) -> list[dict]` (keys: date 'YYYY-MM-DD' local, model, total_tokens); `UsageDB.day(date_iso) -> dict` (keys: models [same shape as per_model rows but filtered to that local date], sessions [same shape as recent_sessions rows, filtered]); HTTP GET /api/calendar -> {"calendar": [...]}; GET /api/day/YYYY-MM-DD -> day dict; 404 on malformed date; existing endpoints/payload unchanged.

- [ ] **Step 1: Failing tests** — usage_db: calendar returns only dates >= cutoff, grouped per model per local date; day('YYYY-MM-DD') filters models+sessions to that date; malformed date raises ValueError. dashboard: /api/calendar 200 with key; /api/day/<valid fixture date> 200 with models+sessions; /api/day/not-a-date 404; HTML contains live-monitor scaffolding (id="livemonitor") and calendar scaffolding (id="calendar").
- [ ] **Step 2: Run suite → new tests FAIL.**
- [ ] **Step 3: Implement** — usage_db methods (same ro-connection/retry contract); dashboard endpoints reusing the isfile pre-check + degraded pattern; UI per spec Addendum 2 (sliding 15-min live monitor sampled client-side from /api/stats polls; 6-month calendar heatmap; click-date detail panel; textContent-only).
- [ ] **Step 4: Full suite PASS (35+).**
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: live usage monitor + calendar heatmap with day drill-down"`
