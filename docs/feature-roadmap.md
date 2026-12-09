# Usage Dashboard — Feature Roadmap (parked, not scheduled)

Status: ideas only. Nothing here is approved or planned. Pick a slice and run it
through brainstorming → design doc → plan before building.

Grounded in a recon of `~/.hermes/state.db` on 2026-12-09 (tables, row counts and
columns below are real; re-verify before relying on counts).

## Data sources available but unused by the dashboard today

| Source | Size (2026-12-09) | Currently used? |
|---|---|---|
| `messages` (+ `messages_fts` FTS5 trigram index) | 5,825 rows | preview only (160 chars) |
| `messages.display_kind` = `failed_turn` | 9 rows | no |
| `sessions.end_reason` = `startup_orphan_reap` / `ws_orphan_reap` | 17 (4.68M tok) / 5 (1.23M tok) | no |
| `sessions.git_repo_root` | Usage 27, Arijentek-Frontend 8 | no |
| `sessions.source` | subagent 48, local 18, gui 6, oneshot 6, cli 3 | table column only |
| `sessions.pinned` / `archived` / `handoff_state` / `model_config` / `origin_json` | sparse | no |
| `session_admissions` (intent queue/steer/redirect) | 151 rows | no |
| `async_delegations` (delivery_state, result_json) | 37 rows | root's dispatches only |
| `resumable_subagents` (expires_at) | 36 rows | no |
| `system_prompts` (by hash) | 51 rows | no |
| `gateway_heartbeats` | 19 rows | no |
| `~/.hermes/skills/.usage.json` (use_count, patch_count, state) | 34 skills | no |
| `~/.hermes/cron/` (executions.db, ticker_heartbeat) | present | no |
| `~/.hermes/logs/agent.log` | 25,758 lines | no |
| `~/.hermes/memories/MEMORY.md` size | ~99% of budget | no |

## A. Money & efficiency

1. Cost forecasting — project month-end spend from the daily trend; budget line.
2. Model comparison — per model: cost / 1K tokens, cache hit %, avg duration, reasoning share.
3. Cost attribution per root task — roll children's cost onto the parent.
4. Cache health — stable prompt + low cache_read = wasted spend.
5. Reasoning-token share per model.
6. Budget alerts — threshold vs daily burn (needs a delivery channel).

## B. Deep inspection (`messages`)

7. Full transcripts in the session drawer with expandable tool-call cards.
8. Full-text search across sessions via the existing `messages_fts` index.
9. Tool-call analytics — calls, error rate, token cost per tool.
10. Reasoning viewer — expand a turn to see `reasoning_content`.
11. Failed-turn forensics — `display_kind = 'failed_turn'` with surrounding context.
12. Orphan / wasted-work detector — tokens lost to `*_orphan_reap` sessions.
13. Steer / queue timeline from `session_admissions`.
14. Compression events — `compacted` flag, `compression_ineffective_count`.

## C. Orchestration (extends the live-first view shipped 2026-12-09)

15. Live token ticker over SSE instead of 4 s polling.
16. Dispatch Gantt — per-subagent bars on a time axis.
17. Multi-level trees when `max_spawn_depth > 1` (grand-children column).
18. Route efficiency ledger — per `task_route`: success rate, avg tokens, avg duration.
19. Resumable-subagents panel with expiry countdown.
20. Async delegation tracker incl. `delivery_state` retries.

## D. Organization

21. Project / repo view grouped by `git_repo_root`.
22. Source breakdown (subagent / local / gui / oneshot / cli).
23. Profile switcher (`~/.hermes/profiles/*/state.db`) — none exist yet; build when needed.
24. Pinned / archived filters.
25. Handoff-state indicator (CLI ↔ gateway).

## E. Skills & memory

26. Skill usage leaderboard from `.usage.json`.
27. Skill patch history (`patch_count`, `last_patched_at`).
28. Memory budget gauge (MEMORY.md / USER.md size vs limit).
29. System-prompt inspector — which prompt hashes ran and their token size.

## F. Ops & health

30. Gateway heartbeat / uptime.
31. Cron job monitor (runs, failures, missed ticks).
32. Agent log tail, filterable.
33. Session leak detector — `ended_at IS NULL` older than N hours.
34. Anomaly detection — z-score on daily tokens.

## G. Output & integration

35. Weekly digest (cron → Telegram / email).
36. PNG / HTML snapshot of the DAG.
37. "Copy `hermes --resume <id>`" button (read-only, safe).
38. CSV / JSON export for any panel (only sessions export today).
39. Deep links: `?session=<id>` / `?date=…`.
40. Comparison mode: two date ranges side by side.

## Suggested order when this is picked back up

1. Orphan / wasted-work detector (#12) — ~6M tokens already lost; cheap SQL.
2. Model comparison + cost forecasting (#2, #1).
3. Transcripts + FTS search (#7, #8).
4. Skill leaderboard + memory gauge (#26, #28).
