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
  header { padding: 18px 24px; border-bottom: 1px solid #232b3d; display: flex; align-items: baseline; gap: 16px; flex-wrap: wrap; }
  h1 { font-size: 1.25rem; margin: 0; }
  #generatedAt { color: #8b93a7; font-size: 0.8rem; }
  #degradedBanner, #errorBanner { display: none; padding: 8px 24px; font-size: 0.85rem; border-bottom: 1px solid #232b3d; }
  #degradedBanner { background: #3b2a12; color: #ffcf87; }
  #errorBanner { background: #3a1a1a; color: #ffb0b0; }
  main { padding: 20px 24px; max-width: 1440px; margin: 0 auto; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
  .card { background: #171e2e; border: 1px solid #232b3d; border-radius: 10px; padding: 12px 14px; }
  .card .label { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.06em; color: #8b93a7; }
  .card .value { font-size: 1.3rem; font-weight: 700; margin-top: 4px; }
  .card .sub { font-size: 0.72rem; color: #8b93a7; margin-top: 2px; }
  h2 { font-size: 1.05rem; margin: 28px 0 10px; color: #aeb6c6; }
  table { width: 100%; border-collapse: collapse; background: #171e2e; border: 1px solid #232b3d; border-radius: 10px; overflow: hidden; font-size: 0.85rem; }
  thead th { text-align: left; padding: 8px 10px; background: #10151f; color: #8b93a7; font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.05em; border-bottom: 1px solid #232b3d; white-space: nowrap; }
  tbody td { padding: 7px 10px; border-bottom: 1px solid #1c2333; }
  tbody tr:last-child td { border-bottom: none; }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .name { max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #trendChart { background: #171e2e; border: 1px solid #232b3d; border-radius: 10px; padding: 14px 14px 8px; }
  svg { width: 100%; height: 230px; display: block; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 6px 0 8px; font-size: 0.78rem; }
  .legend .item { display: flex; align-items: center; gap: 6px; }
  .legend .dot { width: 10px; height: 10px; border-radius: 2px; display: inline-block; flex: 0 0 auto; }
  .active-mark { color: #4ade80; font-weight: 700; }
  footer { color: #5c6478; font-size: 0.75rem; padding: 18px 24px 30px; text-align: center; }
</style>
</head>
<body>
<header>
  <h1>Hermes Token Usage</h1>
  <span id="generatedAt">Loading…</span>
</header>
<div id="degradedBanner"></div>
<div id="errorBanner"></div>
<main>
  <div class="cards" id="summaryCards"></div>
  <h2>Per-model usage</h2>
  <table id="modelsTable">
    <thead><tr><th>Model</th><th class="num">Sessions</th><th class="num">API calls</th><th class="num">Input</th><th class="num">Output</th><th class="num">Total</th><th class="num">Est. cost</th><th>Last seen</th></tr></thead>
    <tbody id="modelsBody"></tbody>
  </table>
  <h2>14-day token trend</h2>
  <div id="trendChart">
    <svg id="trendSvg" viewBox="0 0 720 230" preserveAspectRatio="none" role="img" aria-label="Daily token usage stacked bar chart"></svg>
    <div class="legend" id="trendLegend"></div>
  </div>
  <h2>Recent sessions</h2>
  <table id="sessionsTable">
    <thead><tr><th>ID</th><th>Source</th><th>Model</th><th>Name</th><th class="num">Input</th><th class="num">Output</th><th class="num">Total</th><th class="num">Cost</th><th>Started</th><th>Ended</th><th></th></tr></thead>
    <tbody id="sessionsBody"></tbody>
  </table>
</main>
<footer>Refreshes every 5 s · local read-only view of the Hermes state database</footer>
<script>
(function () {
  const $ = (id) => document.getElementById(id);
  const PALETTE = ['#5b9bf5', '#f59e0b', '#34d399', '#f472b6', '#a78bfa', '#22d3ee', '#f87171', '#facc15', '#4ade80', '#fb923c', '#94a3b8', '#c084fc'];

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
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

  function modelIndexMap(models) {
    const map = new Map();
    (models || []).forEach((m, i) => map.set(m.model, i));
    return map;
  }

  function colorFor(model, indexMap) {
    const i = indexMap.has(model) ? indexMap.get(model) : 0;
    return PALETTE[i % PALETTE.length];
  }

  function renderSummary(summary) {
    const cards = [
      ['Total tokens', fmtTokens(summary.total_tokens), 'in ' + fmtTokens(summary.input_tokens) + ' · out ' + fmtTokens(summary.output_tokens)],
      ['Sessions', String(summary.sessions), String(summary.active_sessions) + ' active'],
      ['Est. cost', fmtCost(summary.estimated_cost_usd), 'all models'],
      ['Input', fmtTokens(summary.input_tokens), 'prompt tokens'],
      ['Output', fmtTokens(summary.output_tokens), 'completion tokens'],
      ['Cache read', fmtTokens(summary.cache_read_tokens), 'cache'],
      ['Cache write', fmtTokens(summary.cache_write_tokens), 'cache'],
      ['Active sessions', String(summary.active_sessions), String(summary.sessions) + ' total'],
    ];
    const box = $('summaryCards');
    box.textContent = '';
    for (const [label, value, sub] of cards) {
      const card = el('div', 'card');
      card.appendChild(el('div', 'label', label));
      card.appendChild(el('div', 'value', value));
      card.appendChild(el('div', 'sub', sub));
      box.appendChild(card);
    }
  }

  function renderModels(models, indexMap) {
    const body = $('modelsBody');
    body.textContent = '';
    for (const m of models || []) {
      const tr = el('tr');
      const tdName = el('td', 'name');
      const dot = el('span');
      dot.style.display = 'inline-block';
      dot.style.width = '9px';
      dot.style.height = '9px';
      dot.style.borderRadius = '2px';
      dot.style.marginRight = '7px';
      dot.style.verticalAlign = 'middle';
      dot.style.backgroundColor = colorFor(m.model, indexMap);
      tdName.appendChild(dot);
      tdName.appendChild(document.createTextNode(m.model || ''));
      tr.appendChild(tdName);
      tr.appendChild(el('td', 'num', String(m.sessions)));
      tr.appendChild(el('td', 'num', String(m.api_calls)));
      tr.appendChild(el('td', 'num', fmtTokens(m.input_tokens)));
      tr.appendChild(el('td', 'num', fmtTokens(m.output_tokens)));
      tr.appendChild(el('td', 'num', fmtTokens(m.total_tokens)));
      tr.appendChild(el('td', 'num', fmtCost(m.estimated_cost_usd)));
      tr.appendChild(el('td', null, m.last_seen_iso || '—'));
      body.appendChild(tr);
    }
    if (!models || models.length === 0) {
      const tr = el('tr');
      tr.appendChild(el('td', 'name', 'No model usage recorded yet'));
      tr.appendChild(el('td', 'num', ''));
      tr.appendChild(el('td', 'num', ''));
      tr.appendChild(el('td', 'num', ''));
      tr.appendChild(el('td', 'num', ''));
      tr.appendChild(el('td', 'num', ''));
      tr.appendChild(el('td', 'num', ''));
      tr.appendChild(el('td', null, ''));
      body.appendChild(tr);
    }
  }

  function svgEl(name, attrs, text) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', name);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, String(v));
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function renderTrend(rows, models) {
    const svg = $('trendSvg');
    const legend = $('trendLegend');
    svg.textContent = '';
    legend.textContent = '';

    const byDate = new Map();
    for (const r of rows || []) {
      if (!r || !r.date || !r.model) continue;
      if (!byDate.has(r.date)) byDate.set(r.date, new Map());
      const m = byDate.get(r.date);
      m.set(r.model, (m.get(r.model) || 0) + (Number(r.total_tokens) || 0));
    }
    const dates = [...byDate.keys()].sort().slice(-14);
    const indexMap = modelIndexMap(models);

    const uniq = new Set();
    for (const d of dates) for (const m of byDate.get(d).keys()) uniq.add(m);
    const modelNames = [...uniq];

    for (const m of modelNames) {
      const item = el('span', 'item');
      const dot = el('span', 'dot');
      dot.style.backgroundColor = colorFor(m, indexMap);
      item.appendChild(dot);
      item.appendChild(el('span', null, m));
      legend.appendChild(item);
    }

    if (dates.length === 0) {
      svg.appendChild(svgEl('text', { x: 360, y: 115, 'text-anchor': 'middle', fill: '#8b93a7', 'font-size': 14 }, 'No trend data'));
      return;
    }

    const W = 720, H = 230, padX = 34, padTop = 26, padBottom = 28;
    const innerW = W - padX * 2;
    const innerH = H - padTop - padBottom;
    const totals = dates.map((d) => [...byDate.get(d).values()].reduce((a, b) => a + b, 0));
    const maxTotal = Math.max(1, ...totals);
    const slot = innerW / dates.length;
    const barW = Math.min(46, slot * 0.58);

    for (let i = 0; i < dates.length; i++) {
      const d = dates[i];
      const x = padX + slot * i + (slot - barW) / 2;
      let cursorY = padTop + innerH;

      const parts = [...byDate.get(d).entries()];
      for (const [model, val] of parts) {
        const h = (val / maxTotal) * innerH;
        cursorY -= h;
        svg.appendChild(svgEl('rect', {
          x: String(x), y: String(cursorY), width: String(barW), height: String(Math.max(h, 0)),
          fill: colorFor(model, indexMap), rx: 2,
        }));
      }

      const total = totals[i];
      const topY = cursorY;
      svg.appendChild(svgEl('text', {
        x: String(x + barW / 2), y: String(Math.max(topY - 5, 10)),
        'text-anchor': 'middle', fill: '#e6e9f0', 'font-size': 10,
      }, fmtTokens(total)));

      svg.appendChild(svgEl('text', {
        x: String(x + barW / 2), y: String(H - 8),
        'text-anchor': 'middle', fill: '#8b93a7', 'font-size': 10,
      }, d.slice(5)));
    }
  }

  function renderSessions(sessions) {
    const body = $('sessionsBody');
    body.textContent = '';
    for (const s of sessions || []) {
      const tr = el('tr');
      tr.appendChild(el('td', null, s.id || ''));
      tr.appendChild(el('td', null, s.source || ''));
      tr.appendChild(el('td', 'name', s.model || ''));
      tr.appendChild(el('td', 'name', s.display_name || ''));
      tr.appendChild(el('td', 'num', fmtTokens(s.input_tokens)));
      tr.appendChild(el('td', 'num', fmtTokens(s.output_tokens)));
      tr.appendChild(el('td', 'num', fmtTokens(s.total_tokens)));
      tr.appendChild(el('td', 'num', fmtCost(s.estimated_cost_usd)));
      tr.appendChild(el('td', null, s.started_at_iso || ''));
      tr.appendChild(el('td', null, s.ended_at_iso || '—'));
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

  function render(payload) {
    hideBanners();
    $('generatedAt').textContent = payload.generated_at ? 'Updated ' + payload.generated_at : '';
    if (payload.degraded) {
      const banner = $('degradedBanner');
      banner.textContent = 'Showing last good data — the usage database could not be read just now.';
      banner.style.display = 'block';
    }
    renderSummary(payload.summary || {});
    const indexMap = modelIndexMap(payload.models || []);
    renderModels(payload.models || [], indexMap);
    renderTrend(payload.trend || [], payload.models || []);
    renderSessions(payload.sessions || []);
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
