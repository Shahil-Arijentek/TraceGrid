#!/usr/bin/env python3
"""Live, read-only local dashboard for Hermes token usage.

Serves one embedded HTML page at GET / and a JSON snapshot at
GET /api/stats, backed by UsageDB over the Hermes state.db.

Binds to 127.0.0.1 only. Never writes to the database.
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import urlparse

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


class _State:
    def __init__(self, db_path):
        self.db_path = db_path
        self.last_good: Optional[dict] = None
        self.last_good_calendar: Optional[dict] = None
        self.last_good_day: Optional[dict] = None  # {"date": str, "payload": dict}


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
            path = urlparse(self.path).path
            if path == "/":
                self._html()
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
                    payload = {"calendar": calendar}
                    state.last_good_calendar = payload
                    self._json(200, payload)
                except FileNotFoundError as e:
                    self._json(503, {"error": str(e)})
                except (sqlite3.Error, OSError) as e:
                    if state.last_good_calendar is not None:
                        self._json(200, state.last_good_calendar)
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
                    state.last_good_day = {"date": date_iso, "payload": day}
                    self._json(200, day)
                except FileNotFoundError as e:
                    self._json(503, {"error": str(e)})
                except ValueError as e:
                    self._json(404, {"error": str(e)})
                except (sqlite3.Error, OSError) as e:
                    prev = state.last_good_day
                    if prev is not None and prev.get("date") == date_iso:
                        self._json(200, prev["payload"])
                    else:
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
<title>Hermes Token Usage</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #0f1420; color: #e6e9f0; font-family: -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
  header { padding: 14px 24px; border-bottom: 1px solid #232b3d; display: flex; align-items: center; gap: 16px; flex-wrap: wrap; position: sticky; top: 0; background: #0f1420; z-index: 10; }
  h1 { font-size: 1.15rem; margin: 0; letter-spacing: 0.01em; }
  .header-meta { display: flex; align-items: center; gap: 12px; }
  #generatedAt { color: #8b93a7; font-size: 0.78rem; }
  .live-badge { font-size: 0.7rem; font-weight: 700; letter-spacing: 0.08em; padding: 3px 10px; border-radius: 999px; border: 1px solid #232b3d; color: #8b93a7; user-select: none; }
  .live-badge.fresh { color: #4ade80; border-color: rgba(74,222,128,.35); background: rgba(74,222,128,.08); animation: pulse 1.6s ease-in-out infinite; }
  .live-badge.stale { color: #8b93a7; }
  @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .45; } }
  #degradedBanner, #errorBanner { display: none; padding: 8px 24px; font-size: 0.85rem; border-bottom: 1px solid #232b3d; }
  #degradedBanner { background: #3b2a12; color: #ffcf87; }
  #errorBanner { background: #3a1a1a; color: #ffb0b0; }
  main { padding: 20px 24px; max-width: 1440px; margin: 0 auto; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }
  .card { background: #171e2e; border: 1px solid #232b3d; border-radius: 12px; padding: 12px 14px; transition: transform .15s ease, border-color .15s ease; }
  .card:hover { transform: translateY(-1px); border-color: #2e3a52; }
  .card .label { font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0.07em; color: #8b93a7; }
  .card .value { font-size: 1.35rem; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; }
  .card .delta { font-size: 0.72rem; font-weight: 600; color: #4ade80; margin-top: 2px; min-height: 1.1em; }
  .card .sub { font-size: 0.72rem; color: #8b93a7; margin-top: 2px; }
  .live-delta { margin: 10px 2px 0; font-size: 0.8rem; color: #aeb6c6; min-height: 1.4em; }
  .live-delta strong { color: #4ade80; font-weight: 700; }
  .live-delta.hidden { visibility: hidden; }
  .table-wrap table { min-width: 720px; }
  h2 { font-size: 0.95rem; margin: 30px 0 12px; color: #aeb6c6; text-transform: uppercase; letter-spacing: 0.09em; border-left: 3px solid #5b9bf5; padding-left: 10px; }
  .table-wrap { overflow-x: auto; background: #171e2e; border: 1px solid #232b3d; border-radius: 12px; }
  table { width: 100%; border-collapse: collapse; font-size: 0.82rem; white-space: nowrap; }
  thead th { text-align: left; padding: 9px 10px; background: #10151f; color: #8b93a7; font-size: 0.66rem; text-transform: uppercase; letter-spacing: 0.06em; border-bottom: 1px solid #232b3d; white-space: nowrap; }
  tbody td { padding: 7px 10px; border-bottom: 1px solid #1c2333; vertical-align: middle; }
  tbody tr:last-child td { border-bottom: none; }
  tbody tr { transition: background .12s ease; }
  tbody tr:hover { background: #1b2334; }
  tbody tr.active-row { background: rgba(74, 222, 128, 0.06); box-shadow: inset 3px 0 0 #4ade80; }
  tbody tr.active-row:hover { background: rgba(74, 222, 128, 0.11); }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .name { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .muted { color: #8b93a7; }
  .rel { color: #9aa3b8; white-space: nowrap; }
  .active-mark { color: #4ade80; font-weight: 700; white-space: nowrap; }
  .chart-card { background: #171e2e; border: 1px solid #232b3d; border-radius: 12px; padding: 16px 16px 10px; }
  svg#trendSvg { width: 100%; height: auto; display: block; }
  svg#livemonitorSvg { width: 100%; height: auto; display: block; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 8px 0 6px; padding: 0 4px; font-size: 0.78rem; }
  .legend .item { display: flex; align-items: center; gap: 6px; color: #c8cfdd; }
  .legend .dot { width: 11px; height: 3px; border-radius: 2px; display: inline-block; flex: 0 0 auto; }
  .legend .total { color: #8b93a7; font-variant-numeric: tabular-nums; }
  .sparkline { width: 96px; height: 28px; display: block; }
  .share-wrap { display: flex; align-items: center; gap: 8px; min-width: 110px; }
  .share-bar { flex: 1 1 auto; height: 6px; background: #10151f; border-radius: 4px; overflow: hidden; }
  .share-fill { height: 100%; border-radius: 4px; transition: width .4s ease; }
  .share-pct { font-size: 0.72rem; color: #8b93a7; font-variant-numeric: tabular-nums; min-width: 42px; text-align: right; }
  .live-monitor-note { font-weight: 400; letter-spacing: 0.02em; text-transform: none; font-size: 0.72rem; color: #8b93a7; }
  .live-legend { display: flex; flex-wrap: wrap; gap: 8px 18px; margin: 6px 0 2px; padding: 0 4px; font-size: 0.78rem; }
  .live-legend .item { display: flex; align-items: center; gap: 7px; color: #c8cfdd; }
  .live-legend .dot { width: 11px; height: 3px; border-radius: 2px; display: inline-block; flex: 0 0 auto; }
  .live-legend .rate { color: #8b93a7; font-variant-numeric: tabular-nums; }
  .cal-months { display: flex; flex-wrap: wrap; gap: 14px; margin-top: 10px; }
  .cal-month { background: #10151f; border: 1px solid #232b3d; border-radius: 10px; padding: 10px 12px 8px; }
  .cal-month-title { font-size: 0.74rem; color: #aeb6c6; margin-bottom: 8px; font-weight: 600; }
  .cal-grid { display: grid; grid-auto-flow: column; grid-template-rows: repeat(7, 11px); gap: 3px; }
  .cal-cell { width: 11px; height: 11px; border-radius: 2.5px; border: none; padding: 0; cursor: pointer; transition: transform .1s ease; background: #1c2333; }
  .cal-cell:hover:not(:disabled) { transform: scale(1.4); }
  .cal-cell.selected { outline: 2px solid #5b9bf5; outline-offset: 1px; }
  .cal-cell.spacer { visibility: hidden; pointer-events: none; }
  .cal-cell:disabled { cursor: default; opacity: 0.35; }
  .cal-legend { display: flex; align-items: center; gap: 5px; margin-top: 12px; font-size: 0.72rem; color: #8b93a7; justify-content: flex-end; }
  .cal-legend .swatch { width: 11px; height: 11px; border-radius: 2.5px; }
  .day-detail { margin-top: 12px; background: #10151f; border: 1px solid #232b3d; border-radius: 10px; padding: 12px 14px; }
  .day-detail h3 { margin: 0 0 8px; font-size: 0.8rem; color: #aeb6c6; text-transform: uppercase; letter-spacing: 0.08em; font-weight: 600; }
  .day-detail .detail-section-title { font-size: 0.7rem; color: #8b93a7; text-transform: uppercase; letter-spacing: 0.07em; margin: 12px 0 6px; }
  .day-detail table { font-size: 0.8rem; white-space: nowrap; }
  .day-detail th { color: #8b93a7; font-size: 0.66rem; text-transform: uppercase; letter-spacing: 0.06em; padding: 6px 10px; text-align: left; border-bottom: 1px solid #232b3d; }
  .day-detail td { padding: 6px 10px; border-bottom: 1px solid #1c2333; vertical-align: middle; }
  .day-detail tr:last-child td { border-bottom: none; }
  .day-detail .muted { color: #8b93a7; font-size: 0.8rem; }
  .footer-note { margin-top: 10px; font-size: 0.72rem; color: #5c6478; }
  footer { color: #5c6478; font-size: 0.75rem; padding: 20px 24px 34px; text-align: center; }
  @media (max-width: 700px) {
    .name { max-width: 130px; }
    h1 { font-size: 1rem; }
  }
</style>
</head>
<body>
<header>
  <h1>Hermes Token Usage</h1>
  <div class="header-meta">
    <span id="liveBadge" class="live-badge">● LIVE</span>
    <span id="generatedAt">Loading…</span>
  </div>
</header>
<div id="degradedBanner"></div>
<div id="errorBanner"></div>
<main>
  <div class="cards" id="summaryCards"></div>
  <div id="liveDelta" class="live-delta hidden" aria-live="polite"></div>
  <h2>Per-model usage</h2>
  <div class="table-wrap">
  <table id="modelsTable">
    <thead><tr><th>Model</th><th class="num">Sessions</th><th class="num">API calls</th><th class="num">Input</th><th class="num">Output</th><th class="num">Total</th><th>Share</th><th>14d trend</th><th class="num">Est. cost</th><th>Last seen</th></tr></thead>
    <tbody id="modelsBody"></tbody>
  </table>
  </div>
  <h2>Live monitor <span class="live-monitor-note">· tokens since page load · sliding 15-minute window</span></h2>
  <div id="livemonitor" class="chart-card">
    <svg id="livemonitorSvg" viewBox="0 0 760 260" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Live token usage, one line per top model"></svg>
    <div id="livemonitorLegend" class="live-legend"></div>
  </div>
  <h2>14-day token trend</h2>
  <div id="linechart" class="chart-card">
    <svg id="trendSvg" viewBox="0 0 760 280" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Daily token usage line chart"></svg>
    <div class="legend" id="trendLegend"></div>
  </div>
  <h2>Usage calendar <span class="live-monitor-note">· last 6 months · click a date for details</span></h2>
  <div id="calendar" class="chart-card">
    <div id="calendarMonths" class="cal-months"></div>
    <div class="cal-legend" id="calLegend"></div>
    <div id="dayDetail" class="day-detail" style="display:none"></div>
  </div>
  <h2>Recent sessions</h2>
  <div class="table-wrap">
  <table id="sessionsTable">
    <thead><tr><th>ID</th><th>Source</th><th>Model</th><th>Name</th><th class="num">Input</th><th class="num">Output</th><th class="num">Total</th><th class="num">Cost</th><th>Started</th><th>Ended</th><th></th></tr></thead>
    <tbody id="sessionsBody"></tbody>
  </table>
  </div>
</main>
<footer>Refreshes every 5 s · local read-only view of the Hermes state database</footer>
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

  function last14Days() {
    const today = new Date();
    const out = [];
    for (let i = 13; i >= 0; i--) {
      const d = new Date(today.getTime() - i * DAY_MS);
      out.push(fmtDateKey(d));
    }
    return out;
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

  function renderSummary(summary) {
    const prev = prevSummary;
    const cards = [
      { label: 'Total tokens', key: 'total_tokens', kind: 'tokens', value: fmtTokens(summary.total_tokens), sub: 'in ' + fmtTokens(summary.input_tokens) + ' · out ' + fmtTokens(summary.output_tokens) },
      { label: 'Sessions', key: 'sessions', kind: 'count', value: String(summary.sessions), sub: String(summary.active_sessions) + ' active' },
      { label: 'Est. cost', key: 'estimated_cost_usd', kind: 'cost', value: fmtCost(summary.estimated_cost_usd), sub: 'all models' },
      { label: 'Input', key: 'input_tokens', kind: 'tokens', value: fmtTokens(summary.input_tokens), sub: 'prompt tokens' },
      { label: 'Output', key: 'output_tokens', kind: 'tokens', value: fmtTokens(summary.output_tokens), sub: 'completion tokens' },
      { label: 'Cache read', key: 'cache_read_tokens', kind: 'tokens', value: fmtTokens(summary.cache_read_tokens), sub: 'cache' },
      { label: 'Cache write', key: 'cache_write_tokens', kind: 'tokens', value: fmtTokens(summary.cache_write_tokens), sub: 'cache' },
      { label: 'Active sessions', key: 'active_sessions', kind: 'count', value: String(summary.active_sessions), sub: String(summary.sessions) + ' total' },
    ];
    const box = $('summaryCards');
    box.textContent = '';
    for (const c of cards) {
      const card = el('div', 'card');
      card.appendChild(el('div', 'label', c.label));
      card.appendChild(el('div', 'value', c.value));
      if (prev) {
        const delta = (Number(summary[c.key]) || 0) - (Number(prev[c.key]) || 0);
        const deltaText = c.kind === 'cost' ? fmtDeltaCost(delta) : c.kind === 'count' ? fmtDeltaCount(delta) : fmtDeltaTokens(delta);
        const deltaEl = el('div', 'delta', deltaText);
        if (!deltaText) deltaEl.style.visibility = 'hidden';
        card.appendChild(deltaEl);
      } else {
        card.appendChild(el('div', 'delta', ''));
      }
      card.appendChild(el('div', 'sub', c.sub));
      box.appendChild(card);
    }
    const live = $('liveDelta');
    live.textContent = '';
    if (prev) {
      const dTokens = (Number(summary.total_tokens) || 0) - (Number(prev.total_tokens) || 0);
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
        live.classList.remove('hidden');
      } else {
        live.appendChild(document.createTextNode('Since last refresh: no change'));
        live.classList.remove('hidden');
      }
    } else {
      live.classList.add('hidden');
    }
    prevSummary = JSON.parse(JSON.stringify(summary || {}));
  }

  function renderModels(models, indexMap, dates, byDateModel, totalAll) {
    const body = $('modelsBody');
    body.textContent = '';
    for (const m of models || []) {
      const tr = el('tr');
      const color = colorFor(m.model, indexMap);
      const tdName = el('td', 'name');
      const dot = el('span');
      dot.style.display = 'inline-block';
      dot.style.width = '9px';
      dot.style.height = '9px';
      dot.style.borderRadius = '2px';
      dot.style.marginRight = '7px';
      dot.style.verticalAlign = 'middle';
      dot.style.backgroundColor = color;
      tdName.appendChild(dot);
      tdName.appendChild(document.createTextNode(m.model || ''));
      tr.appendChild(tdName);
      tr.appendChild(el('td', 'num', String(m.sessions)));
      tr.appendChild(el('td', 'num', String(m.api_calls)));
      tr.appendChild(el('td', 'num', fmtTokens(m.input_tokens)));
      tr.appendChild(el('td', 'num', fmtTokens(m.output_tokens)));
      tr.appendChild(el('td', 'num', fmtTokens(m.total_tokens)));
      const share = totalAll > 0 ? (m.total_tokens / totalAll) : 0;
      const tdShare = el('td');
      const shareWrap = el('div', 'share-wrap');
      const shareBar = el('div', 'share-bar');
      const shareFill = el('div', 'share-fill');
      shareFill.style.width = (share * 100).toFixed(1) + '%';
      shareFill.style.backgroundColor = color;
      shareBar.appendChild(shareFill);
      shareWrap.appendChild(shareBar);
      shareWrap.appendChild(el('span', 'share-pct', (share * 100).toFixed(1) + '%'));
      tdShare.appendChild(shareWrap);
      tr.appendChild(tdShare);
      const tdSpark = el('td');
      tdSpark.appendChild(sparklineFor(m.model, dates, byDateModel, color));
      tr.appendChild(tdSpark);
      tr.appendChild(el('td', 'num', fmtCost(m.estimated_cost_usd)));
      tr.appendChild(el('td', 'rel', relTime(m.last_seen_iso)));
      body.appendChild(tr);
    }
    if (!models || models.length === 0) {
      const tr = el('tr');
      tr.appendChild(el('td', 'name', 'No model usage recorded yet'));
      for (let i = 0; i < 9; i++) tr.appendChild(el('td', null, ''));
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

  function renderTrend(rows, models, byDateModel) {
    const svg = $('trendSvg');
    const legend = $('trendLegend');
    svg.textContent = '';
    legend.textContent = '';

    const dates = last14Days();
    byDateModel = byDateModel || buildByDateModel(rows);

    const indexMap = modelIndexMap(models);

    // rank models by total tokens in the 14-day window
    const modelTotals = new Map();
    for (const [d, m] of byDateModel) {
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
    }));
    const otherTotal = otherNames.reduce((sum, n) => sum + (modelTotals.get(n) || 0), 0);
    if (otherNames.length) {
      seriesMeta.push({ key: '__other__', label: 'other', color: OTHER_COLOR, total: otherTotal });
    }

    const seriesData = seriesMeta.map((s) => dates.map((d) => {
      const m = byDateModel.get(d);
      if (!m) return 0;
      if (s.key === '__other__') {
        let sum = 0;
        for (const n of otherNames) sum += (m.get(n) || 0);
        return sum;
      }
      return m.get(s.key) || 0;
    }));

    for (const s of seriesMeta) {
      const item = el('span', 'item');
      const dot = el('span', 'dot');
      dot.style.backgroundColor = s.color;
      item.appendChild(dot);
      item.appendChild(el('span', null, s.label));
      item.appendChild(el('span', 'total', fmtTokens(s.total)));
      legend.appendChild(item);
    }

    if (seriesData.length === 0 || !seriesData.some((arr) => arr.some((v) => v > 0))) {
      svg.appendChild(svgEl('text', { x: 380, y: 140, 'text-anchor': 'middle', fill: '#8b93a7', 'font-size': 14 }, 'No trend data'));
      return;
    }

    const W = 760, H = 280, padL = 50, padR = 16, padTop = 18, padBottom = 34;
    const innerW = W - padL - padR;
    const innerH = H - padTop - padBottom;
    const allValues = seriesData.flat();
    const maxVal = Math.max(1, ...allValues);
    const slot = innerW / dates.length;
    const xAt = (i) => padL + slot * (i + 0.5);
    const yAt = (v) => padTop + innerH * (1 - v / maxVal);
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => maxVal * f);

    // horizontal gridlines + y labels
    for (const t of ticks) {
      const y = yAt(t);
      svg.appendChild(svgEl('line', { x1: padL, y1: y, x2: W - padR, y2: y, stroke: '#232b3d', 'stroke-width': 1, opacity: t === 0 ? 0.9 : 0.55 }));
      svg.appendChild(svgEl('text', { x: padL - 8, y: y + 3, 'text-anchor': 'end', fill: '#8b93a7', 'font-size': 10 }, fmtTokens(t)));
    }

    // x labels + baseline
    for (let i = 0; i < dates.length; i++) {
      svg.appendChild(svgEl('text', { x: xAt(i), y: H - 10, 'text-anchor': 'middle', fill: '#8b93a7', 'font-size': 9 }, dates[i].slice(5)));
    }

    // series, 'other' drawn FIRST so top models are painted on top (later siblings paint over earlier ones)
    const order = seriesMeta.map((s, i) => i);
    order.sort((a, b) => (seriesMeta[a].key === '__other__' ? 0 : 1) - (seriesMeta[b].key === '__other__' ? 0 : 1));

    for (const idx of order) {
      const s = seriesMeta[idx];
      const data = seriesData[idx];
      const pts = data.map((v, i) => [xAt(i), yAt(v)]);
      const line = svgEl('polyline', {
        points: pts.map((p) => p[0].toFixed(2) + ',' + p[1].toFixed(2)).join(' '),
        fill: 'none',
        stroke: s.color,
        'stroke-width': 2.2,
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
      });
      svg.appendChild(line);
      for (const p of pts) {
        svg.appendChild(svgEl('circle', { cx: p[0].toFixed(2), cy: p[1].toFixed(2), r: 2.6, fill: s.color, stroke: '#171e2e', 'stroke-width': 1.2 }));
      }
    }
  }

  function renderSessions(sessions) {
    const body = $('sessionsBody');
    body.textContent = '';
    for (const s of sessions || []) {
      const tr = el('tr');
      if (s.active) tr.className = 'active-row';
      tr.appendChild(el('td', null, s.id || ''));
      tr.appendChild(el('td', 'muted', s.source || ''));
      tr.appendChild(el('td', 'name', s.model || ''));
      tr.appendChild(el('td', 'name', s.display_name || ''));
      tr.appendChild(el('td', 'num', fmtTokens(s.input_tokens)));
      tr.appendChild(el('td', 'num', fmtTokens(s.output_tokens)));
      tr.appendChild(el('td', 'num', fmtTokens(s.total_tokens)));
      tr.appendChild(el('td', 'num', fmtCost(s.estimated_cost_usd)));
      tr.appendChild(el('td', 'rel', relTime(s.started_at_iso)));
      tr.appendChild(el('td', 'rel', s.active ? '—' : relTime(s.ended_at_iso)));
      const tdActive = el('td', null, '');
      if (s.active) tdActive.className = 'active-mark';
      tdActive.textContent = s.active ? '● live' : '';
      tr.appendChild(tdActive);
      body.appendChild(tr);
    }
    if (!sessions || sessions.length === 0) {
      const tr = el('tr');
      tr.appendChild(el('td', 'name', 'No sessions recorded yet'));
      for (let i = 0; i < 10; i++) tr.appendChild(el('td', null, ''));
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
  let liveSamples = [];        // [{ t, values: { model: total } }]
  let liveInitial = null;      // { model: total } at first sample after page load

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

  function renderLiveMonitor(models) {
    const svg = $('livemonitorSvg');
    const legend = $('livemonitorLegend');
    svg.textContent = '';
    legend.textContent = '';
    const now = Date.now();
    const windowStart = now - LIVE_WINDOW_MS;
    const initial = liveInitial || {};

    // token accrual since page load per model (latest sample)
    const latest = liveSamples[liveSamples.length - 1];
    const topModels = [];
    if (latest) {
      for (const [model, v] of Object.entries(latest.values)) {
        const acc = Math.max(0, v - (initial[model] === undefined ? v : initial[model]));
        if (acc > 0) topModels.push({ model, accrued: acc, color: null });
      }
      topModels.sort((a, b) => b.accrued - a.accrued);
    }
    topModels.sort((a, b) => b.accrued - a.accrued);
    const top = topModels.slice(0, 5);

    if (top.length === 0) {
      svg.appendChild(svgEl('text', { x: 380, y: 130, 'text-anchor': 'middle', fill: '#8b93a7', 'font-size': 14 }, 'Waiting for live data…'));
      return;
    }

    // stable colors: index in the models list from the latest stats payload
    const indexMap = modelIndexMap(models);
    for (const m of top) m.color = colorFor(m.model, indexMap);

    // per-series points within the window
    const series = top.map((m) => {
      const pts = [];
      for (const s of liveSamples) {
        const acc = liveAccruedAt(m.model, s, initial);
        if (acc !== null) pts.push({ t: s.t, acc });
      }
      return { ...m, pts, rate: liveRate(m.model, liveSamples, initial) };
    });

    const W = 760, H = 260, padL = 54, padR = 18, padTop = 18, padBottom = 30;
    const innerW = W - padL - padR;
    const innerH = H - padTop - padBottom;
    const t0 = windowStart, t1 = now;
    const xAt = (t) => padL + innerW * (t - t0) / (t1 - t0);
    const maxVal = Math.max(1, ...series.flatMap((s) => s.pts.map((p) => p.acc)));
    const yAt = (v) => padTop + innerH * (1 - v / maxVal);

    // legend (above chart): rate per line
    for (const s of series) {
      const item = el('span', 'item');
      const dot = el('span', 'dot');
      dot.style.backgroundColor = s.color;
      item.appendChild(dot);
      item.appendChild(el('span', null, s.model));
      const rate = el('span', 'rate');
      const acc = s.pts.length ? s.pts[s.pts.length - 1].acc : 0;
      rate.textContent = Math.round(s.rate).toLocaleString() + ' tok/min · ' + fmtTokens(acc) + ' accrued';
      item.appendChild(rate);
      legend.appendChild(item);
    }

    // gridlines + y labels
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => maxVal * f);
    for (const t of ticks) {
      const y = yAt(t);
      svg.appendChild(svgEl('line', { x1: padL, y1: y, x2: W - padR, y2: y, stroke: '#232b3d', 'stroke-width': 1, opacity: t === 0 ? 0.9 : 0.5 }));
      svg.appendChild(svgEl('text', { x: padL - 8, y: y + 3, 'text-anchor': 'end', fill: '#8b93a7', 'font-size': 10 }, fmtTokens(t)));
    }

    // x labels: 15min..now, every 3 min
    for (let i = 0; i <= 5; i++) {
      const t = t0 + (t1 - t0) * (i / 5);
      const label = i === 5 ? 'now' : Math.round((t1 - t) / 60000) + 'm';
      svg.appendChild(svgEl('text', { x: xAt(t), y: H - 8, 'text-anchor': 'middle', fill: '#8b93a7', 'font-size': 9 }, label));
    }

    // lines
    for (const s of series) {
      if (s.pts.length < 2) continue;
      const pts = s.pts.map((p) => [xAt(p.t), yAt(p.acc)]);
      svg.appendChild(svgEl('polyline', {
        points: pts.map((p) => p[0].toFixed(2) + ',' + p[1].toFixed(2)).join(' '),
        fill: 'none',
        stroke: s.color,
        'stroke-width': 2.2,
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
      }));
      // faint dots at each sample
      for (const p of pts) {
        svg.appendChild(svgEl('circle', { cx: p[0].toFixed(2), cy: p[1].toFixed(2), r: 2.4, fill: s.color }));
      }
      // endpoint badge
      const last = pts[pts.length - 1];
      svg.appendChild(svgEl('circle', { cx: last[0].toFixed(2), cy: last[1].toFixed(2), r: 4, fill: s.color, stroke: '#171e2e', 'stroke-width': 1.4 }));
    }
  }

  // ---- calendar ----
  const CAL_MONTH_NAMES = ['January','February','March','April','May','June','July','August','September','October','November','December'];
  const CAL_COLORS = ['#1f2c42', '#23405e', '#2a5074', '#316184', '#3b7492', '#47a0b8'];
  let calRows = [];
  let selectedDate = null;

  function intensityColor(total, maxTotal) {
    if (!total || total <= 0 || maxTotal <= 0) return '#1c2333';
    const lvl = Math.max(1, Math.min(6, Math.ceil(6 * total / maxTotal)));
    return CAL_COLORS[lvl - 1];
  }

  function loadCalendar() {
    return fetch('/api/calendar')
      .then((res) => res.json().catch(() => ({})).then((data) => {
        if (!res.ok) throw new Error((data && data.error) || ('Request failed (' + res.status + ')'));
        return data;
      }))
      .then((data) => {
        calRows = (data && data.calendar) || [];
        renderCalendar();
      })
      .catch(() => { /* calendar stays on last data */ });
  }

  function renderCalendar() {
    const box = $('calendarMonths');
    const legend = $('calLegend');
    box.textContent = '';
    legend.textContent = '';

    const dayTotals = new Map();
    for (const r of calRows || []) {
      if (!r || !r.date) continue;
      dayTotals.set(r.date, (dayTotals.get(r.date) || 0) + (Number(r.total_tokens) || 0));
    }
    const maxTotal = Math.max(1, ...Array.from(dayTotals.values()));

    const today = new Date();
    const todayStr = fmtDateKey(today);
    const firstMonth = new Date(today.getFullYear(), today.getMonth() - 5, 1);

    for (let i = 0; i < 6; i++) {
      const m = new Date(firstMonth.getFullYear(), firstMonth.getMonth() + i, 1);
      const monthEl = el('div', 'cal-month');
      monthEl.appendChild(el('div', 'cal-month-title', CAL_MONTH_NAMES[m.getMonth()] + ' ' + m.getFullYear()));

      const grid = el('div', 'cal-grid');
      const firstDow = new Date(m.getFullYear(), m.getMonth(), 1).getDay();
      for (let i = 0; i < firstDow; i++) grid.appendChild(el('span', 'cal-cell spacer'));

      const daysInMonth = new Date(m.getFullYear(), m.getMonth() + 1, 0).getDate();
      for (let d = 1; d <= daysInMonth; d++) {
        const date = fmtDateKey(new Date(m.getFullYear(), m.getMonth(), d));
        const total = dayTotals.get(date) || 0;
        const future = date > todayStr;
        const cell = el('button', 'cal-cell');
        cell.type = 'button';
        cell.title = date + (total ? ' · ' + fmtTokens(total) + ' tokens' : ' · no tokens');
        if (future) {
          cell.disabled = true;
          cell.classList.add('muted');
        } else {
          cell.style.backgroundColor = intensityColor(total, maxTotal);
          cell.addEventListener('click', () => {
            selectedDate = date;
            renderCalendar();
            loadDay(date);
          });
        }
        if (selectedDate && date === selectedDate) cell.classList.add('selected');
        grid.appendChild(cell);
      }
      monthEl.appendChild(grid);
      box.appendChild(monthEl);
    }

    legend.appendChild(el('span', null, 'Less'));
    for (let i = 0; i < 6; i++) {
      const sw = el('span', 'swatch');
      sw.style.backgroundColor = CAL_COLORS[i];
      legend.appendChild(sw);
    }
    legend.appendChild(el('span', null, 'More'));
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

  function loadDay(date) {
    const panel = $('dayDetail');
    panel.style.display = 'block';
    panel.textContent = '';
    panel.appendChild(el('h3', null, date));
    const loading = el('div', 'muted', 'Loading…');
    panel.appendChild(loading);
    return fetch('/api/day/' + encodeURIComponent(date))
      .then((res) => res.json().catch(() => ({})).then((data) => {
        if (!res.ok) throw new Error((data && data.error) || ('Request failed (' + res.status + ')'));
        return data;
      }))
      .then((data) => renderDayDetail(data, date))
      .catch((err) => {
        panel.textContent = '';
        panel.appendChild(el('h3', null, date));
        panel.appendChild(el('div', 'muted', String(err && err.message ? err.message : err)));
      });
  }

  function renderDayDetail(data, date) {
    const panel = $('dayDetail');
    panel.textContent = '';
    panel.appendChild(el('h3', null, date + ' — detail'));
    const models = (data && data.models) || [];
    const sessions = (data && data.sessions) || [];
    if (!models.length && !sessions.length) {
      panel.appendChild(el('div', 'muted', 'No usage recorded on ' + date + '.'));
      return;
    }
    if (models.length) {
      panel.appendChild(el('div', 'detail-section-title', 'Per-model breakdown'));
      const rows = models.map((m) => [
        m.model || '',
        String(m.sessions),
        String(m.api_calls),
        fmtTokens(m.input_tokens),
        fmtTokens(m.output_tokens),
        fmtTokens(m.total_tokens),
        fmtCost(m.estimated_cost_usd),
      ]);
      panel.appendChild(makeTable(
        ['Model', 'Sessions', 'API calls', 'Input', 'Output', 'Total', 'Cost'],
        rows,
        new Set([1, 2, 3, 4, 5, 6])));
    }
    if (sessions.length) {
      panel.appendChild(el('div', 'detail-section-title', 'Sessions on ' + date));
      const rows = sessions.map((s) => [
        s.id || '',
        s.source || '',
        s.model || '',
        s.display_name || '',
        fmtTokens(s.input_tokens),
        fmtTokens(s.output_tokens),
        fmtTokens(s.total_tokens),
        fmtCost(s.estimated_cost_usd),
        relTime(s.started_at_iso),
        s.active ? '● live' : (s.ended_at_iso || '—'),
      ]);
      panel.appendChild(makeTable(
        ['ID', 'Source', 'Model', 'Name', 'Input', 'Output', 'Total', 'Cost', 'Started', 'Ended'],
        rows,
        new Set([4, 5, 6, 7])));
    } else {
      panel.appendChild(el('div', 'muted', 'No sessions on ' + date + '.'));
    }
  }

  function render(payload) {
    hideBanners();
    renderFresh(payload);
    $('generatedAt').textContent = payload.generated_at ? 'Updated ' + payload.generated_at : '';
    if (payload.degraded) {
      const banner = $('degradedBanner');
      banner.textContent = 'Showing last good data — the usage database could not be read just now.';
      banner.style.display = 'block';
    }
    const summary = payload.summary || {};
    const models = payload.models || [];
    const trend = payload.trend || [];
    renderSummary(summary);
    const indexMap = modelIndexMap(models);
    const dates = last14Days();
    const byDateModel = buildByDateModel(trend);
    const totalAll = models.reduce((sum, m) => sum + (Number(m.total_tokens) || 0), 0);
    renderModels(models, indexMap, dates, byDateModel, totalAll);
    renderTrend(trend, models, byDateModel);
    renderSessions(payload.sessions || []);
    recordLiveSample(models);
    renderLiveMonitor(models);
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

  load();
  setInterval(load, 5000);
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
