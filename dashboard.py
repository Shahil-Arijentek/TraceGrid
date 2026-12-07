#!/usr/bin/env python3
"""Live, read-only local dashboard for Hermes token usage.

Serves one embedded HTML page at GET / and a JSON snapshot at
GET /api/stats, backed by UsageDB over the Hermes state.db.

Binds to 127.0.0.1 only. Never writes to the database.
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

from usage_db import UsageDB

DEFAULT_PORT = 8787
DEFAULT_DB = "~/.hermes/state.db"
TREND_DAYS = 14
SESSIONS_LIMIT = 50


def build_payload(db):
    """One read-only snapshot of the dashboard data."""
    return {
        "summary": db.summary(),
        "models": db.per_model(),
        "trend": db.trend(days=TREND_DAYS),
        "sessions": db.recent_sessions(limit=SESSIONS_LIMIT),
        "generated_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
        "degraded": False,
    }


AGY_CACHE_TTL_S = 60


def _find_agy_bin() -> Optional[str]:
    found = shutil.which("agy")
    if found:
        return found
    candidate = os.path.expanduser("~/.local/bin/agy")
    return candidate if os.path.isfile(candidate) and os.access(candidate, os.X_OK) else None


def fetch_antigravity_usage() -> dict:
    """Query `agy usage --json` for Antigravity quota & remaining limits."""
    agy_bin = _find_agy_bin()
    if not agy_bin:
        return {"available": False, "error": "agy CLI not found"}
    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "error": str(exc)}
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip() or f"agy exited with {proc.returncode}"
        return {"available": False, "error": err}
    try:
        raw = json.loads(proc.stdout)
    except ValueError as exc:
        return {"available": False, "error": f"invalid JSON from agy: {exc}"}
    data = (raw.get("command") or {}).get("data") or {}
    return {
        "available": True,
        "fetched_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
        "description": data.get("description", ""),
        "groups": data.get("groups", []),
    }


AGY_CACHE_TTL_SEC = 60


def fetch_antigravity_usage():
    """Fetch live Antigravity quota via `agy usage --json`."""
    agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
    if not agy_bin or not os.path.isfile(agy_bin):
        return {"available": False, "error": "agy CLI not found"}
    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=18,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip() or f"exit {proc.returncode}"
            return {"available": False, "error": err}
        raw = json.loads(proc.stdout)
        cmd_data = ((raw.get("command") or {}).get("data")) or {}
        return {
            "available": True,
            "fetched_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
            "description": cmd_data.get("description", ""),
            "groups": cmd_data.get("groups", []),
        }
    except (subprocess.TimeoutExpired, ValueError, OSError) as e:
        return {"available": False, "error": str(e)}


class _State:
    def __init__(self, db_path):
        self.db_path = db_path
        self.last_good: Optional[dict] = None
        self.last_good_calendar: Optional[dict] = None
        self.last_good_day: Optional[dict] = None  # {"date": str, "payload": dict}
        self.agy_lock = threading.Lock()
        self.agy_cache: Optional[dict] = None
        self.agy_cache_ts: float = 0.0


def make_server(db_path, host="127.0.0.1", port=DEFAULT_PORT):
    state = _State(db_path)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))

        def _json(self, status, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _html(self):
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _method_not_allowed(self):
            body = json.dumps({"error": "method not allowed"}).encode("utf-8")
            self.send_response(405)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Allow", "GET")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed_url = urlparse(self.path)
            path = parsed_url.path
            if path == "/":
                self._html()
                return
            if path == "/api/antigravity":
                qs = parse_qs(parsed_url.query)
                force = qs.get("refresh", ["0"])[0] == "1"
                now_ts = time.monotonic()
                with state.agy_lock:
                    cached = state.agy_cache
                    if not force and cached and (now_ts - cached["ts"]) < AGY_CACHE_TTL_S:
                        self._json(200, cached["payload"])
                        return
                payload = fetch_antigravity_usage()
                with state.agy_lock:
                    if payload.get("available"):
                        state.agy_cache = {"ts": time.monotonic(), "payload": payload}
                    elif state.agy_cache is not None:
                        stale = dict(state.agy_cache["payload"])
                        stale["stale"] = True
                        stale["error"] = payload.get("error", "")
                        self._json(200, stale)
                        return
                self._json(200, payload)
                return
            if path == "/api/stats":
                db_expanded = os.path.expanduser(state.db_path)
                if not os.path.isfile(db_expanded):
                    self._json(503, {"error": "database file not found: " + db_expanded})
                    return
                try:
                    db = UsageDB(state.db_path)
                    payload = build_payload(db)
                    state.last_good = payload
                    self._json(200, payload)
                except FileNotFoundError as e:
                    self._json(503, {"error": str(e)})
                except (sqlite3.Error, OSError) as e:
                    if state.last_good is not None:
                        degraded = dict(state.last_good)
                        degraded["degraded"] = True
                        degraded["generated_at"] = datetime.now().isoformat(
                            sep=" ", timespec="seconds")
                        self._json(200, degraded)
                    else:
                        self._json(503, {"error": str(e)})
                return
            if path == "/api/calendar":
                db_expanded = os.path.expanduser(state.db_path)
                if not os.path.isfile(db_expanded):
                    self._json(503, {"error": "database file not found: " + db_expanded})
                    return
                try:
                    db = UsageDB(state.db_path)
                    calendar = db.calendar(months=6)
                    payload = {"calendar": calendar, "degraded": False}
                    state.last_good_calendar = payload
                    self._json(200, payload)
                except FileNotFoundError as e:
                    self._json(503, {"error": str(e)})
                except (sqlite3.Error, OSError) as e:
                    if state.last_good_calendar is not None:
                        degraded = dict(state.last_good_calendar)
                        degraded["degraded"] = True
                        self._json(200, degraded)
                    else:
                        self._json(503, {"error": str(e)})
                return
            if path.startswith("/api/day/"):
                date_iso = path[len("/api/day/"):]
                try:
                    parsed = datetime.strptime(date_iso, "%Y-%m-%d")
                except ValueError:
                    self._json(404, {"error": "invalid date: " + date_iso})
                    return
                if parsed.date().isoformat() != date_iso:
                    self._json(404, {"error": "invalid date: " + date_iso})
                    return
                db_expanded = os.path.expanduser(state.db_path)
                if not os.path.isfile(db_expanded):
                    self._json(503, {"error": "database file not found: " + db_expanded})
                    return
                try:
                    db = UsageDB(state.db_path)
                    day = db.day(date_iso)
                    payload = {"models": day["models"],
                               "sessions": day["sessions"],
                               "degraded": False}
                    state.last_good_day = {"date": date_iso, "payload": payload}
                    self._json(200, payload)
                except FileNotFoundError as e:
                    self._json(503, {"error": str(e)})
                except ValueError as e:
                    self._json(404, {"error": str(e)})
                except (sqlite3.Error, OSError) as e:
                    prev = state.last_good_day
                    if prev is not None and prev.get("date") == date_iso:
                        degraded = dict(prev["payload"])
                        degraded["degraded"] = True
                        self._json(200, degraded)
                    else:
                        self._json(503, {"error": str(e)})
                return
            if path == "/api/observability":
                db_expanded = os.path.expanduser(state.db_path)
                if not os.path.isfile(db_expanded):
                    self._json(503, {"error": "database file not found: " + db_expanded})
                    return
                try:
                    db = UsageDB(state.db_path)
                    self._json(200, db.observability(days=14))
                except (sqlite3.Error, OSError) as e:
                    self._json(503, {"error": str(e)})
                return
            if path.startswith("/api/session/"):
                sess_id = path[len("/api/session/"):]
                if not sess_id:
                    self._json(404, {"error": "missing session id"})
                    return
                db_expanded = os.path.expanduser(state.db_path)
                if not os.path.isfile(db_expanded):
                    self._json(503, {"error": "database file not found: " + db_expanded})
                    return
                try:
                    db = UsageDB(state.db_path)
                    detail = db.session_detail(sess_id)
                    if detail is None:
                        self._json(404, {"error": "session not found: " + sess_id})
                        return
                    self._json(200, detail)
                except (sqlite3.Error, OSError) as e:
                    self._json(503, {"error": str(e)})
                return
            self._json(404, {"error": "not found"})

        do_POST = _method_not_allowed
        do_PUT = _method_not_allowed
        do_DELETE = _method_not_allowed
        do_PATCH = _method_not_allowed

    server = ThreadingHTTPServer((host, port), Handler)
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Hermes token usage dashboard")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"port to serve on (default {DEFAULT_PORT})")
    parser.add_argument("--db", default=DEFAULT_DB,
                        help="path to the Hermes state database (default ~/.hermes/state.db)")
    args = parser.parse_args(argv)

    server = make_server(args.db, "127.0.0.1", args.port)
    db_expanded = os.path.expanduser(args.db)
    print(f"Serving Hermes token usage dashboard at http://127.0.0.1:{args.port}/", flush=True)
    print(f"Data source: {db_expanded} (read-only)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.", flush=True)
    finally:
        server.server_close()


HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agent Fleet — Telemetry &amp; Flow</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #151619;
    --sidebar-bg: #101113;
    --card: #1B1C20;
    --card-inner: #222328;
    --card-hover: #24262C;
    --border: #27282E;
    --border-strong: #363842;
    --text: #F4F4F5;
    --text-muted: #A1A1AA;
    --text-dim: #71717A;
    --accent: #818CF8;
    --emerald: #34D399;
    --amber: #F59E0B;
    --font-sans: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  * { box-sizing: border-box; scrollbar-width: thin; scrollbar-color: #2C2E36 transparent; }
  ::-webkit-scrollbar { width: 6px; height: 6px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb { background: #2C2E36; border-radius: 9999px; }
  ::-webkit-scrollbar-thumb:hover { background: #3E414C; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: var(--font-sans);
    -webkit-font-smoothing: antialiased;
  }
  header {
    padding: 12px 24px;
    border-bottom: 1px solid #222329;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
    position: sticky;
    top: 0;
    background: rgba(21, 22, 25, 0.90);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    z-index: 30;
  }
  .brand { display: flex; align-items: center; gap: 11px; }
  .brand-mark {
    width: 28px; height: 28px; border-radius: 7px;
    background: #17233a; border: 1px solid rgba(91, 155, 245, 0.35);
    display: flex; align-items: center; justify-content: center;
    font-weight: 750; font-size: 0.82rem; color: #7dd3fc;
  }
  .brand-text { display: flex; flex-direction: column; gap: 1px; }
  h1 { font-size: 0.96rem; font-weight: 650; margin: 0; letter-spacing: -0.01em; color: var(--text); }
  .brand-sub { font-size: 0.72rem; color: var(--text-muted); font-weight: 400; }
  .header-meta { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .live-status { display: inline-flex; align-items: center; gap: 6px; font-size: 0.72rem; color: var(--text-muted); font-variant-numeric: tabular-nums; }
  .live-badge { font-size: 0.7rem; font-weight: 650; letter-spacing: 0.04em; color: var(--text-muted); user-select: none; }
  .live-badge.fresh { color: var(--emerald); }
  .live-badge.stale { color: var(--text-muted); }
  #generatedAt { color: var(--text-muted); font-size: 0.72rem; font-variant-numeric: tabular-nums; }

  #degradedBanner, #errorBanner { display: none; padding: 8px 24px; font-size: 0.82rem; border-bottom: 1px solid var(--border); }
  #degradedBanner { background: rgba(120, 53, 15, 0.35); color: #fde68a; }
  #errorBanner { background: rgba(127, 29, 29, 0.35); color: #fecaca; }

  main { padding: 18px 24px 36px; max-width: 1480px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }

  /* 4-Card KPI Strip */
  .cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }
  @media (max-width: 960px) { .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 560px) { .cards { grid-template-columns: 1fr; } }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    transition: border-color .15s ease, background .15s ease;
  }
  .card:hover { border-color: var(--border-strong); background: var(--card-hover); }
  .card .label { font-size: 0.72rem; color: var(--text-muted); font-weight: 500; }
  .card .value { font-size: 1.55rem; font-weight: 700; font-variant-numeric: tabular-nums; letter-spacing: -0.02em; color: var(--text); line-height: 1.15; }
  .card .sub { font-size: 0.72rem; color: var(--text-muted); }
  .card .sub-strong { font-size: 0.73rem; color: #cbd5e1; }
  .card .delta { font-size: 0.72rem; font-weight: 600; color: var(--emerald); min-height: 1em; }
  .kpi-split-bar { width: 100%; height: 4px; border-radius: 999px; background: #172033; overflow: hidden; display: flex; margin-top: 2px; }
  .kpi-split-in { background: #5b9bf5; height: 100%; }
  .kpi-split-out { background: #f59e0b; height: 100%; }
  .kpi-split-legend { display: flex; align-items: center; gap: 12px; font-size: 0.71rem; color: var(--text-muted); font-variant-numeric: tabular-nums; }
  .kpi-dot { width: 7px; height: 7px; border-radius: 2px; display: inline-block; margin-right: 5px; }
  .kpi-live-dot { width: 7px; height: 7px; border-radius: 999px; background: var(--emerald); display: inline-block; margin-right: 6px; }

  .live-delta { display: none; }

  /* 2-Column Hero Row */
  .token-usage-row { display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 14px; align-items: stretch; }
  @media (max-width: 1080px) { .token-usage-row { grid-template-columns: 1fr; } }

  .chart-card, .section-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 16px 18px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.035), 0 8px 26px rgba(0, 0, 0, 0.28);
    transition: border-color .18s cubic-bezier(0.22, 1, 0.36, 1);
  }
  .chart-card:hover, .section-card:hover { border-color: rgba(148, 163, 184, 0.16); }
  .token-usage-chart { display: flex; flex-direction: column; justify-content: space-between; min-width: 0; }
  .token-usage-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
  .section-title { font-size: 0.88rem; font-weight: 650; color: var(--text); letter-spacing: -0.01em; margin: 0; }
  .section-sub { font-size: 0.72rem; color: var(--text-muted); font-weight: 400; margin-top: 2px; display: block; }
  .token-usage-range { font-size: 0.72rem; color: var(--text-muted); font-variant-numeric: tabular-nums; margin-top: 2px; display: block; }

  .range-pills { display: inline-flex; align-items: center; height: 28px; background: var(--card-inner); border: 1px solid var(--border); border-radius: 7px; padding: 2px; gap: 2px; }
  .range-pill { height: 22px; background: transparent; border: 1px solid transparent; color: var(--text-muted); border-radius: 5px; padding: 0 9px; font-size: 0.7rem; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; transition: background .14s ease, color .14s ease; }
  .range-pill:hover:not(.is-active) { color: var(--text); background: rgba(148, 163, 184, 0.08); }
  .range-pill.is-active { background: #1e293b; color: #f8fafc; border-color: rgba(148, 163, 184, 0.22); }
  .scn-reset-btn { height: 28px; background: var(--card-inner); border: 1px solid var(--border); color: #cbd5e1; border-radius: 7px; padding: 0 10px; font-size: 0.7rem; font-weight: 500; cursor: pointer; display: inline-flex; align-items: center; }
  .scn-reset-btn:hover { background: #162033; color: var(--text); }

  /* Calendar Popover */
  .cal-popover-anchor { position: relative; display: inline-flex; align-items: center; }
  .cal-trigger-btn {
    height: 28px; display: inline-flex; align-items: center; gap: 6px;
    background: var(--card-inner); border: 1px solid var(--border); border-radius: 7px;
    color: var(--text); font-size: 0.71rem; font-weight: 500; font-variant-numeric: tabular-nums;
    padding: 0 9px; cursor: pointer; transition: border-color .15s ease, background .15s ease;
  }
  .cal-trigger-btn:hover, .cal-trigger-btn[aria-expanded="true"] { border-color: var(--border-strong); background: #131b2c; }
  .cal-trigger-btn svg { color: var(--text-muted); flex: 0 0 auto; }
  .cal-trigger-chevron { opacity: 0.7; transition: transform .15s ease; }
  .cal-trigger-btn[aria-expanded="true"] .cal-trigger-chevron { transform: rotate(180deg); }
  .scn-cal-card {
    position: absolute; top: calc(100% + 8px); right: 0; width: 310px; z-index: 45;
    padding: 14px; display: none; flex-direction: column; justify-content: flex-start; gap: 10px;
    box-shadow: 0 22px 48px rgba(0, 0, 0, 0.72);
  }
  .scn-cal-card.is-open { display: flex; }
  .scn-cal-topbar { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .scn-cal-locale {
    appearance: none; -webkit-appearance: none;
    background: var(--card-inner); border: 1px solid var(--border); border-radius: 7px;
    color: var(--text); font-size: 0.73rem; font-weight: 500; padding: 4px 24px 4px 9px; cursor: pointer; outline: none;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%238b98b0' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
    background-repeat: no-repeat; background-position: right 7px center;
  }
  .scn-cal-surface { background: #090d16; border: 1px solid var(--border); border-radius: 10px; padding: 12px; }
  .scn-cal-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; gap: 4px; }
  .scn-cal-selects { display: inline-flex; align-items: center; gap: 2px; }
  .scn-cal-select {
    appearance: none; -webkit-appearance: none;
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: var(--text); font-size: 0.8rem; font-weight: 600; padding: 3px 18px 3px 6px; cursor: pointer; outline: none;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='11' height='11' viewBox='0 0 24 24' fill='none' stroke='%238b98b0' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
    background-repeat: no-repeat; background-position: right 4px center;
  }
  .scn-cal-select:hover, .scn-cal-select:focus { background-color: #161f32; border-color: var(--border); }
  .scn-cal-nav { width: 26px; height: 26px; display: inline-flex; align-items: center; justify-content: center; border-radius: 6px; border: 1px solid transparent; background: transparent; color: #94a3b8; cursor: pointer; padding: 0; }
  .scn-cal-nav:hover:not(:disabled) { background: #161f32; color: var(--text); }
  .scn-cal-nav:disabled { opacity: 0.3; cursor: default; }
  [dir="rtl"] .scn-cal-nav svg { transform: scaleX(-1); }
  .scn-cal-weekdays { display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px; margin-bottom: 4px; }
  .scn-cal-weekday { font-size: 0.68rem; font-weight: 500; color: var(--text-muted); text-align: center; padding: 3px 0; user-select: none; }
  .scn-cal-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px; }
  .scn-cal-day { position: relative; width: 100%; aspect-ratio: 1; border-radius: 7px; border: 1px solid transparent; background: transparent; color: #e2e8f0; font-size: 0.76rem; font-variant-numeric: tabular-nums; cursor: pointer; display: flex; align-items: center; justify-content: center; padding: 0; }
  .scn-cal-day:hover:not(:disabled):not(.is-selected) { background: #182235; color: #ffffff; }
  .scn-cal-day.is-outside { color: #526079; }
  .scn-cal-day.is-today:not(.is-selected) { background: #182235; color: #f8fafc; font-weight: 650; }
  .scn-cal-day.is-in-window:not(.is-selected):not(.is-today) { background: rgba(56, 189, 248, 0.10); color: #bae6fd; }
  .scn-cal-day.is-selected { background: #f8fafc; color: #080c14; font-weight: 650; }
  .scn-cal-day:disabled { color: #64748b; opacity: 0.55; cursor: default; }
  .scn-cal-dot { position: absolute; bottom: 3px; inset-inline-start: 50%; transform: translateX(-50%); width: 4px; height: 4px; border-radius: 999px; background: var(--accent); pointer-events: none; }
  [dir="rtl"] .scn-cal-dot { transform: translateX(50%); }
  .scn-cal-day.is-selected .scn-cal-dot { background: #080c14; }
  .cal-stale { padding: 6px 10px; font-size: 0.74rem; border-radius: 6px; background: rgba(120, 53, 15, 0.35); color: #fde68a; }

  /* Legend & Charts */
  svg#trendSvg, svg#livemonitorSvg { width: 100%; height: auto; display: block; overflow: visible; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; justify-content: flex-end; }
  .legend .item {
    display: inline-flex; align-items: center; gap: 6px; color: #cbd5e1;
    background: transparent; border: none; padding: 2px 4px; font-size: 0.72rem;
    cursor: pointer; transition: opacity .15s ease; user-select: none;
  }
  .legend .item:hover { color: #ffffff; }
  .legend .item.is-hidden { opacity: 0.35; }
  .legend .dot { width: 8px; height: 8px; border-radius: 2px; display: inline-block; flex: 0 0 auto; }
  .legend .total { display: none; }

  .live-chart-wrap { position: relative; width: 100%; }
  .chart-tooltip {
    position: absolute; pointer-events: none; display: none; z-index: 35;
    min-width: 185px; max-width: 260px;
    background: rgba(9, 13, 22, 0.96); border: 1px solid var(--border-strong);
    border-radius: 9px; padding: 8px 10px;
    box-shadow: 0 14px 32px rgba(0, 0, 0, 0.6);
    backdrop-filter: blur(10px); font-size: 0.73rem; color: var(--text);
  }
  .chart-tooltip-time { font-size: 0.68rem; color: var(--text-muted); margin-bottom: 5px; padding-bottom: 4px; border-bottom: 1px solid var(--border); font-variant-numeric: tabular-nums; display: flex; justify-content: space-between; gap: 10px; }
  .chart-tooltip-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 2px 0; }
  .chart-tooltip-name { display: flex; align-items: center; gap: 6px; color: #cbd5e1; }
  .chart-tooltip-swatch { width: 8px; height: 8px; border-radius: 2px; flex: 0 0 auto; }
  .chart-tooltip-val { font-weight: 650; font-variant-numeric: tabular-nums; color: var(--text); }

  /* Live Now Sidebar Card */
  .live-now-card { display: flex; flex-direction: column; gap: 12px; }
  .live-now-top { display: flex; align-items: baseline; justify-content: space-between; }
  .live-now-kpis { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .live-now-val { font-size: 1.4rem; font-weight: 700; font-variant-numeric: tabular-nums; letter-spacing: -0.02em; color: var(--text); }
  .live-now-sub { font-size: 0.7rem; color: var(--text-muted); margin-top: 2px; }
  .running-head { font-size: 0.67rem; font-weight: 650; letter-spacing: 0.08em; text-transform: uppercase; color: var(--text-muted); padding-top: 10px; border-top: 1px solid var(--border); }
  .running-list { display: flex; flex-direction: column; gap: 8px; }
  .running-item { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 6px 8px; border-radius: 8px; background: var(--card-inner); border: 1px solid rgba(148, 163, 184, 0.07); }
  .running-left { display: flex; align-items: flex-start; gap: 8px; min-width: 0; }
  .running-dot { width: 6px; height: 6px; border-radius: 999px; background: var(--emerald); margin-top: 5px; flex: 0 0 auto; box-shadow: 0 0 8px rgba(52, 211, 153, 0.6); }
  .running-id { font-size: 0.76rem; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .running-meta { font-size: 0.69rem; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .running-tok { font-size: 0.76rem; font-weight: 600; font-variant-numeric: tabular-nums; color: #cbd5e1; flex: 0 0 auto; }

  /* Tables (Models & Sessions) */
  .section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
  .table-wrap { overflow-x: auto; }
  .table-wrap table { min-width: 700px; }
  table { width: 100%; border-collapse: collapse; font-size: 0.79rem; white-space: nowrap; }
  thead th {
    text-align: left; padding: 8px 10px;
    color: var(--text-muted); font-size: 0.65rem; font-weight: 600;
    text-transform: uppercase; letter-spacing: 0.07em;
    border-bottom: 1px solid var(--border); white-space: nowrap;
  }
  tbody td { padding: 9px 10px; border-bottom: 1px solid rgba(148, 163, 184, 0.06); vertical-align: middle; }
  tbody tr:last-child td { border-bottom: none; }
  tbody tr { transition: background .12s ease; }
  tbody tr:hover { background: rgba(148, 163, 184, 0.04); }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .name { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .muted { color: var(--text-muted); }
  .rel { color: var(--text-muted); white-space: nowrap; font-size: 0.75rem; font-variant-numeric: tabular-nums; }
  .sparkline { width: 88px; height: 24px; display: block; margin-left: auto; }

  .share-wrap { display: flex; align-items: center; gap: 12px; min-width: 190px; }
  .share-bar { flex: 1 1 auto; height: 5px; background: #151c2c; border-radius: 999px; overflow: hidden; }
  .share-fill { height: 100%; border-radius: 999px; transition: width .4s ease; }
  .share-pct { font-size: 0.72rem; color: var(--text-muted); font-variant-numeric: tabular-nums; min-width: 34px; text-align: right; }

  .source-pill { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 5px; font-size: 0.69rem; font-weight: 500; background: #141b2a; border: 1px solid var(--border); color: #94a3b8; }
  .sess-total-wrap { display: inline-flex; align-items: center; gap: 8px; justify-content: flex-end; min-width: 130px; }
  .sess-bar { width: 64px; height: 4px; background: #151c2c; border-radius: 999px; overflow: hidden; display: inline-block; }
  .sess-fill { height: 100%; border-radius: 999px; display: block; }
  .sess-time-live { color: var(--emerald); font-size: 0.75rem; font-variant-numeric: tabular-nums; }

  .day-detail { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 18px; }
  .day-detail h3 { margin: 0 0 8px; font-size: 0.78rem; color: #cbd5e1; text-transform: uppercase; letter-spacing: 0.08em; font-weight: 600; }
  .day-detail .detail-section-title { font-size: 0.68rem; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.07em; margin: 12px 0 6px; }
  .day-detail table { font-size: 0.78rem; white-space: nowrap; }
  .day-detail th { color: var(--text-muted); font-size: 0.64rem; text-transform: uppercase; letter-spacing: 0.06em; padding: 6px 10px; text-align: left; border-bottom: 1px solid var(--border); }
  .day-detail td { padding: 6px 10px; border-bottom: 1px solid rgba(148, 163, 184, 0.06); vertical-align: middle; }
  .day-detail tr:last-child td { border-bottom: none; }
  .day-detail .muted { color: var(--text-muted); font-size: 0.78rem; }

  /* Antigravity Quota Card */
  .agy-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
  .agy-bucket { background: var(--card-inner); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; display: flex; flex-direction: column; gap: 7px; }
  .agy-bucket-top { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
  .agy-bucket-name { font-size: 0.76rem; font-weight: 600; color: #cbd5e1; }
  .agy-bucket-pct { font-size: 1.05rem; font-weight: 700; font-variant-numeric: tabular-nums; color: var(--text); }
  .agy-bucket-used { font-size: 0.71rem; font-weight: 500; color: var(--text-muted); margin-left: 6px; }
  .agy-bar { width: 100%; height: 6px; border-radius: 999px; background: #151c2c; overflow: hidden; }
  .agy-fill { height: 100%; border-radius: 999px; transition: width .4s ease; }
  .agy-bucket-meta { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 0.7rem; color: var(--text-muted); flex-wrap: wrap; }

  /* Agent Observability Row */
  .obs-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  @media (max-width: 960px) { .obs-grid { grid-template-columns: 1fr; } }
  .obs-list { display: flex; flex-direction: column; gap: 8px; }
  .obs-bar-row { display: flex; align-items: center; gap: 10px; font-size: 0.76rem; }
  .obs-bar-name { min-width: 130px; max-width: 190px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #cbd5e1; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.72rem; }
  .obs-bar-track { flex: 1 1 auto; height: 6px; background: #151c2c; border-radius: 999px; overflow: hidden; }
  .obs-bar-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, #38bdf8, #818cf8); }
  .obs-bar-val { min-width: 44px; text-align: right; color: var(--text-muted); font-variant-numeric: tabular-nums; font-size: 0.72rem; }

  .health-pill { display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 5px; font-size: 0.68rem; font-weight: 600; }
  .health-ok { background: rgba(52, 211, 153, 0.10); color: #34d399; }
  .health-retry { background: rgba(245, 158, 11, 0.14); color: #fbbf24; }
  .health-loop { background: rgba(248, 113, 113, 0.15); color: #f87171; }
  .health-heavy { background: rgba(91, 155, 245, 0.14); color: #7dd3fc; }

  .sess-row-click { cursor: pointer; }
  .tree-child-prefix { color: var(--text-dim); margin-right: 6px; font-family: ui-monospace, monospace; }
  .sub-badge { display: inline-flex; align-items: center; margin-left: 7px; padding: 1px 6px; border-radius: 4px; font-size: 0.66rem; background: rgba(91, 155, 245, 0.12); color: #7dd3fc; }

  /* Session Inspector Drawer */
  .drawer-backdrop { position: fixed; inset: 0; background: rgba(4, 7, 13, 0.68); backdrop-filter: blur(4px); z-index: 60; display: none; }
  .drawer-backdrop.is-open { display: block; }
  .session-drawer {
    position: fixed; top: 0; right: 0; bottom: 0; width: min(560px, 96vw);
    background: #0b101b; border-left: 1px solid var(--border-strong);
    z-index: 65; display: none; flex-direction: column;
    box-shadow: -20px 0 60px rgba(0, 0, 0, 0.7);
  }
  .session-drawer.is-open { display: flex; }
  .drawer-head { padding: 16px 20px; border-bottom: 1px solid var(--border); display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
  .drawer-body { padding: 16px 20px 28px; overflow-y: auto; display: flex; flex-direction: column; gap: 16px; }
  .drawer-kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
  .drawer-kpi { background: var(--card-inner); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
  .drawer-kpi-label { font-size: 0.64rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-muted); }
  .drawer-kpi-val { font-size: 0.96rem; font-weight: 700; font-variant-numeric: tabular-nums; margin-top: 2px; }
  .turn-item { background: var(--card-inner); border: 1px solid var(--border); border-radius: 8px; padding: 9px 11px; display: flex; flex-direction: column; gap: 4px; }
  .turn-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 0.71rem; }
  .turn-role { font-weight: 650; text-transform: uppercase; letter-spacing: 0.05em; }
  .turn-role-user { color: #7dd3fc; }
  .turn-role-assistant { color: #34d399; }
  .turn-role-tool { color: #fbbf24; }
  .turn-preview { font-size: 0.74rem; color: #cbd5e1; line-height: 1.4; word-break: break-word; }
  .turn-tools { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 2px; }
  .turn-tool-chip { font-size: 0.66rem; padding: 1px 6px; border-radius: 4px; background: #141c2f; border: 1px solid var(--border); color: #94a3b8; font-family: ui-monospace, monospace; }

  /* Model Tiers & Fleet Insights */
  .tier-strip { display: flex; flex-direction: column; gap: 8px; margin-bottom: 14px; padding: 10px 12px; background: var(--card-inner); border: 1px solid var(--border); border-radius: 10px; }
  .tier-bar { width: 100%; height: 6px; border-radius: 999px; background: #151c2c; overflow: hidden; display: flex; gap: 2px; }
  .tier-seg { height: 100%; border-radius: 999px; transition: width .35s ease; }
  .tier-legend { display: flex; flex-wrap: wrap; gap: 8px 16px; font-size: 0.72rem; color: var(--text-muted); font-variant-numeric: tabular-nums; }
  .tier-chip { display: inline-flex; align-items: center; padding: 1px 6px; border-radius: 4px; font-size: 0.64rem; font-weight: 650; text-transform: uppercase; letter-spacing: 0.04em; margin-left: 6px; vertical-align: middle; }
  .tier-tiny { background: rgba(245, 158, 11, 0.14); color: #fbbf24; }
  .tier-fast { background: rgba(52, 211, 153, 0.14); color: #34d399; }
  .tier-standard { background: rgba(91, 155, 245, 0.16); color: #7dd3fc; }
  .tier-deep { background: rgba(167, 139, 250, 0.16); color: #c4b5fd; }
  .cap-badge { display: inline-flex; align-items: center; padding: 1px 6px; border-radius: 4px; font-size: 0.64rem; font-weight: 600; margin-left: 5px; background: rgba(248, 113, 113, 0.14); color: #fca5a5; }
  .fleet-insights { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; }
  .fleet-bullet { font-size: 0.74rem; color: #cbd5e1; padding: 6px 9px; border-radius: 7px; background: var(--card-inner); border: 1px solid var(--border); display: flex; align-items: center; gap: 8px; }

  /* Orchestration Flow DAG + Fleet Health Sidebar */
  .flow-layout { display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 14px; align-items: stretch; }
  @media (max-width: 1120px) { .flow-layout { grid-template-columns: 1fr; } }
  .flow-main-card { display: flex; flex-direction: column; min-width: 0; }
  .flow-canvas { position: relative; display: flex; flex-direction: column; gap: 18px; flex: 1 1 auto; min-height: 220px; max-height: 540px; overflow-y: auto; padding-right: 4px; }
  .flow-svg { position: absolute; inset: 0; pointer-events: none; z-index: 1; overflow: visible; }
  .flow-group { display: grid; grid-template-columns: minmax(240px, 280px) minmax(0, 1fr); gap: 36px; align-items: start; position: relative; z-index: 2; }
  @media (max-width: 780px) { .flow-group { grid-template-columns: 1fr; gap: 10px; } .flow-svg { display: none; } }
  .flow-children { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .flow-node {
    background: var(--card-inner); border: 1px solid var(--border); border-radius: 10px;
    padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; min-width: 0; overflow: hidden;
    cursor: pointer; transition: border-color .15s ease, background .15s ease;
  }
  .flow-node:hover { border-color: var(--border-strong); background: var(--card-hover); }
  .flow-node.is-parent { background: #1D1E24; border-color: #2F3139; }
  .flow-node.is-running { border-color: rgba(52, 211, 153, 0.4); }
  .flow-node-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; min-width: 0; }
  .flow-node-title { font-size: 0.78rem; font-weight: 650; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 170px; }
  .flow-node-model { font-size: 0.7rem; color: var(--text-muted); flex: 0 0 auto; white-space: nowrap; }
  .flow-status { display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 999px; font-size: 0.63rem; font-weight: 650; text-transform: uppercase; letter-spacing: 0.04em; white-space: nowrap; flex: 0 0 auto; }
  .flow-status-done { background: rgba(52, 211, 153, 0.12); color: #34d399; }
  .flow-status-running { background: rgba(56, 189, 248, 0.14); color: #38bdf8; }
  .flow-status-idle { background: rgba(148, 163, 184, 0.12); color: #94a3b8; }
  .flow-status-warn { background: rgba(245, 158, 11, 0.14); color: #fbbf24; }
  .flow-metrics { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 0.71rem; color: #cbd5e1; font-variant-numeric: tabular-nums; }
  .flow-bar { width: 100%; height: 3px; border-radius: 999px; background: #2A2C34; overflow: hidden; }
  .flow-bar-fill { height: 100%; border-radius: 999px; }
  .flow-id { font-size: 0.67rem; color: var(--text-dim); font-family: var(--font-mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }

  .fleet-side { display: flex; flex-direction: column; gap: 14px; }
  .fleet-gauge-row { display: flex; align-items: center; gap: 14px; padding-bottom: 10px; border-bottom: 1px solid var(--border); }
  .fleet-status-big { font-size: 1rem; font-weight: 750; letter-spacing: 0.02em; }
  .fleet-health-rows { display: flex; flex-direction: column; gap: 8px; }
  .fleet-metric-row { display: flex; flex-direction: column; gap: 3px; font-size: 0.72rem; }
  .fleet-metric-top { display: flex; justify-content: space-between; color: #cbd5e1; font-variant-numeric: tabular-nums; }
  .activity-feed { display: flex; flex-direction: column; gap: 6px; max-height: 260px; overflow-y: auto; }
  .activity-row { display: flex; align-items: flex-start; gap: 8px; padding: 6px 8px; border-radius: 8px; background: var(--card-inner); border: 1px solid rgba(148, 163, 184, 0.07); cursor: pointer; font-size: 0.73rem; }
  .activity-row:hover { border-color: var(--border-strong); background: #111827; }
  .activity-icon { width: 16px; height: 16px; border-radius: 4px; background: #151e30; color: #34d399; display: inline-flex; align-items: center; justify-content: center; font-size: 0.65rem; flex: 0 0 auto; margin-top: 1px; }

  /* Platform App Shell & Left Sidebar (Tempo #101113 matte charcoal rail) */
  .app-shell { display: grid; grid-template-columns: 236px minmax(0, 1fr); min-height: 100vh; }
  .sidebar {
    position: sticky; top: 0; height: 100vh;
    background: var(--sidebar-bg); border-right: 1px solid #222329;
    padding: 14px 12px; display: flex; flex-direction: column; justify-content: space-between; gap: 14px;
    z-index: 35; overflow-y: auto;
  }
  .sidebar-brand { display: flex; align-items: center; gap: 9px; padding: 4px 8px 14px; border-bottom: 1px solid #222329; }
  .sidebar-section-label { font-size: 0.63rem; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; color: var(--text-dim); padding: 12px 10px 4px; }
  .sidebar-nav { display: flex; flex-direction: column; gap: 2px; margin-top: 4px; }
  .nav-item {
    position: relative;
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 7px 10px; border-radius: 7px; border: 1px solid transparent;
    background: transparent; color: var(--text-muted); font-size: 0.78rem; font-weight: 500;
    cursor: pointer; text-align: left; width: 100%; transition: background .14s ease, color .14s ease, border-color .14s ease;
  }
  .nav-item:hover { background: rgba(255, 255, 255, 0.04); color: var(--text); }
  .nav-item.is-active { background: #1B1C20; color: #FFFFFF; border-color: #27282E; font-weight: 600; }
  .nav-item.is-active::before { content: ""; position: absolute; left: 0; top: 6px; bottom: 6px; width: 2.5px; border-radius: 999px; background: var(--accent); }
  .nav-badge { font-size: 0.66rem; color: var(--text-dim); font-variant-numeric: tabular-nums; font-family: var(--font-mono); }
  .sidebar-status {
    background: #1B1C20; border: 1px solid #27282E; border-radius: 10px;
    padding: 10px 11px; display: flex; flex-direction: column; gap: 8px; font-size: 0.72rem;
  }
  .sidebar-status-row { display: flex; align-items: center; justify-content: space-between; color: var(--text-muted); }
  .main-col { min-width: 0; display: flex; flex-direction: column; }
  .header-left { display: flex; align-items: center; gap: 14px; flex: 1 1 auto; min-width: 0; }
  .header-page-title { font-size: 0.92rem; font-weight: 650; color: var(--text); white-space: nowrap; }
  .search-box {
    display: flex; align-items: center; gap: 8px; min-width: 210px; flex: 0 1 320px;
    background: var(--card); border: 1px solid var(--border); border-radius: 8px;
    padding: 0 10px; height: 30px; transition: border-color .15s ease;
  }
  .search-box:focus-within { border-color: var(--accent); }
  .search-box input {
    background: transparent; border: none; outline: none; color: var(--text);
    font-size: 0.74rem; width: 100%; font-family: var(--font-sans);
  }
  .search-box input::placeholder { color: var(--text-dim); }
  .search-kbd { font-size: 0.64rem; color: var(--text-dim); border: 1px solid var(--border); border-radius: 4px; padding: 1px 5px; font-family: var(--font-mono); }
  @media (max-width: 960px) {
    .app-shell { grid-template-columns: 1fr; }
    .sidebar { position: static; height: auto; flex-direction: row; align-items: center; flex-wrap: wrap; border-right: none; border-bottom: 1px solid var(--border); padding: 10px 14px; }
    .sidebar-brand { border-bottom: none; padding: 0; }
    .sidebar-nav { flex-direction: row; flex-wrap: wrap; margin-top: 0; }
    .nav-item { width: auto; padding: 5px 9px; }
    .sidebar-status { display: none; }
  }

  footer { color: var(--text-dim); font-size: 0.72rem; padding: 6px 24px 28px; text-align: center; }
  @media (max-width: 700px) {
    header, main { padding-left: 14px; padding-right: 14px; }
    .name { max-width: 130px; }
  }
</style>
</head>
<body>
<div class="app-shell">
<aside class="sidebar" aria-label="Platform navigation">
  <div>
    <div class="sidebar-brand">
      <div class="brand-mark" style="background:#1B1C20;border-color:#2D2F36;color:#F4F4F5;">⚡</div>
      <div class="brand-text">
        <h1>Agent Fleet</h1>
        <span class="brand-sub">Telemetry &amp; Flow</span>
      </div>
    </div>
    <div class="sidebar-section-label">Main menu</div>
    <nav id="sidebarNav" class="sidebar-nav">
      <button type="button" class="nav-item is-active" data-nav="overview"><span>Overview</span><span class="nav-badge">All</span></button>
      <button type="button" class="nav-item" data-nav="flow"><span>Orchestration</span><span id="navFlowBadge" class="nav-badge">0</span></button>
      <button type="button" class="nav-item" data-nav="tokens"><span>Tokens &amp; Quota</span></button>
      <button type="button" class="nav-item" data-nav="models"><span>Models &amp; Tools</span><span id="navModelsBadge" class="nav-badge">0</span></button>
      <button type="button" class="nav-item" data-nav="sessions"><span>Sessions</span><span id="navSessionsBadge" class="nav-badge">0</span></button>
    </nav>
    <div class="sidebar-section-label">General</div>
    <div class="sidebar-nav">
      <button id="sidebarInspectBtn" type="button" class="nav-item"><span>Open Inspector</span><span class="nav-badge">⌘I</span></button>
      <button id="exportCsvBtn" type="button" class="nav-item"><span>Export CSV</span><span class="nav-badge">↓</span></button>
    </div>
  </div>
  <div class="sidebar-status">
    <div class="sidebar-status-row">
      <span><span class="kpi-live-dot"></span>Live telemetry</span>
      <span>5s poll</span>
    </div>
  </div>
</aside>
<div class="main-col">
<header>
  <div class="header-left">
    <span id="headerPageTitle" class="header-page-title">Overview</span>
    <div class="search-box">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#71717A" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
      <input id="globalSearch" type="search" placeholder="Search sessions, models, IDs…" aria-label="Search sessions and models">
      <span class="search-kbd">/</span>
    </div>
  </div>
  <div class="header-meta">
    <div class="live-status">
      <span id="liveBadge" class="live-badge">● Live</span>
      <span id="generatedAt">Loading…</span>
    </div>
    <div id="trendRangePills" class="range-pills" role="group" aria-label="Time range">
      <button type="button" class="range-pill" data-days="7">7D</button>
      <button type="button" class="range-pill is-active" data-days="14">14D</button>
      <button type="button" class="range-pill" data-days="30">1M</button>
      <button type="button" class="range-pill" data-days="180">6M</button>
    </div>
    <div class="cal-popover-anchor" id="calPopoverAnchor">
      <button id="calTriggerBtn" type="button" class="cal-trigger-btn" aria-expanded="false" aria-controls="calendar">
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h18"/></svg>
        <span id="calTriggerText">Pick date</span>
        <svg class="cal-trigger-chevron" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
      </button>
      <div id="calendar" class="chart-card scn-cal-card">
        <div class="scn-cal-topbar">
          <select id="calLocaleSelect" class="scn-cal-locale" aria-label="Calendar language">
            <option value="en-US" selected>English</option>
            <option value="ar-SA">Arabic (العربية)</option>
            <option value="he-IL">Hebrew (עברית)</option>
          </select>
        </div>
        <div id="calSurface" class="scn-cal-surface" dir="ltr">
          <div id="calHeader" class="scn-cal-header"></div>
          <div id="calWeekdays" class="scn-cal-weekdays"></div>
          <div id="calGrid" class="scn-cal-grid"></div>
        </div>
        <div id="calStaleNote" class="cal-stale" style="display:none"></div>
      </div>
    </div>
    <button id="trendResetBtn" type="button" class="scn-reset-btn" style="display:none">Reset</button>
  </div>
</header>
<div id="degradedBanner"></div>
<div id="errorBanner"></div>
<main>
  <div class="cards" id="summaryCards" data-section="overview tokens"></div>
  <div id="liveDelta" class="live-delta hidden" aria-live="polite"></div>

  <div id="antigravityCard" class="section-card" data-section="overview tokens">
    <div class="section-head" style="margin-bottom:10px">
      <div>
        <h2 class="section-title">Antigravity quota</h2>
        <span id="agySubtitle" class="section-sub">Loading account quota…</span>
      </div>
      <div style="display:flex;align-items:center;gap:8px">
        <span id="agyUpdated" class="section-sub" style="margin:0"></span>
        <button id="agyRefreshBtn" type="button" class="scn-reset-btn">Refresh</button>
      </div>
    </div>
    <div id="agyBody" class="agy-grid"></div>
  </div>

  <div id="orchestrationSection" class="flow-layout" data-section="overview flow">
    <div class="section-card flow-main-card">
      <div class="section-head">
        <div>
          <h2 class="section-title">Orchestration flow</h2>
          <span id="flowSubLabel" class="section-sub">Parent conductors → delegated subagents · click any node to inspect</span>
        </div>
        <div id="flowWindowPills" class="range-pills" role="group" aria-label="Orchestration window">
          <button type="button" class="range-pill" data-mins="15">15m</button>
          <button type="button" class="range-pill" data-mins="60">1h</button>
          <button type="button" class="range-pill" data-mins="1440">24h</button>
          <button type="button" class="range-pill is-active" data-mins="0">All</button>
        </div>
      </div>
      <div id="flowCanvas" class="flow-canvas">
        <svg id="flowSvg" class="flow-svg"></svg>
      </div>
    </div>

    <div class="fleet-side">
      <div class="section-card">
        <div class="section-head" style="margin-bottom:10px">
          <h2 class="section-title">Fleet health</h2>
          <span id="fleetHealthBadge" class="section-sub" style="margin:0">Live</span>
        </div>
        <div class="fleet-gauge-row">
          <svg id="fleetGaugeSvg" width="76" height="46" viewBox="0 0 76 46"></svg>
          <div>
            <div id="fleetHealthStatus" class="fleet-status-big" style="color:#34d399">HEALTHY</div>
            <div id="fleetHealthSub" class="section-sub" style="margin:2px 0 0">Calculating…</div>
          </div>
        </div>
        <div id="fleetHealthBars" class="fleet-health-rows" style="margin-top:10px"></div>
      </div>

      <div class="section-card">
        <div class="section-head" style="margin-bottom:10px">
          <h2 class="section-title">Live activity</h2>
          <span class="section-sub" style="margin:0">Recent completions &amp; dispatches</span>
        </div>
        <div id="liveActivityFeed" class="activity-feed"></div>
      </div>
    </div>
  </div>

  <div class="token-usage-row" data-section="overview tokens">
    <div id="linechart" class="chart-card token-usage-chart">
      <div class="token-usage-header">
        <div>
          <h2 class="section-title">Token usage</h2>
          <span id="trendRangeLabel" class="token-usage-range"></span>
        </div>
        <div class="legend" id="trendLegend"></div>
      </div>
      <div class="live-chart-wrap">
        <svg id="trendSvg" viewBox="0 0 760 250" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Daily token usage stacked bar chart"></svg>
        <div id="trendTooltip" class="chart-tooltip"></div>
      </div>
    </div>

    <div id="livemonitor" class="chart-card live-now-card">
      <div class="live-now-top">
        <h2 class="section-title">Live now</h2>
        <span class="section-sub" style="margin:0">last 15 min</span>
      </div>
      <div class="live-now-kpis">
        <div>
          <div id="liveTotalRate" class="live-now-val">0</div>
          <div class="live-now-sub">tokens / min now</div>
        </div>
        <div>
          <div id="liveTotalAccrued" class="live-now-val">0</div>
          <div class="live-now-sub">since page load</div>
        </div>
      </div>
      <div class="live-chart-wrap">
        <svg id="livemonitorSvg" viewBox="0 0 310 92" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Live token burst chart"></svg>
        <div id="livemonitorTooltip" class="chart-tooltip"></div>
      </div>
      <div id="livemonitorLegend" style="display:none"></div>
      <div class="running-head">Running sessions</div>
      <div id="liveRunningList" class="running-list"></div>
    </div>
  </div>

  <div id="dayDetail" class="day-detail" style="display:none"></div>

  <div class="section-card" data-section="overview models">
    <div class="section-head">
      <h2 class="section-title">Models</h2>
      <span id="modelsSubLabel" class="section-sub" style="margin:0">All-time totals, sorted by share</span>
    </div>
    <div id="tierStrip" class="tier-strip"></div>
    <div class="table-wrap">
      <table id="modelsTable">
        <thead><tr><th>Model</th><th>Share of tokens</th><th class="num">Total</th><th class="num">Input</th><th class="num">Output</th><th class="num">Sessions</th><th class="num">Calls</th><th class="num">14-day trend</th><th class="num">Last seen</th></tr></thead>
        <tbody id="modelsBody"></tbody>
      </table>
    </div>
  </div>

  <div id="observabilitySection" class="obs-grid" data-section="overview models">
    <div class="section-card">
      <div class="section-head" style="margin-bottom:10px">
        <h2 class="section-title">Top tools used</h2>
        <span id="obsCacheLabel" class="section-sub" style="margin:0">14-day tool activity</span>
      </div>
      <div id="obsToolsList" class="obs-list"></div>
    </div>
    <div class="section-card">
      <div class="section-head" style="margin-bottom:10px">
        <h2 class="section-title">Hotspot files &amp; fleet insights</h2>
        <span class="section-sub" style="margin:0">Tier distribution · tool caps · retries</span>
      </div>
      <div id="fleetInsights" class="fleet-insights"></div>
      <div id="obsFilesList" class="obs-list"></div>
    </div>
  </div>

  <div class="section-card" data-section="overview sessions">
    <div class="section-head">
      <div>
        <h2 id="sessionsHeading" class="section-title">Sessions</h2>
        <span id="sessionsSubLabel" class="section-sub">Click any session to inspect turns &amp; context</span>
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <div id="sessionViewPills" class="range-pills" role="group" aria-label="Session view mode">
          <button type="button" class="range-pill is-active" data-view="tree">Tree</button>
          <button type="button" class="range-pill" data-view="flat">Flat</button>
        </div>
        <div id="sessionSourcePills" class="range-pills" role="group" aria-label="Filter sessions by source"></div>
      </div>
    </div>
    <div class="table-wrap">
      <table id="sessionsTable">
        <thead><tr><th>Session</th><th>Source</th><th>Model</th><th class="num">Input</th><th class="num">Output</th><th class="num">Total</th><th class="num">Calls / Cache</th><th>Health</th><th class="num">Time</th></tr></thead>
        <tbody id="sessionsBody"></tbody>
      </table>
    </div>
  </div>
</main>
<div id="drawerBackdrop" class="drawer-backdrop"></div>
<aside id="sessionDrawer" class="session-drawer" aria-label="Session inspector">
  <div class="drawer-head">
    <div>
      <h2 id="drawerTitle" class="section-title">Session</h2>
      <span id="drawerSub" class="section-sub"></span>
    </div>
    <button id="drawerCloseBtn" type="button" class="scn-reset-btn">Close</button>
  </div>
  <div id="drawerBody" class="drawer-body"></div>
</aside>
<footer>Refreshes every 5 s · unified local agent telemetry &amp; quota</footer>
</div>
</div>
<script>
(function () {
  const $ = (id) => document.getElementById(id);
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const PALETTE = ['#5b9bf5', '#f59e0b', '#34d399', '#f472b6', '#a78bfa', '#22d3ee', '#f87171', '#facc15', '#4ade80', '#fb923c', '#94a3b8', '#c084fc'];
  const OTHER_COLOR = '#94a3b8';
  const DAY_MS = 24 * 60 * 60 * 1000;
  let prevSummary = null;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgEl(name, attrs, text) {
    const node = document.createElementNS(SVG_NS, name);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, String(v));
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function fmtTokens(v) {
    const n = Number(v);
    if (!isFinite(n)) return '0';
    const a = Math.abs(n);
    if (a < 1000) return String(Math.trunc(n));
    if (a < 1000000) return (n / 1000).toFixed(1) + 'K';
    if (a < 1000000000) return (n / 1000000).toFixed(1) + 'M';
    return (n / 1000000000).toFixed(1) + 'B';
  }

  function fmtCost(v) {
    const n = Number(v);
    if (!isFinite(n)) return '$0.00';
    return '$' + n.toFixed(2);
  }

  function fmtDeltaTokens(v) {
    const n = Number(v);
    if (!isFinite(n) || n === 0) return '';
    const sign = n > 0 ? '+' : '−';
    return sign + fmtTokens(Math.abs(n));
  }

  function fmtDeltaCost(v) {
    const n = Number(v);
    if (!isFinite(n) || n === 0) return '';
    const sign = n > 0 ? '+' : '−';
    return sign + '$' + Math.abs(n).toFixed(2);
  }

  function fmtDeltaCount(v) {
    const n = Number(v);
    if (!isFinite(n) || n === 0) return '';
    return (n > 0 ? '+' : '−') + Math.abs(Math.trunc(n));
  }

  function fmtDateKey(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return y + '-' + m + '-' + day;
  }

  let trendRangeDays = 14;

  function lastNDays(n, endDateStr) {
    let anchor = new Date();
    if (endDateStr) {
      const parts = String(endDateStr).split('-').map(Number);
      if (parts.length === 3 && parts[0] && parts[1] && parts[2]) {
        anchor = new Date(parts[0], parts[1] - 1, parts[2]);
      }
    }
    const out = [];
    for (let i = n - 1; i >= 0; i--) {
      const d = new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate() - i);
      out.push(fmtDateKey(d));
    }
    return out;
  }

  function datesBetween(startStr, endStr) {
    const p1 = String(startStr).split('-').map(Number);
    const p2 = String(endStr).split('-').map(Number);
    const d1 = new Date(p1[0], p1[1] - 1, p1[2]);
    const d2 = new Date(p2[0], p2[1] - 1, p2[2]);
    const out = [];
    for (let d = new Date(d1); d <= d2; d.setDate(d.getDate() + 1)) {
      out.push(fmtDateKey(d));
    }
    return out;
  }

  function last14Days(endDateStr) {
    return lastNDays(14, endDateStr);
  }

  function relTime(iso) {
    if (!iso) return '—';
    const d = new Date(String(iso).replace(' ', 'T'));
    if (isNaN(d.getTime())) return String(iso);
    const diff = (Date.now() - d.getTime()) / 1000;
    if (diff < 0) return 'just now';
    if (diff < 60) return Math.floor(diff) + 's ago';
    if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
    if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
    return Math.floor(diff / 86400) + 'd ago';
  }

  function modelIndexMap(models) {
    const map = new Map();
    (models || []).forEach((m, i) => map.set(m.model, i));
    return map;
  }

  function colorFor(model, indexMap) {
    const i = indexMap.has(model) ? indexMap.get(model) : 0;
    return PALETTE[i % PALETTE.length];
  }

  function seriesFor(model, dates, byDateModel) {
    return dates.map((d) => {
      const m = byDateModel.get(d);
      return m ? (m.get(model) || 0) : 0;
    });
  }

  const TIER_META = {
    tiny: { label: 'tiny', color: '#f59e0b' },
    fast: { label: 'fast', color: '#34d399' },
    standard: { label: 'standard', color: '#5b9bf5' },
    deep: { label: 'deep', color: '#a78bfa' },
  };

  function tierForModel(model) {
    const m = String(model || '').toLowerCase();
    if (!m) return 'standard';
    if (m.includes('mini') || m.includes('nano') || m.includes('haiku')) return 'tiny';
    if (m.includes('flash') || m.includes('air') || m.includes('bolt') || m.includes('qwen4') || m.includes('a3b')) return 'fast';
    if (m.includes('max') || m.includes('pro') || m.includes('atlas') || m.includes('opus')) return 'deep';
    return 'standard';
  }

  function renderTierStrip(models, totalAll) {
    const strip = $('tierStrip');
    if (!strip) return;
    strip.textContent = '';
    const totals = { tiny: 0, fast: 0, standard: 0, deep: 0 };
    for (const m of models || []) {
      const t = tierForModel(m.model);
      totals[t] += Number(m.total_tokens) || 0;
    }
    const bar = el('div', 'tier-bar');
    const leg = el('div', 'tier-legend');
    const denom = totalAll > 0 ? totalAll : 1;
    for (const key of ['tiny', 'fast', 'standard', 'deep']) {
      const val = totals[key];
      const pct = (val / denom) * 100;
      if (val > 0) {
        const seg = el('div', 'tier-seg');
        seg.style.width = Math.max(1, pct).toFixed(1) + '%';
        seg.style.backgroundColor = TIER_META[key].color;
        bar.appendChild(seg);
      }
      const item = el('span');
      const dot = el('span', 'kpi-dot');
      dot.style.backgroundColor = TIER_META[key].color;
      item.appendChild(dot);
      item.appendChild(document.createTextNode(key + ' ' + Math.round(pct) + '% (' + fmtTokens(val) + ')'));
      leg.appendChild(item);
    }
    strip.appendChild(bar);
    strip.appendChild(leg);
  }

  function renderFleetInsights(sessions) {
    const box = $('fleetInsights');
    if (!box) return;
    box.textContent = '';
    const list = sessions || [];
    if (!list.length) return;
    const subs = list.filter((s) => (s.source || '').toLowerCase() === 'subagent');
    const tinySubs = subs.filter((s) => tierForModel(s.model) === 'tiny');
    const overTools = list.filter((s) => (s.tool_call_count || 0) > 40);
    const highCtx = list.filter((s) => (s.input_tokens || 0) > 50000);
    const bullets = [];
    if (subs.length > 0 && tinySubs.length === subs.length) {
      bullets.push('All ' + subs.length + ' subagents ran on tiny tier — consider routing heavy tasks to fast/standard');
    } else if (subs.length > 0) {
      bullets.push(tinySubs.length + ' of ' + subs.length + ' subagents ran on tiny tier');
    }
    if (overTools.length > 0) {
      bullets.push(overTools.length + ' session' + (overTools.length > 1 ? 's' : '') + ' exceeded the 40-tool cap');
    }
    if (highCtx.length > 0) {
      bullets.push(highCtx.length + ' session' + (highCtx.length > 1 ? 's' : '') + ' had >50K input tokens — compact briefs recommended');
    }
    for (const txt of bullets.slice(0, 3)) {
      box.appendChild(el('div', 'fleet-bullet', '• ' + txt));
    }
  }

  function renderSummary(summary, sessions, trendRows) {
    const prev = prevSummary;
    const box = $('summaryCards');
    box.textContent = '';

    const inTok = Number(summary.input_tokens) || 0;
    const outTok = Number(summary.output_tokens) || 0;
    const totalTok = Number(summary.total_tokens) || 0;
    const inPct = (inTok + outTok) > 0 ? (inTok / (inTok + outTok)) * 100 : 100;

    // Card 1: Tokens (with input/output split bar)
    const c1 = el('div', 'card');
    c1.appendChild(el('div', 'label', 'Tokens · all time'));
    c1.appendChild(el('div', 'value', fmtTokens(totalTok)));
    const splitBar = el('div', 'kpi-split-bar');
    const splitIn = el('div', 'kpi-split-in');
    splitIn.style.width = inPct.toFixed(1) + '%';
    const splitOut = el('div', 'kpi-split-out');
    splitOut.style.width = (100 - inPct).toFixed(1) + '%';
    splitBar.appendChild(splitIn);
    splitBar.appendChild(splitOut);
    c1.appendChild(splitBar);
    const splitLeg = el('div', 'kpi-split-legend');
    const legIn = el('span');
    const dotIn = el('span', 'kpi-dot');
    dotIn.style.backgroundColor = '#5b9bf5';
    legIn.appendChild(dotIn);
    legIn.appendChild(document.createTextNode(fmtTokens(inTok) + ' input'));
    const legOut = el('span');
    const dotOut = el('span', 'kpi-dot');
    dotOut.style.backgroundColor = '#f59e0b';
    legOut.appendChild(dotOut);
    legOut.appendChild(document.createTextNode(fmtTokens(outTok) + ' output'));
    splitLeg.appendChild(legIn);
    splitLeg.appendChild(legOut);
    c1.appendChild(splitLeg);
    box.appendChild(c1);

    // Card 2: Cache reads
    const cacheRead = Number(summary.cache_read_tokens) || 0;
    const cacheWrite = Number(summary.cache_write_tokens) || 0;
    const ratio = inTok > 0 ? (cacheRead / inTok).toFixed(1) + '× the uncached prompt volume' : 'cache hit volume';
    const c2 = el('div', 'card');
    c2.appendChild(el('div', 'label', 'Cache reads'));
    c2.appendChild(el('div', 'value', fmtTokens(cacheRead)));
    c2.appendChild(el('div', 'sub-strong', ratio));
    c2.appendChild(el('div', 'sub', fmtTokens(cacheWrite) + ' cache writes recorded'));
    box.appendChild(c2);

    // Card 3: Sessions
    const todayStr = fmtDateKey(new Date());
    const startedToday = (sessions || []).filter((s) => s && s.started_at_iso && String(s.started_at_iso).slice(0, 10) === todayStr).length;
    const c3 = el('div', 'card');
    c3.appendChild(el('div', 'label', 'Sessions'));
    c3.appendChild(el('div', 'value', String(summary.sessions || 0)));
    const runLine = el('div', 'sub-strong');
    runLine.appendChild(el('span', 'kpi-live-dot'));
    runLine.appendChild(document.createTextNode(String(summary.active_sessions || 0) + ' running now'));
    c3.appendChild(runLine);
    c3.appendChild(el('div', 'sub', startedToday + ' started today'));
    box.appendChild(c3);

    // Card 4: Today so far
    const fullByDateModel = calRows.length ? mergedTrendByDateModel(trendRows || []) : buildByDateModel(trendRows || []);
    const yestD = new Date();
    yestD.setDate(yestD.getDate() - 1);
    const yestStr = fmtDateKey(yestD);
    const sumMap = (m) => {
      if (!m) return 0;
      let s = 0;
      for (const v of m.values()) s += v;
      return s;
    };
    const todayTot = sumMap(fullByDateModel.get(todayStr));
    const yestTot = sumMap(fullByDateModel.get(yestStr));
    let vsYest = 'no data yesterday';
    if (yestTot > 0) {
      const pct = Math.round(((todayTot - yestTot) / yestTot) * 100);
      vsYest = (pct >= 0 ? '+' : '') + pct + '% vs yesterday (' + fmtTokens(yestTot) + ')';
    }
    const costVal = Number(summary.estimated_cost_usd) || 0;
    const c4 = el('div', 'card');
    c4.appendChild(el('div', 'label', 'Today so far'));
    c4.appendChild(el('div', 'value', fmtTokens(todayTot)));
    c4.appendChild(el('div', 'sub-strong', vsYest));
    c4.appendChild(el('div', 'sub', 'Est. cost ' + fmtCost(costVal) + (costVal === 0 ? ' · all models free' : '')));
    box.appendChild(c4);

    const live = $('liveDelta');
    live.textContent = '';
    if (prev) {
      const dTokens = totalTok - (Number(prev.total_tokens) || 0);
      const dSessions = (Number(summary.sessions) || 0) - (Number(prev.sessions) || 0);
      const parts = [];
      if (dTokens !== 0) parts.push([fmtDeltaTokens(dTokens), 'tokens']);
      if (dSessions !== 0) parts.push([fmtDeltaCount(dSessions), Math.abs(dSessions) === 1 ? 'session' : 'sessions']);
      if (parts.length) {
        live.appendChild(document.createTextNode('Since last refresh: '));
        for (let i = 0; i < parts.length; i++) {
          if (i > 0) live.appendChild(document.createTextNode(' · '));
          const strong = document.createElement('strong');
          strong.textContent = parts[i][0];
          live.appendChild(strong);
          live.appendChild(document.createTextNode(' ' + parts[i][1]));
        }
      }
    }
    prevSummary = JSON.parse(JSON.stringify(summary || {}));
  }

  function renderModels(models, indexMap, dates, byDateModel, totalAll) {
    renderTierStrip(models, totalAll);
    const body = $('modelsBody');
    body.textContent = '';
    for (const m of models || []) {
      const tr = el('tr');
      const color = colorFor(m.model, indexMap);
      const tdName = el('td', 'name');
      const dot = el('span');
      dot.style.display = 'inline-block';
      dot.style.width = '8px';
      dot.style.height = '8px';
      dot.style.borderRadius = '2px';
      dot.style.marginRight = '8px';
      dot.style.verticalAlign = 'middle';
      dot.style.backgroundColor = color;
      tdName.appendChild(dot);
      tdName.appendChild(document.createTextNode(m.model || ''));
      tr.appendChild(tdName);

      const share = totalAll > 0 ? (m.total_tokens / totalAll) : 0;
      const tdShare = el('td');
      const shareWrap = el('div', 'share-wrap');
      const shareBar = el('div', 'share-bar');
      const shareFill = el('div', 'share-fill');
      shareFill.style.width = (share * 100).toFixed(1) + '%';
      shareFill.style.backgroundColor = color;
      shareBar.appendChild(shareFill);
      shareWrap.appendChild(shareBar);
      const pctNum = share * 100;
      shareWrap.appendChild(el('span', 'share-pct', (pctNum >= 1 ? Math.round(pctNum) : pctNum.toFixed(1)) + '%'));
      tdShare.appendChild(shareWrap);
      tr.appendChild(tdShare);

      const tdTot = el('td', 'num', fmtTokens(m.total_tokens));
      tdTot.style.fontWeight = '650';
      tr.appendChild(tdTot);
      tr.appendChild(el('td', 'num muted', fmtTokens(m.input_tokens)));
      tr.appendChild(el('td', 'num muted', fmtTokens(m.output_tokens)));
      tr.appendChild(el('td', 'num muted', String(m.sessions)));
      tr.appendChild(el('td', 'num muted', String(m.api_calls)));
      const tdSpark = el('td', 'num');
      tdSpark.appendChild(sparklineFor(m.model, dates, byDateModel, color));
      tr.appendChild(tdSpark);
      tr.appendChild(el('td', 'rel num', relTime(m.last_seen_iso)));
      body.appendChild(tr);
    }
    if (!models || models.length === 0) {
      const tr = el('tr');
      tr.appendChild(el('td', 'name', 'No model usage recorded yet'));
      for (let i = 0; i < 8; i++) tr.appendChild(el('td', null, ''));
      body.appendChild(tr);
    }
  }

  function sparklineFor(model, dates, byDateModel, color) {
    const w = 96, h = 28, pad = 3;
    const values = seriesFor(model, dates, byDateModel);
    const maxV = Math.max(1, ...values);
    const step = (w - pad * 2) / (values.length - 1 || 1);
    const pts = values.map((v, i) => [pad + i * step, pad + (h - pad * 2) * (1 - v / maxV)]);
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'sparkline');
    svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
    svg.setAttribute('width', String(w));
    svg.setAttribute('height', String(h));
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('aria-hidden', 'true');
    // soft area under the line
    let area = 'M ' + pts[0][0].toFixed(2) + ' ' + h;
    for (const p of pts) area += ' L ' + p[0].toFixed(2) + ' ' + p[1].toFixed(2);
    area += ' L ' + pts[pts.length - 1][0].toFixed(2) + ' ' + h + ' Z';
    const areaPath = document.createElementNS(SVG_NS, 'path');
    areaPath.setAttribute('d', area);
    areaPath.setAttribute('fill', color);
    areaPath.setAttribute('opacity', '0.14');
    svg.appendChild(areaPath);
    const poly = document.createElementNS(SVG_NS, 'polyline');
    poly.setAttribute('points', pts.map((p) => p[0].toFixed(2) + ',' + p[1].toFixed(2)).join(' '));
    poly.setAttribute('fill', 'none');
    poly.setAttribute('stroke', color);
    poly.setAttribute('stroke-width', '1.6');
    poly.setAttribute('stroke-linecap', 'round');
    poly.setAttribute('stroke-linejoin', 'round');
    svg.appendChild(poly);
    for (const p of pts) {
      const c = document.createElementNS(SVG_NS, 'circle');
      c.setAttribute('cx', p[0].toFixed(2));
      c.setAttribute('cy', p[1].toFixed(2));
      c.setAttribute('r', '1.6');
      c.setAttribute('fill', color);
      svg.appendChild(c);
    }
    return svg;
  }

  function buildByDateModel(rows) {
    const byDateModel = new Map();
    for (const r of rows || []) {
      if (!r || !r.date || !r.model) continue;
      if (!byDateModel.has(r.date)) byDateModel.set(r.date, new Map());
      const mm = byDateModel.get(r.date);
      mm.set(r.model, (mm.get(r.model) || 0) + (Number(r.total_tokens) || 0));
    }
    return byDateModel;
  }

  function mergedTrendByDateModel(trendRows) {
    const combined = buildByDateModel(calRows);
    const recent = buildByDateModel(trendRows);
    for (const [d, m] of recent) {
      combined.set(d, m);
    }
    return combined;
  }

  const hiddenTrendModels = new Set();
  let lastTrendArgs = null;

  function renderTrend(rows, models, byDateModel) {
    lastTrendArgs = [rows, models, byDateModel];
    const svg = $('trendSvg');
    const legend = $('trendLegend');
    const rangeLabel = $('trendRangeLabel');
    const resetBtn = $('trendResetBtn');
    const tooltip = $('trendTooltip');
    svg.textContent = '';
    legend.textContent = '';
    if (tooltip) tooltip.style.display = 'none';

    const todayStr = fmtDateKey(new Date());
    const isCustomRange = !!(rangeStart && rangeEnd);
    const activeEnd = isCustomRange ? rangeEnd : (selectedDate || todayStr);
    const dates = isCustomRange ? datesBetween(rangeStart, rangeEnd) : lastNDays(trendRangeDays, activeEnd);
    const rangeNames = { 7: '7-day window', 14: '14-day window', 30: '1-month window', 180: '6-month window' };
    if (rangeLabel) {
      if (isCustomRange) {
        rangeLabel.textContent = dates[0] + ' → ' + dates[dates.length - 1] + ' (' + dates.length + ' days selected)';
      } else {
        rangeLabel.textContent = dates[0] + ' → ' + dates[dates.length - 1] + (activeEnd === todayStr ? ' (' + (rangeNames[trendRangeDays] || (trendRangeDays + ' days')) + ')' : ' (selected: ' + activeEnd + ')');
      }
    }
    if (resetBtn) {
      resetBtn.style.display = (isCustomRange || activeEnd !== todayStr) ? 'inline-block' : 'none';
    }

    const fullByDateModel = calRows.length ? mergedTrendByDateModel(rows) : (byDateModel || buildByDateModel(rows));
    const windowByDateModel = new Map();
    for (const d of dates) {
      if (fullByDateModel.has(d)) windowByDateModel.set(d, fullByDateModel.get(d));
    }

    const indexMap = modelIndexMap(models);

    // rank models by total tokens in the selected 14-day window
    const modelTotals = new Map();
    for (const [, m] of windowByDateModel) {
      for (const [model, v] of m) {
        modelTotals.set(model, (modelTotals.get(model) || 0) + v);
      }
    }
    const orderIndex = new Map();
    (models || []).forEach((m, i) => orderIndex.set(m.model, i));
    const ranked = [...modelTotals.entries()].sort((a, b) =>
      (b[1] - a[1]) || ((orderIndex.get(a[0]) ?? 99) - (orderIndex.get(b[0]) ?? 99)));
    const topNames = ranked.slice(0, 5).map(([n]) => n);
    const otherNames = ranked.slice(5).map(([n]) => n);

    const seriesMeta = topNames.map((name) => ({
      key: name,
      label: name,
      color: colorFor(name, indexMap),
      total: modelTotals.get(name) || 0,
      hidden: hiddenTrendModels.has(name),
    }));
    const otherTotal = otherNames.reduce((sum, n) => sum + (modelTotals.get(n) || 0), 0);
    if (otherNames.length) {
      seriesMeta.push({
        key: '__other__',
        label: 'other',
        color: OTHER_COLOR,
        total: otherTotal,
        hidden: hiddenTrendModels.has('__other__'),
      });
    }

    const seriesData = seriesMeta.map((s) => dates.map((d) => {
      const m = windowByDateModel.get(d);
      if (!m) return 0;
      if (s.key === '__other__') {
        let sum = 0;
        for (const n of otherNames) sum += (m.get(n) || 0);
        return sum;
      }
      return m.get(s.key) || 0;
    }));

    for (const s of seriesMeta) {
      const item = el('button', 'item' + (s.hidden ? ' is-hidden' : ''));
      item.type = 'button';
      const dot = el('span', 'dot');
      dot.style.backgroundColor = s.color;
      item.appendChild(dot);
      item.appendChild(el('span', null, s.label));
      item.appendChild(el('span', 'total', fmtTokens(s.total)));
      item.addEventListener('click', () => {
        if (hiddenTrendModels.has(s.key)) hiddenTrendModels.delete(s.key);
        else hiddenTrendModels.add(s.key);
        if (lastTrendArgs) renderTrend(...lastTrendArgs);
      });
      legend.appendChild(item);
    }

    if (seriesData.length === 0 || !seriesData.some((arr) => arr.some((v) => v > 0))) {
      svg.appendChild(svgEl('text', { x: 380, y: 132, 'text-anchor': 'middle', fill: '#8b98b0', 'font-size': 13 }, 'No usage data for ' + dates[0] + ' → ' + dates[dates.length - 1]));
      return;
    }

    const visibleIndices = seriesMeta.map((s, i) => (s.hidden ? -1 : i)).filter((i) => i >= 0);
    const W = 760, H = 250, padL = 48, padR = 12, padTop = 24, padBottom = 28;
    const innerW = W - padL - padR;
    const innerH = H - padTop - padBottom;
    const dayTotals = dates.map((_, i) => visibleIndices.reduce((sum, idx) => sum + (seriesData[idx][i] || 0), 0));
    const rawMax = Math.max(1, ...dayTotals);
    const maxVal = niceCeil(rawMax, 3);
    const slot = innerW / dates.length;
    const barW = Math.max(4, Math.min(34, slot * 0.62));
    const xAt = (i) => padL + slot * (i + 0.5);
    const yAt = (v) => padTop + innerH * (1 - v / maxVal);
    const baseY = yAt(0);
    const ticks = [0, 1 / 3, 2 / 3, 1].map((f) => maxVal * f);

    // horizontal dashed gridlines + y labels
    for (const t of ticks) {
      const y = yAt(t);
      const isZero = t === 0;
      svg.appendChild(svgEl('line', {
        x1: padL, y1: y, x2: W - padR, y2: y,
        stroke: 'rgba(148, 163, 184, 0.12)',
        'stroke-width': 1,
        'stroke-dasharray': isZero ? '' : '3 3',
        opacity: isZero ? 0.9 : 0.7,
      }));
      svg.appendChild(svgEl('text', { x: padL - 10, y: y + 3.5, 'text-anchor': 'end', fill: '#8b98b0', 'font-size': 10 }, fmtAxisTokens(t)));
    }

    // highlight selected date column
    const selIdx = dates.indexOf(activeEnd);
    if (selIdx >= 0) {
      const colW = Math.max(barW + 10, Math.min(slot - 2, barW + 14));
      svg.appendChild(svgEl('rect', {
        x: (xAt(selIdx) - colW / 2).toFixed(2),
        y: padTop - 16,
        width: colW.toFixed(2),
        height: (innerH + 16).toFixed(2),
        rx: 6,
        fill: 'rgba(148, 163, 184, 0.04)',
        stroke: 'rgba(148, 163, 184, 0.25)',
        'stroke-width': 1,
      }));
    }

    // x labels (Mon DD format, thinned when > 16 days)
    const fmtShortDate = (iso) => {
      const p = iso.split('-').map(Number);
      return new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
    };
    const labelStep = dates.length <= 16 ? 1 : Math.ceil(dates.length / 8);
    for (let i = 0; i < dates.length; i++) {
      const isSel = i === selIdx;
      const showLabel = isSel || (i % labelStep === 0) || (i === dates.length - 1);
      if (!showLabel) continue;
      svg.appendChild(svgEl('text', {
        x: xAt(i),
        y: H - 8,
        'text-anchor': 'middle',
        fill: isSel ? '#f1f5f9' : '#8b98b0',
        'font-weight': isSel ? '650' : '400',
        'font-size': 9.5,
      }, fmtShortDate(dates[i])));
    }

    // stacked bars: 'other' at bottom, top models stacked above
    const stackOrder = [...visibleIndices];
    stackOrder.sort((a, b) => (seriesMeta[a].key === '__other__' ? 0 : 1) - (seriesMeta[b].key === '__other__' ? 0 : 1));

    for (let i = 0; i < dates.length; i++) {
      let acc = 0;
      const bx = xAt(i) - barW / 2;
      const nonZero = stackOrder.filter((idx) => (seriesData[idx][i] || 0) > 0);
      nonZero.forEach((idx, pos) => {
        const val = seriesData[idx][i] || 0;
        const yBottom = yAt(acc);
        const yTop = yAt(acc + val);
        const h = Math.max(1.5, yBottom - yTop);
        const isTop = pos === nonZero.length - 1;
        svg.appendChild(svgEl('rect', {
          x: bx.toFixed(2),
          y: yTop.toFixed(2),
          width: barW.toFixed(2),
          height: h.toFixed(2),
          rx: isTop ? 3 : 0,
          fill: seriesMeta[idx].color,
        }));
        acc += val;
      });
      if (acc > 0 && dates.length <= 31) {
        svg.appendChild(svgEl('text', {
          x: xAt(i).toFixed(2),
          y: (yAt(acc) - 5).toFixed(2),
          'text-anchor': 'middle',
          fill: i === selIdx ? '#f1f5f9' : '#8b98b0',
          'font-size': 9,
          'font-weight': i === selIdx ? '650' : '500',
          'font-variant-numeric': 'tabular-nums',
        }, fmtAxisTokens(acc)));
      }
    }

    // interactive hover + click-to-select bar overlay
    const hoverHighlight = svgEl('rect', {
      x: 0, y: padTop - 4, width: Math.max(barW + 6, slot).toFixed(2), height: innerH + 4,
      rx: 5, fill: 'rgba(148, 163, 184, 0.07)', visibility: 'hidden',
    });
    svg.appendChild(hoverHighlight);

    const overlay = svgEl('rect', {
      x: padL, y: padTop - 10, width: innerW, height: innerH + 10,
      fill: 'transparent', style: 'cursor: pointer;',
    });

    overlay.addEventListener('mousemove', (e) => {
      const rect = svg.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const svgX = ((e.clientX - rect.left) / rect.width) * W;
      const rawIdx = Math.floor((svgX - padL) / slot);
      const i = Math.max(0, Math.min(dates.length - 1, rawIdx));
      const cx = xAt(i);
      const hlW = Math.max(barW + 6, Math.min(slot, barW + 10));
      hoverHighlight.setAttribute('x', (cx - hlW / 2).toFixed(2));
      hoverHighlight.setAttribute('width', hlW.toFixed(2));
      hoverHighlight.setAttribute('visibility', 'visible');

      const rows = visibleIndices
        .map((idx) => ({ s: seriesMeta[idx], val: seriesData[idx][i] || 0 }))
        .filter((r) => r.val > 0)
        .sort((a, b) => b.val - a.val);

      if (tooltip) {
        tooltip.textContent = '';
        const header = el('div', 'chart-tooltip-time');
        header.appendChild(el('span', null, dates[i]));
        header.appendChild(el('span', null, fmtTokens(dayTotals[i] || 0) + ' total'));
        tooltip.appendChild(header);
        if (rows.length === 0) {
          tooltip.appendChild(el('div', 'muted', 'No usage recorded'));
        } else {
          for (const r of rows) {
            const row = el('div', 'chart-tooltip-row');
            const nameWrap = el('span', 'chart-tooltip-name');
            const sw = el('span', 'chart-tooltip-swatch');
            sw.style.backgroundColor = r.s.color;
            nameWrap.appendChild(sw);
            nameWrap.appendChild(el('span', null, r.s.label));
            row.appendChild(nameWrap);
            row.appendChild(el('span', 'chart-tooltip-val', fmtTokens(r.val)));
            tooltip.appendChild(row);
          }
        }
        tooltip.style.display = 'block';
        const pxX = (cx / W) * rect.width;
        const tipW = tooltip.offsetWidth || 200;
        const left = pxX + tipW + 18 > rect.width ? Math.max(8, pxX - tipW - 14) : pxX + 14;
        tooltip.style.left = left + 'px';
        tooltip.style.top = '10px';
      }
    });

    overlay.addEventListener('mouseleave', () => {
      hoverHighlight.setAttribute('visibility', 'hidden');
      if (tooltip) tooltip.style.display = 'none';
    });

    overlay.addEventListener('click', (e) => {
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const svgX = ((e.clientX - rect.left) / rect.width) * W;
      const rawIdx = Math.floor((svgX - padL) / slot);
      const i = Math.max(0, Math.min(dates.length - 1, rawIdx));
      const clicked = dates[i];
      if (!clicked || clicked > todayStr) return;
      rangeStart = clicked;
      rangeEnd = null;
      selectedDate = clicked;
      renderCalendar();
      renderTrend(lastTrendRows, lastModels);
      loadDay(clicked);
    });

    svg.appendChild(overlay);
  }

  let activeSourceFilter = 'all';
  let sessionViewMode = 'tree';
  let lastRenderedSessions = [];
  let lastSessionIndexMap = new Map();

  function fmtHm(iso) {
    if (!iso) return '—';
    const d = new Date(String(iso).replace(' ', 'T'));
    if (isNaN(d.getTime())) return String(iso).slice(11, 16) || '—';
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  }

  function renderHealthPill(health) {
    const h = health || 'ok';
    const labels = { ok: '● ok', retry: '↻ retry', loop: '⚠ loop', heavy: '⚡ heavy' };
    return el('span', 'health-pill health-' + h, labels[h] || h);
  }

  function renderSessions(sessions, indexMap) {
    if (sessions) lastRenderedSessions = sessions;
    if (indexMap) lastSessionIndexMap = indexMap;
    const all = lastRenderedSessions || [];
    renderFleetInsights(all);
    const idxMap = lastSessionIndexMap || new Map();

    // build source filter pills
    const pillsEl = $('sessionSourcePills');
    if (pillsEl) {
      pillsEl.textContent = '';
      const counts = new Map();
      for (const s of all) {
        const src = (s.source || 'other').toLowerCase();
        counts.set(src, (counts.get(src) || 0) + 1);
      }
      const mkPill = (key, label, count) => {
        const btn = el('button', 'range-pill' + (activeSourceFilter === key ? ' is-active' : ''), label + ' ' + count);
        btn.type = 'button';
        btn.addEventListener('click', () => {
          activeSourceFilter = key;
          renderSessions();
        });
        return btn;
      };
      pillsEl.appendChild(mkPill('all', 'All', all.length));
      for (const [src, cnt] of [...counts.entries()].sort((a, b) => b[1] - a[1])) {
        const nice = src.charAt(0).toUpperCase() + src.slice(1);
        pillsEl.appendChild(mkPill(src, nice, cnt));
      }
    }

    const filtered = activeSourceFilter === 'all'
      ? all
      : all.filter((s) => (s.source || 'other').toLowerCase() === activeSourceFilter);
    const maxTok = Math.max(1, ...filtered.map((s) => Number(s.total_tokens) || 0));

    // build tree ordering (parent followed by its children) when in tree mode
    let displayList = filtered.map((s) => ({ s, isChild: false, childCount: 0 }));
    if (sessionViewMode === 'tree') {
      const byId = new Map(filtered.map((s) => [s.id, s]));
      const childrenOf = new Map();
      const roots = [];
      for (const s of filtered) {
        if (s.parent_session_id && byId.has(s.parent_session_id)) {
          if (!childrenOf.has(s.parent_session_id)) childrenOf.set(s.parent_session_id, []);
          childrenOf.get(s.parent_session_id).push(s);
        } else {
          roots.push(s);
        }
      }
      displayList = [];
      for (const r of roots) {
        const kids = childrenOf.get(r.id) || [];
        displayList.push({ s: r, isChild: false, childCount: kids.length });
        for (const k of kids) {
          displayList.push({ s: k, isChild: true, childCount: 0 });
        }
      }
    }

    const subEl = $('sessionsSubLabel');
    if (subEl) {
      const tot = filtered.reduce((sum, s) => sum + (Number(s.total_tokens) || 0), 0);
      subEl.textContent = filtered.length + ' sessions · ' + fmtTokens(tot) + ' tokens · click any row to inspect';
    }

    const body = $('sessionsBody');
    body.textContent = '';
    for (const entry of displayList) {
      const s = entry.s;
      const tr = el('tr', 'sess-row-click');
      tr.addEventListener('click', () => openSessionDrawer(s.id));
      const color = colorFor(s.model, idxMap);

      const tdId = el('td');
      if (entry.isChild) {
        tdId.style.paddingLeft = '26px';
        tdId.appendChild(el('span', 'tree-child-prefix', '└─'));
      }
      if (s.active) {
        tdId.appendChild(el('span', 'kpi-live-dot'));
      }
      tdId.appendChild(document.createTextNode(s.id || ''));
      if (entry.childCount > 0) {
        tdId.appendChild(el('span', 'sub-badge', '+' + entry.childCount + ' sub'));
      }
      tr.appendChild(tdId);

      const tdSrc = el('td');
      tdSrc.appendChild(el('span', 'source-pill', s.source || '—'));
      tr.appendChild(tdSrc);

      const tdMod = el('td', 'name');
      const mDot = el('span');
      mDot.style.display = 'inline-block';
      mDot.style.width = '7px';
      mDot.style.height = '7px';
      mDot.style.borderRadius = '2px';
      mDot.style.marginRight = '7px';
      mDot.style.verticalAlign = 'middle';
      mDot.style.backgroundColor = color;
      tdMod.appendChild(mDot);
      tdMod.appendChild(document.createTextNode(s.model || ''));
      const tier = tierForModel(s.model);
      tdMod.appendChild(el('span', 'tier-chip tier-' + tier, tier));
      if ((s.tool_call_count || 0) > 40) {
        tdMod.appendChild(el('span', 'cap-badge', (s.tool_call_count) + 't'));
      }
      if ((s.input_tokens || 0) > 50000) {
        tdMod.appendChild(el('span', 'cap-badge', 'high ctx'));
      }
      tr.appendChild(tdMod);

      tr.appendChild(el('td', 'num muted', fmtTokens(s.input_tokens)));
      tr.appendChild(el('td', 'num muted', fmtTokens(s.output_tokens)));

      const tdTot = el('td', 'num');
      const wrap = el('div', 'sess-total-wrap');
      const valSpan = el('span', null, fmtTokens(s.total_tokens));
      valSpan.style.fontWeight = '650';
      const bar = el('span', 'sess-bar');
      const fill = el('span', 'sess-fill');
      fill.style.width = Math.max(2, ((Number(s.total_tokens) || 0) / maxTok) * 100).toFixed(1) + '%';
      fill.style.backgroundColor = color;
      bar.appendChild(fill);
      wrap.appendChild(valSpan);
      wrap.appendChild(bar);
      tdTot.appendChild(wrap);
      tr.appendChild(tdTot);

      const callsStr = (s.api_call_count || 0) + 'c' + (s.cache_hit_pct ? ' · ' + s.cache_hit_pct + '%' : '');
      tr.appendChild(el('td', 'num muted', callsStr));

      const tdHealth = el('td');
      tdHealth.appendChild(renderHealthPill(s.health));
      tr.appendChild(tdHealth);

      const timeStr = s.active ? (fmtHm(s.started_at_iso) + ' → running') : (fmtHm(s.started_at_iso) + ' → ' + fmtHm(s.ended_at_iso));
      tr.appendChild(el('td', s.active ? 'num sess-time-live' : 'num rel', timeStr));
      body.appendChild(tr);
    }
    if (displayList.length === 0) {
      const tr = el('tr');
      tr.appendChild(el('td', 'name muted', 'No sessions recorded for this filter'));
      for (let i = 0; i < 8; i++) tr.appendChild(el('td', null, ''));
      body.appendChild(tr);
    }
  }

  function showError(message) {
    const banner = $('errorBanner');
    banner.textContent = message;
    banner.style.display = 'block';
    $('degradedBanner').style.display = 'none';
  }

  function hideBanners() {
    $('errorBanner').style.display = 'none';
    $('degradedBanner').style.display = 'none';
  }

  function renderFresh(payload) {
    const badge = $('liveBadge');
    const parsed = payload.generated_at ? new Date(String(payload.generated_at).replace(' ', 'T')) : null;
    const fresh = !payload.degraded && parsed && !isNaN(parsed.getTime()) && (Date.now() - parsed.getTime()) < 10000;
    badge.textContent = fresh ? '● LIVE' : '● STALE';
    badge.classList.toggle('fresh', !!fresh);
    badge.classList.toggle('stale', !fresh);
  }

  // ---- live monitor (client-side sampler, 15-minute sliding window) ----
  const LIVE_WINDOW_MS = 15 * 60 * 1000;
  const LIVE_STORAGE_KEY = 'hermes_live_monitor_v1';
  let liveSamples = [];        // [{ t, values: { model: total } }]
  let liveInitial = null;      // { model: total } at first sample after page load

  (function restoreLiveState() {
    try {
      const raw = sessionStorage.getItem(LIVE_STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      const cutoff = Date.now() - LIVE_WINDOW_MS;
      if (Array.isArray(parsed.samples)) {
        liveSamples = parsed.samples.filter((s) => s && typeof s.t === 'number' && s.t >= cutoff && s.values);
      }
      if (parsed.initial && typeof parsed.initial === 'object' && liveSamples.length > 0) {
        liveInitial = parsed.initial;
      }
    } catch (_) { /* ignore storage errors */ }
  })();

  function recordLiveSample(models) {
    const now = Date.now();
    const values = {};
    for (const m of models || []) {
      if (!m || !m.model) continue;
      values[m.model] = Number(m.total_tokens) || 0;
    }
    if (liveInitial === null) liveInitial = Object.assign({}, values);
    for (const [model, v] of Object.entries(values)) {
      if (liveInitial[model] === undefined) liveInitial[model] = v;
    }
    liveSamples.push({ t: now, values });
    const cutoff = now - LIVE_WINDOW_MS;
    liveSamples = liveSamples.filter((s) => s.t >= cutoff);
    // keep only models that still appear in the window
    const keep = new Set();
    for (const s of liveSamples) for (const model of Object.keys(s.values)) keep.add(model);
    for (const model of Object.keys(liveInitial)) {
      if (!keep.has(model)) delete liveInitial[model];
    }
    try {
      sessionStorage.setItem(LIVE_STORAGE_KEY, JSON.stringify({ samples: liveSamples, initial: liveInitial }));
    } catch (_) { /* ignore storage errors */ }
  }

  function liveAccruedAt(model, sample, initial) {
    const v = sample.values[model];
    if (v === undefined) return null;
    const base = initial[model] === undefined ? v : initial[model];
    return Math.max(0, v - base);
  }

  function liveRate(model, samples, initial) {
    const pts = samples.filter((s) => s.values[model] !== undefined);
    if (pts.length < 2) return 0;
    const spanMin = Math.max(0.001, (pts[pts.length - 1].t - pts[0].t) / 60000);
    const first = liveAccruedAt(model, pts[0], initial);
    const last = liveAccruedAt(model, pts[pts.length - 1], initial);
    return Math.max(0, (last - first) / spanMin);
  }

  const hiddenLiveModels = new Set();
  let lastLiveModels = [];
  let liveMode = 'rate';

  function fmtAxisTokens(v) {
    const n = Number(v);
    if (!isFinite(n) || n === 0) return '0';
    if (n >= 1e6) {
      const m = n / 1e6;
      return (Math.abs(m - Math.round(m)) < 0.05 ? Math.round(m) : m.toFixed(1)) + 'M';
    }
    if (n >= 1e3) {
      const k = n / 1e3;
      return (Math.abs(k - Math.round(k)) < 0.05 ? Math.round(k) : k.toFixed(1)) + 'K';
    }
    return String(Math.round(n));
  }

  function niceCeil(val, steps) {
    if (val <= 0) return steps;
    const rawStep = val / steps;
    const pow = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const norm = rawStep / pow;
    let niceNorm = 10;
    if (norm <= 1) niceNorm = 1;
    else if (norm <= 1.5) niceNorm = 1.5;
    else if (norm <= 2) niceNorm = 2;
    else if (norm <= 2.5) niceNorm = 2.5;
    else if (norm <= 3) niceNorm = 3;
    else if (norm <= 4) niceNorm = 4;
    else if (norm <= 5) niceNorm = 5;
    else if (norm <= 7.5) niceNorm = 7.5;
    return niceNorm * pow * steps;
  }

  // Fritsch-Carlson monotone cubic Hermite spline (matches Recharts/d3 curveMonotoneX)
  function monotonePath(pts) {
    const n = pts.length;
    if (n === 0) return '';
    if (n === 1) return 'M' + pts[0][0].toFixed(2) + ',' + pts[0][1].toFixed(2);
    if (n === 2) {
      return 'M' + pts[0][0].toFixed(2) + ',' + pts[0][1].toFixed(2) +
        'L' + pts[1][0].toFixed(2) + ',' + pts[1][1].toFixed(2);
    }
    const dx = new Array(n - 1);
    const dy = new Array(n - 1);
    const m = new Array(n - 1);
    for (let i = 0; i < n - 1; i++) {
      dx[i] = Math.max(0.0001, pts[i + 1][0] - pts[i][0]);
      dy[i] = pts[i + 1][1] - pts[i][1];
      m[i] = dy[i] / dx[i];
    }
    const tangents = new Array(n);
    tangents[0] = m[0];
    tangents[n - 1] = m[n - 2];
    for (let i = 1; i < n - 1; i++) {
      if (m[i - 1] * m[i] <= 0) {
        tangents[i] = 0;
      } else {
        const w1 = 2 * dx[i] + dx[i - 1];
        const w2 = dx[i] + 2 * dx[i - 1];
        tangents[i] = (w1 + w2) / (w1 / m[i - 1] + w2 / m[i]);
      }
    }
    let d = 'M' + pts[0][0].toFixed(2) + ',' + pts[0][1].toFixed(2);
    for (let i = 0; i < n - 1; i++) {
      const seg = dx[i] / 3;
      const cx1 = pts[i][0] + seg;
      const cy1 = pts[i][1] + tangents[i] * seg;
      const cx2 = pts[i + 1][0] - seg;
      const cy2 = pts[i + 1][1] - tangents[i + 1] * seg;
      d += 'C' + cx1.toFixed(2) + ',' + cy1.toFixed(2) + ' ' +
        cx2.toFixed(2) + ',' + cy2.toFixed(2) + ' ' +
        pts[i + 1][0].toFixed(2) + ',' + pts[i + 1][1].toFixed(2);
    }
    return d;
  }

  function areaPath(pts, baselineY) {
    if (pts.length < 2) return '';
    return monotonePath(pts) +
      'L' + pts[pts.length - 1][0].toFixed(2) + ',' + baselineY.toFixed(2) +
      'L' + pts[0][0].toFixed(2) + ',' + baselineY.toFixed(2) + 'Z';
  }

  function fmtClock(ms) {
    const d = new Date(ms);
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }

  function renderLiveMonitor(models, sessions) {
    lastLiveModels = models || lastLiveModels;
    const svg = $('livemonitorSvg');
    const tooltip = $('livemonitorTooltip');
    const totalAccEl = $('liveTotalAccrued');
    const totalRateEl = $('liveTotalRate');
    const runningEl = $('liveRunningList');
    svg.textContent = '';
    if (tooltip) tooltip.style.display = 'none';
    const now = Date.now();
    const windowStart = now - LIVE_WINDOW_MS;
    const initial = liveInitial || {};
    const indexMap = modelIndexMap(models);

    // token accrual since page load per model (latest sample)
    const latest = liveSamples[liveSamples.length - 1];
    const topModels = [];
    if (latest) {
      for (const [model, v] of Object.entries(latest.values)) {
        const acc = Math.max(0, v - (initial[model] === undefined ? v : initial[model]));
        if (acc > 0) topModels.push({ model, accrued: acc, color: colorFor(model, indexMap) });
      }
      topModels.sort((a, b) => b.accrued - a.accrued);
    }

    const totalAccrued = topModels.reduce((sum, m) => sum + m.accrued, 0);
    // instantaneous rate from last 2 samples
    let instRate = 0;
    if (liveSamples.length >= 2) {
      const a = liveSamples[liveSamples.length - 2];
      const b = liveSamples[liveSamples.length - 1];
      const dtMin = Math.max(0.02, (b.t - a.t) / 60000);
      let dTok = 0;
      for (const [model, v] of Object.entries(b.values)) {
        const prevV = a.values[model] !== undefined ? a.values[model] : v;
        dTok += Math.max(0, v - prevV);
      }
      instRate = Math.round(dTok / dtMin);
    }
    if (totalRateEl) totalRateEl.textContent = instRate.toLocaleString();
    if (totalAccEl) totalAccEl.textContent = fmtTokens(totalAccrued);

    // compact smooth area/line graph across 30 buckets (30s each over 15 min)
    const W = 310, H = 96, padL = 4, padR = 6, padTop = 10, padBottom = 18;
    const innerW = W - padL - padR;
    const innerH = H - padTop - padBottom;
    const baseY = padTop + innerH;
    const BUCKETS = 30;
    const bucketMs = LIVE_WINDOW_MS / BUCKETS;
    const buckets = Array.from({ length: BUCKETS }, (_, idx) => ({
      total: 0,
      topModel: null,
      topVal: 0,
      t: windowStart + (idx + 0.5) * bucketMs,
    }));

    for (let i = 1; i < liveSamples.length; i++) {
      const prev = liveSamples[i - 1];
      const curr = liveSamples[i];
      const bIdx = Math.max(0, Math.min(BUCKETS - 1, Math.floor((curr.t - windowStart) / bucketMs)));
      for (const [model, v] of Object.entries(curr.values)) {
        const prevV = prev.values[model] !== undefined ? prev.values[model] : v;
        const delta = Math.max(0, v - prevV);
        if (delta > 0) {
          buckets[bIdx].total += delta;
          if (delta > buckets[bIdx].topVal) {
            buckets[bIdx].topVal = delta;
            buckets[bIdx].topModel = model;
          }
        }
      }
    }

    let peakIdx = -1;
    let peakVal = 0;
    let dominantColor = topModels.length ? topModels[0].color : '#34d399';
    buckets.forEach((b, idx) => {
      if (b.total > peakVal) {
        peakVal = b.total;
        peakIdx = idx;
        if (b.topModel) dominantColor = colorFor(b.topModel, indexMap);
      }
    });

    const maxVal = niceCeil(Math.max(100, peakVal), 2);
    const xAt = (idx) => padL + (idx / (BUCKETS - 1)) * innerW;
    const yAt = (v) => padTop + innerH * (1 - v / maxVal);

    // gradient fill
    const defs = svgEl('defs');
    const grad = svgEl('linearGradient', { id: 'liveMiniGrad', x1: '0', y1: '0', x2: '0', y2: '1' });
    grad.appendChild(svgEl('stop', { offset: '0%', 'stop-color': dominantColor, 'stop-opacity': '0.35' }));
    grad.appendChild(svgEl('stop', { offset: '90%', 'stop-color': dominantColor, 'stop-opacity': '0.03' }));
    grad.appendChild(svgEl('stop', { offset: '100%', 'stop-color': dominantColor, 'stop-opacity': '0' }));
    defs.appendChild(grad);
    svg.appendChild(defs);

    // subtle dashed horizontal gridlines
    for (const f of [0, 0.5, 1]) {
      const y = yAt(maxVal * f);
      svg.appendChild(svgEl('line', {
        x1: padL, y1: y, x2: W - padR, y2: y,
        stroke: 'rgba(148, 163, 184, 0.14)',
        'stroke-width': 1,
        'stroke-dasharray': f === 0 ? '' : '3 3',
      }));
    }

    const pts = buckets.map((b, idx) => [xAt(idx), yAt(b.total)]);
    svg.appendChild(svgEl('path', {
      d: areaPath(pts, baseY),
      fill: 'url(#liveMiniGrad)',
    }));
    svg.appendChild(svgEl('path', {
      d: monotonePath(pts),
      fill: 'none',
      stroke: dominantColor,
      'stroke-width': 2,
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
    }));

    // live pulse endpoint at 'now'
    const lastPt = pts[pts.length - 1];
    svg.appendChild(svgEl('circle', {
      class: 'live-pulse-ring',
      cx: lastPt[0].toFixed(2), cy: lastPt[1].toFixed(2), r: 4.5,
      fill: dominantColor,
    }));
    svg.appendChild(svgEl('circle', {
      cx: lastPt[0].toFixed(2), cy: lastPt[1].toFixed(2), r: 3,
      fill: dominantColor, stroke: '#0e131e', 'stroke-width': 1.5,
    }));

    // x labels: -15m, optional peak burst note, now
    svg.appendChild(svgEl('text', { x: padL, y: H - 4, 'text-anchor': 'start', fill: '#8b98b0', 'font-size': 8.5 }, '-15m'));
    if (peakIdx >= 0 && peakVal > 0) {
      const minsAgo = Math.max(1, Math.round((BUCKETS - 1 - peakIdx) * (bucketMs / 60000)));
      svg.appendChild(svgEl('text', {
        x: (W / 2).toFixed(1), y: H - 4, 'text-anchor': 'middle', fill: '#34d399', 'font-size': 8.5, 'font-weight': '600',
      }, '-' + minsAgo + 'm · ' + fmtAxisTokens(peakVal) + ' burst'));
    }
    svg.appendChild(svgEl('text', { x: W - padR, y: H - 4, 'text-anchor': 'end', fill: '#8b98b0', 'font-size': 8.5 }, 'now'));

    // interactive hover crosshair + tooltip
    const crosshair = svgEl('line', {
      x1: 0, y1: padTop, x2: 0, y2: baseY,
      stroke: '#64748b', 'stroke-width': 1, 'stroke-dasharray': '3 3', visibility: 'hidden',
    });
    const activeDot = svgEl('circle', {
      cx: 0, cy: 0, r: 3.5, fill: dominantColor, stroke: '#0e131e', 'stroke-width': 1.5, visibility: 'hidden',
    });
    svg.appendChild(crosshair);
    svg.appendChild(activeDot);

    const overlay = svgEl('rect', {
      x: padL, y: padTop, width: innerW, height: innerH,
      fill: 'transparent', style: 'cursor: crosshair;',
    });
    overlay.addEventListener('mousemove', (e) => {
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const svgX = ((e.clientX - rect.left) / rect.width) * W;
      const idx = Math.max(0, Math.min(BUCKETS - 1, Math.round(((svgX - padL) / innerW) * (BUCKETS - 1))));
      const cx = xAt(idx);
      const cy = yAt(buckets[idx].total);
      crosshair.setAttribute('x1', cx.toFixed(2));
      crosshair.setAttribute('x2', cx.toFixed(2));
      crosshair.setAttribute('visibility', 'visible');
      activeDot.setAttribute('cx', cx.toFixed(2));
      activeDot.setAttribute('cy', cy.toFixed(2));
      activeDot.setAttribute('visibility', 'visible');
      if (tooltip) {
        tooltip.textContent = '';
        const minsAgo = Math.max(0, Math.round((BUCKETS - 1 - idx) * (bucketMs / 60000)));
        const header = el('div', 'chart-tooltip-time');
        header.appendChild(el('span', null, fmtClock(buckets[idx].t)));
        header.appendChild(el('span', null, minsAgo === 0 ? 'now' : minsAgo + 'm ago'));
        tooltip.appendChild(header);
        const row = el('div', 'chart-tooltip-row');
        row.appendChild(el('span', 'chart-tooltip-name', buckets[idx].topModel || 'Tokens'));
        row.appendChild(el('span', 'chart-tooltip-val', fmtTokens(buckets[idx].total)));
        tooltip.appendChild(row);
        tooltip.style.display = 'block';
        const pxX = (cx / W) * rect.width;
        const tipW = tooltip.offsetWidth || 160;
        const left = pxX + tipW + 14 > rect.width ? Math.max(4, pxX - tipW - 10) : pxX + 10;
        tooltip.style.left = left + 'px';
        tooltip.style.top = '4px';
      }
    });
    overlay.addEventListener('mouseleave', () => {
      crosshair.setAttribute('visibility', 'hidden');
      activeDot.setAttribute('visibility', 'hidden');
      if (tooltip) tooltip.style.display = 'none';
    });
    svg.appendChild(overlay);

    // running sessions list
    if (runningEl) {
      runningEl.textContent = '';
      const active = (sessions || []).filter((s) => s && s.active);
      if (active.length === 0) {
        runningEl.appendChild(el('div', 'muted', 'No active sessions right now'));
      } else {
        for (const s of active.slice(0, 4)) {
          const item = el('div', 'running-item sess-row-click');
          item.addEventListener('click', () => openSessionDrawer(s.id));
          const left = el('div', 'running-left');
          left.appendChild(el('span', 'running-dot'));
          const info = el('div');
          info.style.minWidth = '0';
          info.appendChild(el('div', 'running-id', (s.source ? s.source + ' · ' : '') + (s.id || '')));
          const activity = s.last_activity_description
            ? s.last_activity_description
            : ((s.model || '') + ' · ' + (s.tool_call_count || 0) + ' tools · ' + relTime(s.started_at_iso));
          info.appendChild(el('div', 'running-meta', activity));
          left.appendChild(info);
          item.appendChild(left);
          item.appendChild(el('span', 'running-tok', fmtTokens(s.total_tokens)));
          runningEl.appendChild(item);
        }
      }
    }
  }

  // ---- calendar (shadcn-style) ----
  const CAL_MONTH_NAMES = ['January','February','March','April','May','June','July','August','September','October','November','December'];
  const CAL_WEEKDAYS = ['Su','Mo','Tu','We','Th','Fr','Sa'];
  let calRows = [];
  let lastModels = [];
  let lastTrendRows = [];
  let selectedDate = fmtDateKey(new Date());
  let rangeStart = selectedDate;
  let rangeEnd = null;
  let calViewMonth = new Date(new Date().getFullYear(), new Date().getMonth(), 1);
  let lastCalKey = '';

  function updateCalendarStaleNote(degraded) {
    const note = $('calStaleNote');
    if (!note) return;
    if (degraded) {
      note.style.display = 'block';
      note.textContent = 'Showing stale data — could not reach the database.';
    } else {
      note.style.display = 'none';
      note.textContent = '';
    }
  }

  function loadCalendar() {
    return fetch('/api/calendar')
      .then((res) => res.json().catch(() => ({})).then((data) => {
        if (!res.ok) throw new Error((data && data.error) || ('Request failed (' + res.status + ')'));
        return data;
      }))
      .then((data) => {
        calRows = (data && data.calendar) || [];
        updateCalendarStaleNote(!!(data && data.degraded));
        const key = JSON.stringify(calRows);
        if (key !== lastCalKey) {
          lastCalKey = key;
          renderCalendar();
          renderTrend(lastTrendRows, lastModels);
        }
      })
      .catch(() => { /* calendar stays on last data */ });
  }

  function makeChevronSvg(dir) {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('width', '14');
    svg.setAttribute('height', '14');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    const poly = document.createElementNS(SVG_NS, 'polyline');
    poly.setAttribute('points', dir === 'prev' ? '15 18 9 12 15 6' : '9 18 15 12 9 6');
    svg.appendChild(poly);
    return svg;
  }

  function renderCalendar() {
    const header = $('calHeader');
    const weekdays = $('calWeekdays');
    const grid = $('calGrid');
    if (!header || !weekdays || !grid) return;
    header.textContent = '';
    weekdays.textContent = '';
    grid.textContent = '';

    const dayTotals = new Map();
    for (const r of calRows || []) {
      if (!r || !r.date) continue;
      dayTotals.set(r.date, (dayTotals.get(r.date) || 0) + (Number(r.total_tokens) || 0));
    }
    for (const r of lastTrendRows || []) {
      if (!r || !r.date) continue;
      if (!dayTotals.has(r.date)) {
        dayTotals.set(r.date, (Number(r.total_tokens) || 0));
      }
    }

    const today = new Date();
    const todayStr = fmtDateKey(today);
    const minMonth = new Date(today.getFullYear(), today.getMonth() - 11, 1);
    const maxMonth = new Date(today.getFullYear(), today.getMonth(), 1);
    const viewYear = calViewMonth.getFullYear();
    const viewMonth = calViewMonth.getMonth();

    const prevBtn = el('button', 'scn-cal-nav');
    prevBtn.type = 'button';
    prevBtn.setAttribute('aria-label', 'Previous month');
    prevBtn.appendChild(makeChevronSvg('prev'));
    prevBtn.disabled = (viewYear < minMonth.getFullYear()) || (viewYear === minMonth.getFullYear() && viewMonth <= minMonth.getMonth());
    prevBtn.addEventListener('click', () => {
      calViewMonth = new Date(viewYear, viewMonth - 1, 1);
      renderCalendar();
    });

    const localeSel = $('calLocaleSelect');
    const calSurface = $('calSurface');
    const calLocale = localeSel ? localeSel.value : 'en-US';
    const isRtl = calLocale.startsWith('ar') || calLocale.startsWith('he');
    if (calSurface) calSurface.setAttribute('dir', isRtl ? 'rtl' : 'ltr');

    const monthFmt = new Intl.DateTimeFormat(calLocale, { month: calLocale === 'en-US' ? 'short' : 'long' });
    const weekdayFmt = new Intl.DateTimeFormat(calLocale, { weekday: 'short' });

    const selectsWrap = el('div', 'scn-cal-selects');
    const monthSelect = el('select', 'scn-cal-select');
    monthSelect.setAttribute('aria-label', 'Select month');
    for (let m = 0; m < 12; m++) {
      const candidate = new Date(viewYear, m, 1);
      if (candidate < minMonth || candidate > maxMonth) continue;
      const opt = el('option', null, monthFmt.format(new Date(viewYear, m, 1)));
      opt.value = String(m);
      if (m === viewMonth) opt.selected = true;
      monthSelect.appendChild(opt);
    }
    monthSelect.addEventListener('change', () => {
      calViewMonth = new Date(viewYear, Number(monthSelect.value), 1);
      renderCalendar();
    });

    const yearSelect = el('select', 'scn-cal-select');
    yearSelect.setAttribute('aria-label', 'Select year');
    for (let y = minMonth.getFullYear(); y <= maxMonth.getFullYear(); y++) {
      const opt = el('option', null, String(y));
      opt.value = String(y);
      if (y === viewYear) opt.selected = true;
      yearSelect.appendChild(opt);
    }
    yearSelect.addEventListener('change', () => {
      const targetYear = Number(yearSelect.value);
      let targetMonth = viewMonth;
      const cand = new Date(targetYear, targetMonth, 1);
      if (cand < minMonth) targetMonth = minMonth.getMonth();
      if (cand > maxMonth) targetMonth = maxMonth.getMonth();
      calViewMonth = new Date(targetYear, targetMonth, 1);
      renderCalendar();
    });
    selectsWrap.appendChild(monthSelect);
    selectsWrap.appendChild(yearSelect);

    const nextBtn = el('button', 'scn-cal-nav');
    nextBtn.type = 'button';
    nextBtn.setAttribute('aria-label', 'Next month');
    nextBtn.appendChild(makeChevronSvg('next'));
    nextBtn.disabled = (viewYear > maxMonth.getFullYear()) || (viewYear === maxMonth.getFullYear() && viewMonth >= maxMonth.getMonth());
    nextBtn.addEventListener('click', () => {
      calViewMonth = new Date(viewYear, viewMonth + 1, 1);
      renderCalendar();
    });

    header.appendChild(prevBtn);
    header.appendChild(selectsWrap);
    header.appendChild(nextBtn);

    // 2026-01-04 is a Sunday
    for (let w = 0; w < 7; w++) {
      const wdLabel = calLocale === 'en-US' ? CAL_WEEKDAYS[w] : weekdayFmt.format(new Date(2026, 0, 4 + w));
      weekdays.appendChild(el('div', 'scn-cal-weekday', wdLabel));
    }

    const activeWindowSet = new Set(
      (rangeStart && rangeEnd)
        ? datesBetween(rangeStart, rangeEnd)
        : lastNDays(trendRangeDays, selectedDate || todayStr)
    );
    const firstOfMonth = new Date(viewYear, viewMonth, 1);
    const startDow = firstOfMonth.getDay();
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const totalCells = Math.ceil((startDow + daysInMonth) / 7) * 7;

    for (let idx = 0; idx < totalCells; idx++) {
      const cellDate = new Date(viewYear, viewMonth, 1 - startDow + idx);
      const dateStr = fmtDateKey(cellDate);
      const isOutside = cellDate.getMonth() !== viewMonth;
      const isFuture = dateStr > todayStr;
      const isToday = dateStr === todayStr;
      const isSelected = (rangeStart && rangeEnd)
        ? (dateStr === rangeStart || dateStr === rangeEnd)
        : (selectedDate && dateStr === selectedDate);
      const inWindow = activeWindowSet.has(dateStr);
      const total = dayTotals.get(dateStr) || 0;

      const btn = el('button', 'scn-cal-day', String(cellDate.getDate()));
      btn.type = 'button';
      btn.title = dateStr + (total ? ' · ' + fmtTokens(total) + ' tokens' : ' · no tokens');
      if (isOutside) btn.classList.add('is-outside');
      if (total > 0) btn.classList.add('has-usage');
      if (isToday) btn.classList.add('is-today');
      if (inWindow) btn.classList.add('is-in-window');
      if (isSelected) btn.classList.add('is-selected');

      if (total > 0) {
        btn.appendChild(el('span', 'scn-cal-dot'));
      }

      if (isFuture) {
        btn.disabled = true;
      } else {
        btn.addEventListener('click', () => {
          if (!rangeStart || rangeEnd !== null || dateStr === rangeStart) {
            rangeStart = dateStr;
            rangeEnd = null;
            selectedDate = dateStr;
            if (isOutside) {
              calViewMonth = new Date(cellDate.getFullYear(), cellDate.getMonth(), 1);
            }
            renderCalendar();
            renderTrend(lastTrendRows, lastModels);
            loadDay(dateStr);
          } else {
            const s = dateStr < rangeStart ? dateStr : rangeStart;
            const e = dateStr < rangeStart ? rangeStart : dateStr;
            rangeStart = s;
            rangeEnd = e;
            selectedDate = e;
            if (isOutside) {
              calViewMonth = new Date(cellDate.getFullYear(), cellDate.getMonth(), 1);
            }
            renderCalendar();
            renderTrend(lastTrendRows, lastModels);
            renderRangeDetail(s, e);
          }
        });
      }
      grid.appendChild(btn);
    }

    const triggerText = $('calTriggerText');
    if (triggerText) {
      const fmtShort = (iso) => {
        const p = String(iso).split('-').map(Number);
        if (p.length !== 3) return iso;
        return new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
      };
      const fmtMonthDay = (iso) => {
        const p = String(iso).split('-').map(Number);
        if (p.length !== 3) return iso;
        return new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
      };
      if (rangeStart && rangeEnd) {
        triggerText.textContent = fmtMonthDay(rangeStart) + ' – ' + fmtShort(rangeEnd);
      } else {
        triggerText.textContent = fmtShort(selectedDate || todayStr);
      }
    }
  }

  function makeTable(headers, rows, numColsIdx) {
    const table = el('table');
    const thead = el('thead');
    const hrow = el('tr');
    for (const h of headers) hrow.appendChild(el('th', null, h));
    thead.appendChild(hrow);
    table.appendChild(thead);
    const tbody = el('tbody');
    for (const row of rows) {
      const tr = el('tr');
      row.forEach((cell, idx) => {
        const td = el('td', numColsIdx && numColsIdx.has(idx) ? 'num' : null, cell);
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    return table;
  }

  function renderRangeDetail(startStr, endStr) {
    const panel = $('dayDetail');
    if (!panel) return;
    panel.style.display = 'block';
    panel.textContent = '';
    const dates = datesBetween(startStr, endStr);
    panel.appendChild(el('h3', null, startStr + ' → ' + endStr + ' (' + dates.length + ' days)'));

    const fullByDateModel = calRows.length ? mergedTrendByDateModel(lastTrendRows) : buildByDateModel(lastTrendRows);
    const modelSums = new Map();
    let grandTotal = 0;
    for (const d of dates) {
      const m = fullByDateModel.get(d);
      if (!m) continue;
      for (const [model, v] of m) {
        modelSums.set(model, (modelSums.get(model) || 0) + v);
        grandTotal += v;
      }
    }
    if (modelSums.size === 0) {
      panel.appendChild(el('div', 'muted', 'No usage recorded between ' + startStr + ' and ' + endStr + '.'));
      return;
    }
    const sorted = [...modelSums.entries()].sort((a, b) => b[1] - a[1]);
    panel.appendChild(el('div', 'detail-section-title', 'Per-model breakdown · ' + fmtTokens(grandTotal) + ' total tokens'));
    const rows = sorted.map(([model, total]) => [
      model,
      fmtTokens(total),
      grandTotal > 0 ? ((total / grandTotal) * 100).toFixed(1) + '%' : '0%',
    ]);
    panel.appendChild(makeTable(['Model', 'Total tokens', 'Share'], rows, new Set([1, 2])));
  }

  function loadDay(date) {
    const heading = $('sessionsHeading');
    if (heading) {
      const todayStr = fmtDateKey(new Date());
      const p = String(date).split('-').map(Number);
      const nice = p.length === 3 ? new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) : date;
      heading.textContent = 'Sessions · ' + nice + (date === todayStr ? ' (today)' : '');
    }
    const panel = $('dayDetail');
    if (panel) panel.style.display = 'none';
    return fetch('/api/day/' + encodeURIComponent(date))
      .then((res) => res.json().catch(() => ({})).then((data) => {
        if (!res.ok) throw new Error((data && data.error) || ('Request failed (' + res.status + ')'));
        return data;
      }))
      .then((data) => renderDayDetail(data, date))
      .catch(() => { /* keep last sessions on error */ });
  }

  function renderDayDetail(data, date) {
    const sessions = (data && data.sessions) || [];
    if (sessions.length || date !== fmtDateKey(new Date())) {
      renderSessions(sessions, modelIndexMap(lastModels));
    }
  }

  let flowWindowMins = 0;
  let lastFlowSessions = [];
  let lastFlowIndexMap = new Map();
  let lastFlowConnections = [];

  function fmtDuration(sec) {
    if (sec === null || sec === undefined) return '—';
    const s = Math.max(0, Math.round(Number(sec) || 0));
    if (s < 60) return s + 's';
    const m = Math.floor(s / 60);
    const rem = s % 60;
    if (m < 60) return m + 'm ' + rem + 's';
    const h = Math.floor(m / 60);
    return h + 'h ' + (m % 60) + 'm';
  }

  function drawFlowEdges() {
    const svg = $('flowSvg');
    const canvas = $('flowCanvas');
    if (!svg || !canvas) return;
    svg.textContent = '';
    if (!lastFlowConnections.length) return;
    const cRect = canvas.getBoundingClientRect();
    const scrollTop = canvas.scrollTop || 0;
    svg.setAttribute('width', String(canvas.clientWidth));
    svg.setAttribute('height', String(canvas.scrollHeight));

    for (const conn of lastFlowConnections) {
      const pEl = document.getElementById(conn.parentDomId);
      const cEl = document.getElementById(conn.childDomId);
      if (!pEl || !cEl) continue;
      const pR = pEl.getBoundingClientRect();
      const cR = cEl.getBoundingClientRect();
      const x1 = pR.right - cRect.left;
      const y1 = pR.top - cRect.top + scrollTop + Math.min(28, pR.height / 2);
      const x2 = cR.left - cRect.left;
      const y2 = cR.top - cRect.top + scrollTop + Math.min(28, cR.height / 2);
      if (x2 <= x1 + 4) continue;
      const dx = Math.max(24, (x2 - x1) * 0.5);
      const d = 'M' + x1.toFixed(1) + ',' + y1.toFixed(1) +
        ' C' + (x1 + dx).toFixed(1) + ',' + y1.toFixed(1) +
        ' ' + (x2 - dx).toFixed(1) + ',' + y2.toFixed(1) +
        ' ' + x2.toFixed(1) + ',' + y2.toFixed(1);
      svg.appendChild(svgEl('path', {
        d,
        fill: 'none',
        stroke: conn.active ? '#38bdf8' : 'rgba(148, 163, 184, 0.28)',
        'stroke-width': conn.active ? 1.8 : 1.3,
      }));
      svg.appendChild(svgEl('circle', {
        cx: x2.toFixed(1), cy: y2.toFixed(1), r: 2.5,
        fill: conn.active ? '#38bdf8' : '#64748b',
      }));
    }
  }

  function buildFlowNodeCard(s, isParent, indexMap, maxTok) {
    const card = el('div', 'flow-node' + (isParent ? ' is-parent' : '') + (s.active ? ' is-running' : ''));
    card.id = 'flowNode-' + String(s.id || '').replace(/[^A-Za-z0-9_-]/g, '_');
    card.addEventListener('click', () => openSessionDrawer(s.id));

    const top = el('div', 'flow-node-top');
    const left = el('div');
    left.style.display = 'flex';
    left.style.alignItems = 'center';
    left.style.gap = '6px';
    left.style.minWidth = '0';
    const titleTxt = s.title || s.display_name || s.model || s.id;
    left.appendChild(el('span', 'flow-node-title', titleTxt));
    const statusCls = s.active ? 'flow-status-running' : (s.health && s.health !== 'ok' ? 'flow-status-warn' : 'flow-status-done');
    const statusTxt = s.active ? '● RUNNING' : (s.health && s.health !== 'ok' ? '⚠ ' + s.health.toUpperCase() : '● DONE');
    left.appendChild(el('span', 'flow-status ' + statusCls, statusTxt));
    top.appendChild(left);

    const right = el('div');
    right.style.display = 'flex';
    right.style.alignItems = 'center';
    right.style.flex = '0 0 auto';
    right.appendChild(el('span', 'flow-node-model', s.model || ''));
    const tier = tierForModel(s.model);
    right.appendChild(el('span', 'tier-chip tier-' + tier, tier));
    top.appendChild(right);
    card.appendChild(top);

    const metrics = el('div', 'flow-metrics');
    metrics.appendChild(el('span', null, '↓ ' + fmtTokens(s.input_tokens)));
    metrics.appendChild(el('span', null, '↑ ' + fmtTokens(s.output_tokens)));
    metrics.appendChild(el('span', null, '⚙ ' + (s.tool_call_count || 0)));
    metrics.appendChild(el('span', 'muted', fmtDuration(s.duration_sec)));
    card.appendChild(metrics);

    const bar = el('div', 'flow-bar');
    const fill = el('div', 'flow-bar-fill');
    fill.style.width = Math.max(3, ((Number(s.total_tokens) || 0) / Math.max(1, maxTok)) * 100).toFixed(1) + '%';
    fill.style.backgroundColor = colorFor(s.model, indexMap);
    bar.appendChild(fill);
    card.appendChild(bar);

    const metaTxt = (s.id || '') + ' · ' + relTime(s.started_at_iso);
    card.appendChild(el('div', 'flow-id', metaTxt));
    return card;
  }

  function renderOrchestrationFlow(sessions, indexMap) {
    if (sessions) lastFlowSessions = sessions;
    if (indexMap) lastFlowIndexMap = indexMap;
    const all = lastFlowSessions || [];
    const idxMap = lastFlowIndexMap || new Map();
    const canvas = $('flowCanvas');
    if (!canvas) return;

    const svg = $('flowSvg');
    canvas.textContent = '';
    if (svg) canvas.appendChild(svg);

    const nowSec = Date.now() / 1000;
    const cutoffSec = flowWindowMins > 0 ? (nowSec - flowWindowMins * 60) : 0;
    const windowed = all.filter((s) => !cutoffSec || s.active || (s.started_at_ts || 0) >= cutoffSec);

    if (!windowed.length) {
      lastFlowConnections = [];
      canvas.appendChild(el('div', 'muted', 'No agent runs in this time window'));
      return;
    }

    const byId = new Map(windowed.map((s) => [s.id, s]));
    const childrenOf = new Map();
    const roots = [];
    for (const s of windowed) {
      if (s.parent_session_id && byId.has(s.parent_session_id)) {
        if (!childrenOf.has(s.parent_session_id)) childrenOf.set(s.parent_session_id, []);
        childrenOf.get(s.parent_session_id).push(s);
      } else {
        roots.push(s);
      }
    }
    // prioritize parents with children, then most recent
    roots.sort((a, b) => {
      const ca = (childrenOf.get(a.id) || []).length > 0 ? 1 : 0;
      const cb = (childrenOf.get(b.id) || []).length > 0 ? 1 : 0;
      if (ca !== cb) return cb - ca;
      return (b.started_at_ts || 0) - (a.started_at_ts || 0);
    });

    const maxTok = Math.max(1, ...windowed.map((s) => Number(s.total_tokens) || 0));
    lastFlowConnections = [];

    for (const root of roots.slice(0, 8)) {
      const kids = childrenOf.get(root.id) || [];
      if (kids.length === 0 && roots.some((r) => (childrenOf.get(r.id) || []).length > 0)) {
        // show standalone roots only if there are few delegated groups
        if (lastFlowConnections.length >= 6) continue;
      }
      const group = el('div', 'flow-group');
      const pCard = buildFlowNodeCard(root, true, idxMap, maxTok);
      group.appendChild(pCard);

      const kidsCol = el('div', 'flow-children');
      if (kids.length === 0) {
        kidsCol.appendChild(el('div', 'muted', 'Direct run (no subagents spawned)'));
      } else {
        for (const k of kids) {
          const cCard = buildFlowNodeCard(k, false, idxMap, maxTok);
          kidsCol.appendChild(cCard);
          lastFlowConnections.push({
            parentDomId: pCard.id,
            childDomId: cCard.id,
            active: !!(root.active || k.active),
          });
        }
      }
      group.appendChild(kidsCol);
      canvas.appendChild(group);
    }

    requestAnimationFrame(drawFlowEdges);
  }

  function renderFleetHealth(sessions) {
    const list = sessions || [];
    const total = list.length;
    const healthyCount = list.filter((s) => (s.health || 'ok') === 'ok').length;
    const pct = total > 0 ? Math.round((healthyCount / total) * 100) : 100;
    const activeCount = list.filter((s) => s.active).length;

    const statusEl = $('fleetHealthStatus');
    const subEl = $('fleetHealthSub');
    const gaugeSvg = $('fleetGaugeSvg');
    const barsEl = $('fleetHealthBars');

    const color = pct >= 90 ? '#34d399' : pct >= 70 ? '#fbbf24' : '#f87171';
    if (statusEl) {
      statusEl.textContent = pct >= 90 ? 'HEALTHY' : pct >= 70 ? 'DEGRADED' : 'NEEDS ATTENTION';
      statusEl.style.color = color;
    }
    if (subEl) {
      subEl.textContent = pct + '% clean · ' + activeCount + ' running · ' + total + ' total';
    }
    if (gaugeSvg) {
      gaugeSvg.textContent = '';
      // semi-circle arc from (8, 40) to (68, 40) radius 30
      gaugeSvg.appendChild(svgEl('path', {
        d: 'M 8 40 A 30 30 0 0 1 68 40',
        fill: 'none', stroke: '#172033', 'stroke-width': 6, 'stroke-linecap': 'round',
      }));
      const len = Math.PI * 30;
      const dash = (pct / 100) * len;
      gaugeSvg.appendChild(svgEl('path', {
        d: 'M 8 40 A 30 30 0 0 1 68 40',
        fill: 'none', stroke: color, 'stroke-width': 6, 'stroke-linecap': 'round',
        'stroke-dasharray': dash.toFixed(1) + ' ' + len.toFixed(1),
      }));
      gaugeSvg.appendChild(svgEl('text', {
        x: 38, y: 38, 'text-anchor': 'middle', fill: '#f1f5f9', 'font-size': 12, 'font-weight': '700',
      }, pct + '%'));
    }

    if (barsEl) {
      barsEl.textContent = '';
      const totIn = list.reduce((s, r) => s + (r.input_tokens || 0), 0);
      const totCr = list.reduce((s, r) => s + (r.cache_read_tokens || 0), 0);
      const totOut = list.reduce((s, r) => s + (r.output_tokens || 0), 0);
      const cacheRatio = (totIn + totCr) > 0 ? Math.round((totCr / (totIn + totCr)) * 100) : 0;
      const outRatio = (totIn + totOut) > 0 ? Math.min(100, Math.round((totOut / (totIn + totOut)) * 100)) : 0;

      const addMetric = (lbl, valPct, col) => {
        const row = el('div', 'fleet-metric-row');
        const top = el('div', 'fleet-metric-top');
        top.appendChild(el('span', 'muted', lbl));
        top.appendChild(el('span', null, valPct + '%'));
        row.appendChild(top);
        const bar = el('div', 'flow-bar');
        const fill = el('div', 'flow-bar-fill');
        fill.style.width = valPct + '%';
        fill.style.backgroundColor = col;
        bar.appendChild(fill);
        row.appendChild(bar);
        barsEl.appendChild(row);
      };
      addMetric('Clean run rate', pct, color);
      addMetric('Cache-read ratio', cacheRatio, '#38bdf8');
      addMetric('Output / total ratio', outRatio, '#a78bfa');
    }
  }

  function renderLiveActivity(sessions) {
    const feed = $('liveActivityFeed');
    if (!feed) return;
    feed.textContent = '';
    const list = (sessions || []).slice(0, 10);
    if (!list.length) {
      feed.appendChild(el('div', 'muted', 'No recent agent activity'));
      return;
    }
    for (const s of list) {
      const row = el('div', 'activity-row');
      row.addEventListener('click', () => openSessionDrawer(s.id));
      row.appendChild(el('span', 'activity-icon', s.active ? '●' : '✓'));
      const info = el('div');
      info.style.minWidth = '0';
      const title = s.title || s.display_name || s.id;
      const action = s.active ? 'running' : 'finished · ' + fmtTokens(s.output_tokens) + ' out';
      info.appendChild(el('div', 'running-id', title + ' ' + action));
      info.appendChild(el('div', 'running-meta', (s.model || '') + ' · ' + relTime(s.started_at_iso)));
      row.appendChild(info);
      feed.appendChild(row);
    }
  }

  function render(payload) {
    hideBanners();
    renderFresh(payload);
    $('generatedAt').textContent = payload.generated_at ? 'updated ' + String(payload.generated_at).slice(11, 19) + ' · every 5s' : '';
    if (payload.degraded) {
      const banner = $('degradedBanner');
      banner.textContent = 'Showing last good data — the usage database could not be read just now.';
      banner.style.display = 'block';
    }
    const summary = payload.summary || {};
    const models = payload.models || [];
    const trend = payload.trend || [];
    const sessions = payload.sessions || [];
    lastModels = models;
    lastTrendRows = trend;
    renderSummary(summary, sessions, trend);
    const indexMap = modelIndexMap(models);
    const dates = last14Days();
    const byDateModel = buildByDateModel(trend);
    const totalAll = models.reduce((sum, m) => sum + (Number(m.total_tokens) || 0), 0);
    renderModels(models, indexMap, dates, byDateModel, totalAll);
    renderOrchestrationFlow(sessions, indexMap);
    renderFleetHealth(sessions);
    renderLiveActivity(sessions);
    if ($('navFlowBadge')) $('navFlowBadge').textContent = String(sessions.length);
    if ($('navModelsBadge')) $('navModelsBadge').textContent = String(models.length);
    if ($('navSessionsBadge')) $('navSessionsBadge').textContent = String(sessions.length);
    renderTrend(trend, models, byDateModel);
    renderCalendar();
    if (!selectedDate || selectedDate === fmtDateKey(new Date())) {
      const heading = $('sessionsHeading');
      const p = fmtDateKey(new Date()).split('-').map(Number);
      const nice = new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
      if (heading) heading.textContent = 'Sessions · ' + nice + ' (today)';
      renderSessions(sessions, indexMap);
    }
    recordLiveSample(models);
    renderLiveMonitor(models, sessions);
  }

  function load() {
    fetch('/api/stats')
      .then((res) => {
        if (!res.ok) {
          return res.json().catch(() => ({})).then((data) => {
            throw new Error((data && data.error) || ('Request failed (' + res.status + ')'));
          });
        }
        return res.json();
      })
      .then((payload) => { hideBanners(); render(payload); })
      .catch((err) => { showError(String(err && err.message ? err.message : err)); });
    loadCalendar();
  }

  const resetBtn = $('trendResetBtn');
  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      const now = new Date();
      selectedDate = fmtDateKey(now);
      rangeStart = selectedDate;
      rangeEnd = null;
      calViewMonth = new Date(now.getFullYear(), now.getMonth(), 1);
      renderCalendar();
      renderTrend(lastTrendRows, lastModels);
      loadDay(selectedDate);
    });
  }

  const liveModePills = $('liveModePills');
  if (liveModePills) {
    liveModePills.addEventListener('click', (e) => {
      const btn = e.target.closest('.range-pill');
      if (!btn) return;
      const mode = btn.getAttribute('data-mode');
      if (!mode || mode === liveMode) return;
      liveMode = mode;
      for (const p of liveModePills.querySelectorAll('.range-pill')) {
        p.classList.toggle('is-active', p === btn);
      }
      renderLiveMonitor(lastLiveModels);
    });
  }

  const rangePills = $('trendRangePills');
  if (rangePills) {
    rangePills.addEventListener('click', (e) => {
      const btn = e.target.closest('.range-pill');
      if (!btn) return;
      const days = Number(btn.getAttribute('data-days'));
      if (!days) return;
      trendRangeDays = days;
      rangeEnd = null;
      for (const p of rangePills.querySelectorAll('.range-pill')) {
        p.classList.toggle('is-active', p === btn);
      }
      renderCalendar();
      renderTrend(lastTrendRows, lastModels);
    });
  }

  const calLocaleSelect = $('calLocaleSelect');
  if (calLocaleSelect) {
    calLocaleSelect.addEventListener('change', () => {
      renderCalendar();
    });
  }

  const calTriggerBtn = $('calTriggerBtn');
  const calPopover = $('calendar');
  const calAnchor = $('calPopoverAnchor');
  function setCalendarOpen(open) {
    if (!calPopover || !calTriggerBtn) return;
    calPopover.classList.toggle('is-open', open);
    calTriggerBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  if (calTriggerBtn && calPopover) {
    calTriggerBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      setCalendarOpen(!calPopover.classList.contains('is-open'));
    });
    document.addEventListener('click', (e) => {
      if (calAnchor && !calAnchor.contains(e.target)) {
        setCalendarOpen(false);
      }
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') setCalendarOpen(false);
    });
  }

  const agyRefreshBtn = $('agyRefreshBtn');
  function renderAntigravity(data) {
    const body = $('agyBody');
    const sub = $('agySubtitle');
    const upd = $('agyUpdated');
    if (!body) return;
    body.textContent = '';
    if (!data || !data.available) {
      if (sub) sub.textContent = 'Unavailable';
      if (upd) upd.textContent = '';
      body.appendChild(el('div', 'muted', (data && data.error) ? data.error : 'Could not fetch Antigravity quota'));
      return;
    }
    const groups = data.groups || [];
    if (sub) {
      const desc = groups.map((g) => g.name + (g.description ? ' · ' + g.description : '')).join(' | ');
      sub.textContent = desc || 'Account quota';
    }
    if (upd) {
      upd.textContent = data.fetched_at ? 'updated ' + String(data.fetched_at).slice(11, 19) : '';
    }
    for (const g of groups) {
      for (const b of (g.buckets || [])) {
        const remFrac = Math.max(0, Math.min(1, Number(b.remaining_fraction) || 0));
        const remPct = Math.round(remFrac * 100);
        const usedPct = 100 - remPct;
        const barColor = remPct >= 50 ? '#34d399' : remPct >= 20 ? '#f59e0b' : '#f87171';

        const card = el('div', 'agy-bucket');
        const top = el('div', 'agy-bucket-top');
        top.appendChild(el('span', 'agy-bucket-name', b.name || b.window || 'Quota'));
        const right = el('span');
        const pctEl = el('span', 'agy-bucket-pct', remPct + '%');
        pctEl.style.color = barColor;
        right.appendChild(pctEl);
        right.appendChild(el('span', 'agy-bucket-used', 'remaining · ' + usedPct + '% used'));
        top.appendChild(right);
        card.appendChild(top);

        const bar = el('div', 'agy-bar');
        const fill = el('div', 'agy-fill');
        fill.style.width = (remFrac * 100).toFixed(1) + '%';
        fill.style.backgroundColor = barColor;
        bar.appendChild(fill);
        card.appendChild(bar);

        const meta = el('div', 'agy-bucket-meta');
        let resetStr = '';
        if (b.reset_time) {
          const rd = new Date(b.reset_time);
          if (!isNaN(rd.getTime())) {
            resetStr = 'Resets ' + rd.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
          }
        }
        meta.appendChild(el('span', null, b.description || ''));
        if (resetStr) meta.appendChild(el('span', null, resetStr));
        card.appendChild(meta);
        body.appendChild(card);
      }
    }
    if (!groups.length) {
      body.appendChild(el('div', 'muted', 'No quota groups reported'));
    }
  }

  function loadAntigravity(force) {
    if (agyRefreshBtn) agyRefreshBtn.textContent = force ? 'Refreshing…' : 'Refresh';
    fetch('/api/antigravity' + (force ? '?refresh=1' : ''))
      .then((res) => res.json())
      .then((data) => renderAntigravity(data))
      .catch(() => renderAntigravity({ available: false, error: 'Failed to reach /api/antigravity' }))
      .finally(() => { if (agyRefreshBtn) agyRefreshBtn.textContent = 'Refresh'; });
  }

  if (agyRefreshBtn) {
    agyRefreshBtn.addEventListener('click', () => loadAntigravity(true));
  }

  // ---- Agent Observability (Tools, Hotspot Files, Health Alerts) ----
  function renderObservability(data) {
    const toolsEl = $('obsToolsList');
    const filesEl = $('obsFilesList');
    const cacheEl = $('obsCacheLabel');
    if (!toolsEl || !filesEl) return;
    toolsEl.textContent = '';
    filesEl.textContent = '';

    if (cacheEl && data) {
      cacheEl.textContent = '14d cache hit: ' + (data.cache_hit_pct || 0) + '% · reasoning: ' + fmtTokens(data.reasoning_tokens || 0);
    }

    const tools = (data && data.top_tools) || [];
    const maxTool = Math.max(1, ...tools.map((t) => t.calls || 0));
    if (tools.length === 0) {
      toolsEl.appendChild(el('div', 'muted', 'No tool calls recorded in last 14 days'));
    } else {
      for (const t of tools.slice(0, 8)) {
        const row = el('div', 'obs-bar-row');
        row.appendChild(el('span', 'obs-bar-name', t.tool));
        const track = el('div', 'obs-bar-track');
        const fill = el('div', 'obs-bar-fill');
        fill.style.width = ((t.calls / maxTool) * 100).toFixed(1) + '%';
        track.appendChild(fill);
        row.appendChild(track);
        row.appendChild(el('span', 'obs-bar-val', String(t.calls)));
        toolsEl.appendChild(row);
      }
    }

    const alerts = (data && data.alerts) || [];
    const files = (data && data.hotspot_files) || [];
    for (const a of alerts.slice(0, 3)) {
      const row = el('div', 'running-item sess-row-click');
      row.addEventListener('click', () => openSessionDrawer(a.id));
      const left = el('div', 'running-left');
      left.appendChild(renderHealthPill(a.health));
      const info = el('div');
      info.style.minWidth = '0';
      info.appendChild(el('div', 'running-id', a.id + ' · ' + (a.model || '')));
      info.appendChild(el('div', 'running-meta', (a.api_call_count || 0) + ' calls · ' + (a.tool_call_count || 0) + ' tools · ' + fmtTokens(a.total_tokens)));
      left.appendChild(info);
      row.appendChild(left);
      row.appendChild(el('span', 'muted', 'Inspect →'));
      filesEl.appendChild(row);
    }

    const maxFile = Math.max(1, ...files.map((f) => f.touches || 0));
    if (files.length === 0 && alerts.length === 0) {
      filesEl.appendChild(el('div', 'muted', 'No file hotspots or health alerts recorded'));
    } else {
      for (const f of files.slice(0, 6)) {
        const row = el('div', 'obs-bar-row');
        const shortPath = f.path.split('/').slice(-2).join('/');
        const nameEl = el('span', 'obs-bar-name', shortPath);
        nameEl.title = f.path;
        row.appendChild(nameEl);
        const track = el('div', 'obs-bar-track');
        const fill = el('div', 'obs-bar-fill');
        fill.style.width = ((f.touches / maxFile) * 100).toFixed(1) + '%';
        fill.style.background = 'linear-gradient(90deg, #34d399, #38bdf8)';
        track.appendChild(fill);
        row.appendChild(track);
        row.appendChild(el('span', 'obs-bar-val', f.touches + '×'));
        filesEl.appendChild(row);
      }
    }
  }

  function loadObservability() {
    fetch('/api/observability')
      .then((res) => res.json())
      .then((data) => renderObservability(data))
      .catch(() => { /* ignore transient errors */ });
  }

  // ---- Session Replay & Step Inspector Drawer ----
  const drawerEl = $('sessionDrawer');
  const drawerBackdrop = $('drawerBackdrop');
  const drawerCloseBtn = $('drawerCloseBtn');

  function closeSessionDrawer() {
    if (drawerEl) drawerEl.classList.remove('is-open');
    if (drawerBackdrop) drawerBackdrop.classList.remove('is-open');
  }

  if (drawerCloseBtn) drawerCloseBtn.addEventListener('click', closeSessionDrawer);
  if (drawerBackdrop) drawerBackdrop.addEventListener('click', closeSessionDrawer);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeSessionDrawer();
  });

  function renderSessionDrawer(data) {
    const titleEl = $('drawerTitle');
    const subEl = $('drawerSub');
    const bodyEl = $('drawerBody');
    if (!bodyEl) return;
    bodyEl.textContent = '';

    const s = (data && data.session) || {};
    const children = (data && data.children) || [];
    const turns = (data && data.turns) || [];

    if (titleEl) titleEl.textContent = (s.id || 'Session') + (s.active ? ' · ● live' : '');
    if (subEl) {
      const parts = [s.model, s.source, s.git_branch ? 'branch: ' + s.git_branch : '', s.cwd || ''].filter(Boolean);
      subEl.textContent = parts.join(' · ');
    }

    // 4 KPI pills
    const kpis = el('div', 'drawer-kpis');
    const mkKpi = (lbl, val) => {
      const box = el('div', 'drawer-kpi');
      box.appendChild(el('div', 'drawer-kpi-label', lbl));
      box.appendChild(el('div', 'drawer-kpi-val', val));
      return box;
    };
    kpis.appendChild(mkKpi('Cache hit', (s.cache_hit_pct || 0) + '%'));
    kpis.appendChild(mkKpi('API calls', String(s.api_call_count || 0)));
    kpis.appendChild(mkKpi('Tool calls', String(s.tool_call_count || 0)));
    kpis.appendChild(mkKpi('Reasoning', fmtTokens(s.reasoning_tokens || 0)));
    bodyEl.appendChild(kpis);

    // Context growth sparkline across turns
    const tokTurns = turns.filter((t) => t.token_count > 0);
    if (tokTurns.length >= 2) {
      const sec = el('div');
      sec.appendChild(el('div', 'drawer-kpi-label', 'Context token growth across turns'));
      const svg = svgEl('svg', { viewBox: '0 0 480 64', style: 'width:100%;height:64px;margin-top:6px;display:block;' });
      const maxT = Math.max(1, ...tokTurns.map((t) => t.token_count));
      const pts = tokTurns.map((t, i) => [
        6 + (i / (tokTurns.length - 1)) * 468,
        58 - (t.token_count / maxT) * 50,
      ]);
      svg.appendChild(svgEl('path', { d: areaPath(pts, 58), fill: 'rgba(56, 189, 248, 0.16)' }));
      svg.appendChild(svgEl('path', { d: monotonePath(pts), fill: 'none', stroke: '#38bdf8', 'stroke-width': 2 }));
      sec.appendChild(svg);
      bodyEl.appendChild(sec);
    }

    // Spawned subagents
    if (children.length) {
      const subSec = el('div');
      subSec.appendChild(el('div', 'drawer-kpi-label', 'Spawned subagents (' + children.length + ')'));
      const list = el('div', 'running-list');
      list.style.marginTop = '6px';
      for (const ch of children) {
        const item = el('div', 'running-item sess-row-click');
        item.addEventListener('click', () => openSessionDrawer(ch.id));
        const left = el('div', 'running-left');
        if (ch.active) left.appendChild(el('span', 'running-dot'));
        const info = el('div');
        info.appendChild(el('div', 'running-id', ch.id + ' · ' + (ch.model || '')));
        info.appendChild(el('div', 'running-meta', (ch.tool_call_count || 0) + ' tools · ' + (ch.api_call_count || 0) + ' calls'));
        left.appendChild(info);
        item.appendChild(left);
        item.appendChild(el('span', 'running-tok', fmtTokens(ch.total_tokens)));
        list.appendChild(item);
      }
      subSec.appendChild(list);
      bodyEl.appendChild(subSec);
    }

    // Turn-by-turn trace
    const traceSec = el('div');
    traceSec.appendChild(el('div', 'drawer-kpi-label', 'Turn-by-turn trace (' + turns.length + ')'));
    const traceList = el('div', 'running-list');
    traceList.style.marginTop = '6px';
    if (turns.length === 0) {
      traceList.appendChild(el('div', 'muted', 'No message turns recorded for this session'));
    } else {
      for (const t of turns) {
        const card = el('div', 'turn-item');
        const top = el('div', 'turn-top');
        const roleCls = 'turn-role turn-role-' + (t.role || 'user');
        top.appendChild(el('span', roleCls, t.role + (t.tool_name ? ' · ' + t.tool_name : '')));
        const metaTxt = [t.token_count ? fmtTokens(t.token_count) + ' tok' : '', t.compacted ? 'compacted' : '', t.timestamp_iso ? fmtHm(t.timestamp_iso) : ''].filter(Boolean).join(' · ');
        top.appendChild(el('span', 'muted', metaTxt));
        card.appendChild(top);
        if (t.preview) {
          card.appendChild(el('div', 'turn-preview', t.preview));
        }
        if (t.tools && t.tools.length) {
          const chips = el('div', 'turn-tools');
          for (const fn of t.tools) chips.appendChild(el('span', 'turn-tool-chip', fn));
          card.appendChild(chips);
        }
        traceList.appendChild(card);
      }
    }
    traceSec.appendChild(traceList);
    bodyEl.appendChild(traceSec);
  }

  function openSessionDrawer(sessionId) {
    if (!sessionId || !drawerEl || !drawerBackdrop) return;
    drawerEl.classList.add('is-open');
    drawerBackdrop.classList.add('is-open');
    if ($('drawerTitle')) $('drawerTitle').textContent = sessionId;
    if ($('drawerSub')) $('drawerSub').textContent = 'Loading session trace…';
    if ($('drawerBody')) $('drawerBody').textContent = '';
    fetch('/api/session/' + encodeURIComponent(sessionId))
      .then((res) => res.json())
      .then((data) => renderSessionDrawer(data))
      .catch(() => {
        if ($('drawerBody')) $('drawerBody').appendChild(el('div', 'muted', 'Failed to load session trace'));
      });
  }

  const flowWindowPills = $('flowWindowPills');
  if (flowWindowPills) {
    flowWindowPills.addEventListener('click', (e) => {
      const btn = e.target.closest('.range-pill');
      if (!btn) return;
      flowWindowMins = Number(btn.getAttribute('data-mins')) || 0;
      for (const p of flowWindowPills.querySelectorAll('.range-pill')) {
        p.classList.toggle('is-active', p === btn);
      }
      renderOrchestrationFlow();
    });
  }
  window.addEventListener('resize', drawFlowEdges);

  const sessionViewPills = $('sessionViewPills');
  if (sessionViewPills) {
    sessionViewPills.addEventListener('click', (e) => {
      const btn = e.target.closest('.range-pill');
      if (!btn) return;
      const v = btn.getAttribute('data-view');
      if (!v || v === sessionViewMode) return;
      sessionViewMode = v;
      for (const p of sessionViewPills.querySelectorAll('.range-pill')) {
        p.classList.toggle('is-active', p === btn);
      }
      renderSessions();
    });
  }

  // Sidebar navigation
  const sidebarNav = $('sidebarNav');
  if (sidebarNav) {
    const tabTitles = {
      overview: 'Overview',
      flow: 'Orchestration',
      tokens: 'Tokens & Quota',
      models: 'Models & Tools',
      sessions: 'Sessions',
    };
    const switchNav = (target, activeBtn) => {
      for (const item of sidebarNav.querySelectorAll('.nav-item')) {
        item.classList.toggle('is-active', activeBtn ? item === activeBtn : item.getAttribute('data-nav') === target);
      }
      for (const sec of document.querySelectorAll('[data-section]')) {
        const groups = (sec.getAttribute('data-section') || '').split(/\s+/);
        sec.style.display = groups.includes(target) ? '' : 'none';
      }
      if ($('headerPageTitle')) $('headerPageTitle').textContent = tabTitles[target] || 'Overview';
      if (target === 'overview' || target === 'flow') {
        requestAnimationFrame(drawFlowEdges);
      }
    };
    sidebarNav.addEventListener('click', (e) => {
      const btn = e.target.closest('.nav-item');
      if (!btn) return;
      switchNav(btn.getAttribute('data-nav') || 'overview', btn);
    });
    const keyMap = { '1': 'overview', '2': 'flow', '3': 'tokens', '4': 'models', '5': 'sessions' };
    document.addEventListener('keydown', (e) => {
      if (keyMap[e.key] && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && !e.metaKey && !e.ctrlKey) {
        switchNav(keyMap[e.key]);
      }
    });
  }

  // Quick inspector button & Export CSV in sidebar
  const sidebarInspectBtn = $('sidebarInspectBtn');
  if (sidebarInspectBtn) {
    sidebarInspectBtn.addEventListener('click', () => {
      const list = lastRenderedSessions || [];
      const pick = list.find((s) => s && s.active) || list[0];
      if (pick && pick.id) openSessionDrawer(pick.id);
    });
  }

  const exportCsvBtn = $('exportCsvBtn');
  if (exportCsvBtn) {
    exportCsvBtn.addEventListener('click', () => {
      const list = lastRenderedSessions || [];
      const header = ['"Session"', '"Source"', '"Model"', '"Input"', '"Output"', '"Total"', '"Health"'].join(',');
      const rows = list.map((s) => [
        '"' + String(s.id || '').replace(/"/g, '""') + '"',
        '"' + String(s.source || '').replace(/"/g, '""') + '"',
        '"' + String(s.model || '').replace(/"/g, '""') + '"',
        String(s.input_tokens || 0),
        String(s.output_tokens || 0),
        String(s.total_tokens || 0),
        '"' + String(s.health || 'ok') + '"',
      ].join(','));
      const blob = new Blob([[header, ...rows].join(String.fromCharCode(10))], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'agent-fleet-telemetry-' + fmtDateKey(new Date()) + '.csv';
      a.click();
      URL.revokeObjectURL(url);
    });
  }

  // Global search filter across Sessions & Models
  const globalSearch = $('globalSearch');
  if (globalSearch) {
    const applySearch = () => {
      const q = globalSearch.value.trim().toLowerCase();
      for (const tr of document.querySelectorAll('#sessionsBody tr, #modelsBody tr')) {
        tr.style.display = (!q || tr.textContent.toLowerCase().includes(q)) ? '' : 'none';
      }
    };
    globalSearch.addEventListener('input', applySearch);
    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && document.activeElement !== globalSearch && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
        e.preventDefault();
        globalSearch.focus();
      }
    });
  }

  renderCalendar();
  load();
  loadDay(selectedDate);
  loadAntigravity(false);
  loadObservability();
  setInterval(load, 5000);
  setInterval(() => loadAntigravity(false), 60000);
  setInterval(loadObservability, 15000);
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
