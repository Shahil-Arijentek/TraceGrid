"""Read-only query layer over the Hermes agent state.db.

Every public reading method opens a fresh read-only connection per call
(`file:<path>?mode=ro`, busy_timeout=2000 ms) and never writes to the DB.
On sqlite3.OperationalError the call is retried up to 3 times with backoff
(0.1 s / 0.3 s), then the error propagates.
"""
import os
import sqlite3
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import quote

BUSY_TIMEOUT_MS = 2000
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (0.1, 0.3)  # before attempt 2 and attempt 3


def fmt_tokens(n):
    """1234 -> '1.2K', 22649423 -> '22.6M', 0 -> '0'."""
    if n is None:
        n = 0
    n = float(n)
    if abs(n) < 1000:
        return str(int(n))

    def _fmt(value, divisor, suffix):
        return f"{value / divisor:.1f}{suffix}"

    if abs(n) < 1_000_000:
        return _fmt(n, 1_000, "K")
    if abs(n) < 1_000_000_000:
        return _fmt(n, 1_000_000, "M")
    return _fmt(n, 1_000_000_000, "B")


def _iso(ts):
    if ts is None:
        return None
    return datetime.fromtimestamp(ts).isoformat(sep=" ", timespec="minutes")


class UsageDB:
    def __init__(self, path):
        self.path = os.path.expanduser(path)

    def _connect(self):
        conn = sqlite3.connect(f"file:{quote(self.path, safe='/')}?mode=ro", uri=True)
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        return conn

    def _read(self, fn):
        for attempt in range(MAX_ATTEMPTS):
            try:
                conn = self._connect()
                try:
                    return fn(conn)
                finally:
                    conn.close()
            except sqlite3.OperationalError:
                if attempt == MAX_ATTEMPTS - 1:
                    raise
                time.sleep(BACKOFF_SECONDS[attempt])
        raise RuntimeError("unreachable: retry loop exhausted")

    # -- public read methods -------------------------------------------------

    def summary(self):
        def query(conn):
            row = conn.execute("""
                SELECT
                    COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(output_tokens), 0),
                    COALESCE(SUM(cache_read_tokens), 0),
                    COALESCE(SUM(cache_write_tokens), 0),
                    COALESCE(SUM(estimated_cost_usd), 0),
                    COUNT(*),
                    COUNT(*) FILTER (WHERE ended_at IS NULL)
                FROM sessions
            """).fetchone()
            input_tokens, output_tokens, cache_read, cache_write, cost, sessions, active = row
            return {
                "total_tokens": input_tokens + output_tokens,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_read_tokens": cache_read,
                "cache_write_tokens": cache_write,
                "sessions": sessions,
                "active_sessions": active,
                "estimated_cost_usd": cost,
            }

        return self._read(query)

    def per_model(self):
        def query(conn):
            rows = conn.execute("""
                SELECT
                    model,
                    COUNT(DISTINCT session_id),
                    COALESCE(SUM(api_call_count), 0),
                    COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(output_tokens), 0),
                    COALESCE(SUM(cache_read_tokens), 0),
                    COALESCE(SUM(cache_write_tokens), 0),
                    COALESCE(SUM(reasoning_tokens), 0),
                    COALESCE(SUM(estimated_cost_usd), 0),
                    MAX(last_seen)
                FROM session_model_usage
                GROUP BY model
            """).fetchall()
            out = []
            for model, sessions, api_calls, input_tokens, output_tokens, \
                    cache_read, cache_write, reasoning, cost, last_seen in rows:
                total = input_tokens + output_tokens
                out.append({
                    "model": model,
                    "sessions": sessions,
                    "api_calls": api_calls,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "cache_read_tokens": cache_read,
                    "cache_write_tokens": cache_write,
                    "reasoning_tokens": reasoning,
                    "total_tokens": total,
                    "estimated_cost_usd": cost,
                    "last_seen_iso": _iso(last_seen),
                })
            out.sort(key=lambda r: r["total_tokens"], reverse=True)
            return out

        return self._read(query)

    def trend(self, days=14):
        cutoff = time.time() - days * 86400.0

        def query(conn):
            rows = conn.execute("""
                SELECT s.started_at, m.model,
                       COALESCE(SUM(m.input_tokens + m.output_tokens), 0) AS total
                FROM sessions s
                JOIN session_model_usage m ON m.session_id = s.id
                GROUP BY s.id, m.model
            """).fetchall()
            buckets = {}
            for started_at, model, total in rows:
                if started_at is None or started_at < cutoff:
                    continue
                # unixepoch REAL, local time (matches _iso rendering)
                day = datetime.fromtimestamp(started_at).date().isoformat()
                key = (day, model)
                buckets[key] = buckets.get(key, 0) + total
            return [{"date": day, "model": model, "total_tokens": total}
                    for (day, model), total in sorted(buckets.items())]

        return self._read(query)

    def recent_sessions(self, limit=50):
        def query(conn):
            rows = conn.execute("""
                SELECT
                    id, source, model, display_name,
                    COALESCE(input_tokens, 0),
                    COALESCE(output_tokens, 0),
                    COALESCE(estimated_cost_usd, 0),
                    started_at, ended_at
                FROM sessions
                ORDER BY started_at DESC
                LIMIT ?
            """, (limit,)).fetchall()
            out = []
            for (id_, source, model, display_name, input_tokens, output_tokens,
                 cost, started_at, ended_at) in rows:
                out.append({
                    "id": id_,
                    "source": source,
                    "model": model,
                    "display_name": display_name,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": input_tokens + output_tokens,
                    "estimated_cost_usd": cost,
                    "started_at_iso": _iso(started_at),
                    "ended_at_iso": _iso(ended_at),
                    "active": ended_at is None,
                })
            return out

        return self._read(query)

    def calendar(self, months=6) -> List[Dict[str, Any]]:
        """Per-model, per-local-date token totals for the last `months` months."""
        cutoff = time.time() - months * 30.4375 * 86400.0

        def query(conn):
            rows = conn.execute("""
                SELECT s.started_at, m.model,
                       COALESCE(SUM(m.input_tokens + m.output_tokens), 0) AS total
                FROM sessions s
                JOIN session_model_usage m ON m.session_id = s.id
                GROUP BY s.id, m.model
            """).fetchall()
            buckets = {}
            for started_at, model, total in rows:
                if started_at is None or started_at < cutoff:
                    continue
                day = datetime.fromtimestamp(started_at).date().isoformat()
                key = (day, model)
                buckets[key] = buckets.get(key, 0) + total
            return [{"date": day, "model": model, "total_tokens": total}
                    for (day, model), total in sorted(buckets.items())]

        return self._read(query)

    def day(self, date_iso) -> Dict[str, Any]:
        """Models + sessions filtered to one local date ('YYYY-MM-DD')."""
        try:
            parsed = datetime.strptime(date_iso, "%Y-%m-%d")
        except (ValueError, TypeError):
            raise ValueError(f"invalid date: {date_iso!r}")
        if parsed.date().isoformat() != date_iso:
            raise ValueError(f"invalid date: {date_iso!r}")
        target_date = parsed.date()

        def query(conn):
            sess_rows = conn.execute("""
                SELECT id, source, model, display_name,
                       COALESCE(input_tokens, 0), COALESCE(output_tokens, 0),
                       COALESCE(estimated_cost_usd, 0), started_at, ended_at
                FROM sessions
                ORDER BY started_at DESC
            """).fetchall()
            sessions = []
            for (id_, source, model, display_name, input_tokens, output_tokens,
                 cost, started_at, ended_at) in sess_rows:
                if started_at is None:
                    continue
                if datetime.fromtimestamp(started_at).date() != target_date:
                    continue
                sessions.append({
                    "id": id_,
                    "source": source,
                    "model": model,
                    "display_name": display_name,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": input_tokens + output_tokens,
                    "estimated_cost_usd": cost,
                    "started_at_iso": _iso(started_at),
                    "ended_at_iso": _iso(ended_at),
                    "active": ended_at is None,
                })

            mu_rows = conn.execute("""
                SELECT s.started_at, m.model, m.session_id,
                       COALESCE(m.api_call_count, 0), COALESCE(m.input_tokens, 0),
                       COALESCE(m.output_tokens, 0), COALESCE(m.cache_read_tokens, 0),
                       COALESCE(m.cache_write_tokens, 0), COALESCE(m.reasoning_tokens, 0),
                       COALESCE(m.estimated_cost_usd, 0), m.last_seen
                FROM sessions s
                JOIN session_model_usage m ON m.session_id = s.id
            """).fetchall()
            agg = {}
            for started_at, model, session_id, api_calls, in_tok, out_tok, \
                    cache_r, cache_w, reasoning, cost, last_seen in mu_rows:
                if started_at is None:
                    continue
                if datetime.fromtimestamp(started_at).date() != target_date:
                    continue
                a = agg.get(model)
                if a is None:
                    a = {"model": model, "sessions": set(), "api_calls": 0,
                         "input_tokens": 0, "output_tokens": 0,
                         "cache_read_tokens": 0, "cache_write_tokens": 0,
                         "reasoning_tokens": 0, "estimated_cost_usd": 0.0,
                         "last_seen": None}
                    agg[model] = a
                a["sessions"].add(session_id)
                a["api_calls"] += api_calls
                a["input_tokens"] += in_tok
                a["output_tokens"] += out_tok
                a["cache_read_tokens"] += cache_r
                a["cache_write_tokens"] += cache_w
                a["reasoning_tokens"] += reasoning
                a["estimated_cost_usd"] += cost
                if last_seen is not None and (a["last_seen"] is None or last_seen > a["last_seen"]):
                    a["last_seen"] = last_seen

            models = []
            for a in agg.values():
                total = a["input_tokens"] + a["output_tokens"]
                models.append({
                    "model": a["model"],
                    "sessions": len(a["sessions"]),
                    "api_calls": a["api_calls"],
                    "input_tokens": a["input_tokens"],
                    "output_tokens": a["output_tokens"],
                    "cache_read_tokens": a["cache_read_tokens"],
                    "cache_write_tokens": a["cache_write_tokens"],
                    "reasoning_tokens": a["reasoning_tokens"],
                    "total_tokens": total,
                    "estimated_cost_usd": a["estimated_cost_usd"],
                    "last_seen_iso": _iso(a["last_seen"]),
                })
            models.sort(key=lambda r: r["total_tokens"], reverse=True)
            return {"models": models, "sessions": sessions}

        return self._read(query)
