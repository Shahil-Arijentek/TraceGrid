"""Read-only query layer over the Hermes agent state.db.

Every public reading method opens a fresh read-only connection per call
(`file:<path>?mode=ro`, busy_timeout=2000 ms) and never writes to the DB.
On sqlite3.OperationalError the call is retried up to 3 times with backoff
(0.1 s / 0.3 s), then the error propagates.
"""
import json
import os
import re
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


_OPTIONAL_SESSION_COLS = (
    "parent_session_id", "title", "cwd", "git_branch",
    "message_count", "tool_call_count", "api_call_count",
    "cache_read_tokens", "cache_write_tokens", "reasoning_tokens",
    "last_activity_at", "last_activity_description",
    "rewind_count", "compression_ineffective_count", "end_reason", "tool_names",
)
_FILE_PATH_RE = re.compile(r'(?:/[A-Za-z0-9._-]+){2,}')


def _table_exists(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _table_columns(conn, name: str) -> set:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({name})").fetchall()}


def _session_health(item: Dict[str, Any]) -> str:
    if (item.get("rewind_count") or 0) > 0 or (item.get("compression_ineffective_count") or 0) > 0:
        return "retry"
    calls = item.get("api_call_count") or 0
    out_tok = item.get("output_tokens") or 0
    if calls >= 15 and out_tok < calls * 80:
        return "loop"
    if calls >= 30:
        return "heavy"
    return "ok"


def _query_sessions(conn, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    cols = _table_columns(conn, "sessions")
    base = [
        "id", "source", "model", "display_name",
        "COALESCE(input_tokens, 0)", "COALESCE(output_tokens, 0)",
        "COALESCE(estimated_cost_usd, 0)", "started_at", "ended_at",
    ]
    opt_present = [c for c in _OPTIONAL_SESSION_COLS if c in cols]
    select_sql = ", ".join(base + opt_present)
    sql = f"SELECT {select_sql} FROM sessions ORDER BY started_at DESC"
    params: tuple = ()
    if limit is not None:
        sql += " LIMIT ?"
        params = (limit,)
    rows = conn.execute(sql, params).fetchall()
    out = []
    for row in rows:
        id_, source, model, display_name, in_tok, out_tok, cost, started_at, ended_at = row[:9]
        extra = dict(zip(opt_present, row[9:]))
        cache_r = int(extra.get("cache_read_tokens") or 0)
        denom = in_tok + cache_r
        cache_hit = round((cache_r / denom) * 100, 1) if denom > 0 and cache_r > 0 else 0.0
        dur_s = None
        if started_at is not None:
            end_ts = ended_at if ended_at is not None else time.time()
            dur_s = max(0, int(end_ts - started_at))
        item: Dict[str, Any] = {
            "id": id_,
            "source": source,
            "model": model,
            "display_name": display_name,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "total_tokens": in_tok + out_tok,
            "estimated_cost_usd": cost,
            "started_at_iso": _iso(started_at),
            "ended_at_iso": _iso(ended_at),
            "started_at_ts": started_at,
            "duration_sec": dur_s,
            "active": ended_at is None,
            "started_at": started_at,
            "parent_session_id": extra.get("parent_session_id"),
            "title": extra.get("title"),
            "cwd": extra.get("cwd"),
            "git_branch": extra.get("git_branch"),
            "message_count": int(extra.get("message_count") or 0),
            "tool_call_count": int(extra.get("tool_call_count") or 0),
            "api_call_count": int(extra.get("api_call_count") or 0),
            "cache_read_tokens": cache_r,
            "cache_write_tokens": int(extra.get("cache_write_tokens") or 0),
            "reasoning_tokens": int(extra.get("reasoning_tokens") or 0),
            "cache_hit_pct": cache_hit,
            "last_activity_at_iso": _iso(extra.get("last_activity_at")),
            "last_activity_description": extra.get("last_activity_description"),
            "rewind_count": int(extra.get("rewind_count") or 0),
            "compression_ineffective_count": int(extra.get("compression_ineffective_count") or 0),
            "end_reason": extra.get("end_reason"),
            "tool_names": extra.get("tool_names"),
        }
        item["health"] = _session_health(item)
        out.append(item)
    return out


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
            rows = _query_sessions(conn, limit=limit)
            for r in rows:
                r.pop("started_at", None)
            return rows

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
            all_sess = _query_sessions(conn)
            sessions = []
            for s in all_sess:
                ts = s.pop("started_at", None)
                if ts is None:
                    continue
                if datetime.fromtimestamp(ts).date() != target_date:
                    continue
                sessions.append(s)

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

    def observability(self, days=14) -> Dict[str, Any]:
        """Agent observability: top tools, hotspot files, health alerts, cache & context stats."""
        cutoff = time.time() - days * 86400.0

        def query(conn):
            sessions = _query_sessions(conn, limit=300)
            recent = [s for s in sessions if (s.get("started_at") or 0) >= cutoff]
            for s in recent:
                s.pop("started_at", None)

            alerts = [
                {
                    "id": s["id"],
                    "model": s["model"],
                    "source": s["source"],
                    "health": s["health"],
                    "api_call_count": s["api_call_count"],
                    "tool_call_count": s["tool_call_count"],
                    "rewind_count": s["rewind_count"],
                    "compression_ineffective_count": s["compression_ineffective_count"],
                    "total_tokens": s["total_tokens"],
                }
                for s in recent if s.get("health") != "ok"
            ][:10]

            tool_counts: Dict[str, int] = {}
            file_counts: Dict[str, int] = {}

            if _table_exists(conn, "messages"):
                msg_cols = _table_columns(conn, "messages")
                if "tool_name" in msg_cols and "timestamp" in msg_cols:
                    for (tname,) in conn.execute(
                        "SELECT tool_name FROM messages WHERE tool_name IS NOT NULL AND timestamp >= ?",
                        (cutoff,),
                    ).fetchall():
                        tool_counts[tname] = tool_counts.get(tname, 0) + 1
                if "tool_calls" in msg_cols and "timestamp" in msg_cols:
                    for (tc_raw,) in conn.execute(
                        "SELECT tool_calls FROM messages WHERE tool_calls IS NOT NULL AND timestamp >= ? ORDER BY id DESC LIMIT 1500",
                        (cutoff,),
                    ).fetchall():
                        if not tc_raw:
                            continue
                        for match in _FILE_PATH_RE.findall(str(tc_raw)):
                            if len(match) < 120 and not match.startswith("//"):
                                file_counts[match] = file_counts.get(match, 0) + 1

            top_tools = [
                {"tool": k, "calls": v}
                for k, v in sorted(tool_counts.items(), key=lambda x: x[1], reverse=True)[:12]
            ]
            hotspot_files = [
                {"path": k, "touches": v}
                for k, v in sorted(file_counts.items(), key=lambda x: x[1], reverse=True)[:10]
            ]

            tot_in = sum(s["input_tokens"] for s in recent)
            tot_cr = sum(s["cache_read_tokens"] for s in recent)
            tot_reason = sum(s["reasoning_tokens"] for s in recent)
            tot_out = sum(s["output_tokens"] for s in recent)
            cache_pct = round((tot_cr / (tot_in + tot_cr)) * 100, 1) if (tot_in + tot_cr) > 0 else 0.0

            return {
                "top_tools": top_tools,
                "hotspot_files": hotspot_files,
                "alerts": alerts,
                "cache_hit_pct": cache_pct,
                "reasoning_tokens": tot_reason,
                "output_tokens": tot_out,
            }

        return self._read(query)

    def session_detail(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Detailed trace for one session: metadata, child subagents, and turn-by-turn messages."""
        def query(conn):
            all_sess = _query_sessions(conn)
            target = None
            children = []
            for s in all_sess:
                s.pop("started_at", None)
                if s["id"] == session_id:
                    target = s
                elif s.get("parent_session_id") == session_id:
                    children.append(s)
            if target is None:
                return None

            turns = []
            if _table_exists(conn, "messages"):
                msg_cols = _table_columns(conn, "messages")
                want = [c for c in ("id", "role", "timestamp", "token_count", "tool_name", "tool_calls", "finish_reason", "compacted", "reasoning", "content") if c in msg_cols]
                if want:
                    sql = f"SELECT {', '.join(want)} FROM messages WHERE session_id = ? ORDER BY id ASC LIMIT 150"
                    for row in conn.execute(sql, (session_id,)).fetchall():
                        m = dict(zip(want, row))
                        tools_invoked = []
                        if m.get("tool_calls"):
                            try:
                                parsed = json.loads(m["tool_calls"])
                                if isinstance(parsed, list):
                                    for tc in parsed:
                                        fn = (tc.get("function") or {}).get("name") or tc.get("name")
                                        if fn:
                                            tools_invoked.append(fn)
                            except (ValueError, TypeError, AttributeError):
                                pass
                        content_str = str(m.get("content") or "").strip()
                        turns.append({
                            "id": m.get("id"),
                            "role": m.get("role") or "unknown",
                            "timestamp_iso": _iso(m.get("timestamp")),
                            "token_count": int(m.get("token_count") or 0),
                            "tool_name": m.get("tool_name"),
                            "tools": tools_invoked,
                            "finish_reason": m.get("finish_reason"),
                            "compacted": bool(m.get("compacted")),
                            "has_reasoning": bool(m.get("reasoning")),
                            "preview": content_str[:160] + ("…" if len(content_str) > 160 else ""),
                        })

            return {
                "session": target,
                "children": children,
                "turns": turns,
            }

        return self._read(query)
