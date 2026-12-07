'use client';
// Sessions table — port of renderSessions (1754-1902) + renderFleetInsights (1197-1222).

import React, { useState } from 'react';
import { fmtTokens, fmtHm, relTime, colorFor, modelIndexMap } from '../lib/format-client';
import { tierForModel } from './ModelsTable';
import type { SessionRow } from '../lib/types';

interface SessionsTableProps {
  sessions: SessionRow[];
  onInspect: (id: string) => void;
}

export function SessionsTable({ sessions, onInspect }: SessionsTableProps) {
  const [viewMode, setViewMode] = useState<'tree' | 'flat'>('tree');
  const [sourceFilter, setSourceFilter] = useState<string>('all');

  const indexMap = modelIndexMap(sessions);

  // Build source filter pills
  const counts = new Map<string, number>();
  for (const s of sessions) {
    const src = (s.source || 'other').toLowerCase();
    counts.set(src, (counts.get(src) || 0) + 1);
  }

  const filtered =
    sourceFilter === 'all'
      ? sessions
      : sessions.filter((s) => (s.source || 'other').toLowerCase() === sourceFilter);

  const maxTok = Math.max(1, ...filtered.map((s) => Number(s.total_tokens) || 0));

  // Build tree ordering when in tree mode
  let displayList: Array<{ s: SessionRow; isChild: boolean; childCount: number }> = filtered.map((s) => ({
    s,
    isChild: false,
    childCount: 0,
  }));

  if (viewMode === 'tree') {
    const byId = new Map(filtered.map((s) => [s.id, s]));
    const childrenOf = new Map<string, SessionRow[]>();
    const roots: SessionRow[] = [];

    for (const s of filtered) {
      if (s.parent_session_id && byId.has(s.parent_session_id)) {
        if (!childrenOf.has(s.parent_session_id)) childrenOf.set(s.parent_session_id, []);
        childrenOf.get(s.parent_session_id)!.push(s);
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

  const tot = filtered.reduce((sum, s) => sum + (Number(s.total_tokens) || 0), 0);

  return (
    <div className="section-card" data-section="overview sessions">
      <div className="section-head">
        <div>
          <h2 className="section-title">Sessions</h2>
          <span className="section-sub">
            {filtered.length} sessions · {fmtTokens(tot)} tokens · click any row to inspect
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          <div className="range-pills" role="group" aria-label="Session view mode">
            <button
              type="button"
              className={`range-pill ${viewMode === 'tree' ? 'is-active' : ''}`}
              onClick={() => setViewMode('tree')}
            >
              Tree
            </button>
            <button
              type="button"
              className={`range-pill ${viewMode === 'flat' ? 'is-active' : ''}`}
              onClick={() => setViewMode('flat')}
            >
              Flat
            </button>
          </div>
          <div className="range-pills" role="group" aria-label="Filter sessions by source">
            <button
              type="button"
              className={`range-pill ${sourceFilter === 'all' ? 'is-active' : ''}`}
              onClick={() => setSourceFilter('all')}
            >
              All {sessions.length}
            </button>
            {[...counts.entries()]
              .sort((a, b) => b[1] - a[1])
              .map(([src, cnt]) => {
                const nice = src.charAt(0).toUpperCase() + src.slice(1);
                return (
                  <button
                    key={src}
                    type="button"
                    className={`range-pill ${sourceFilter === src ? 'is-active' : ''}`}
                    onClick={() => setSourceFilter(src)}
                  >
                    {nice} {cnt}
                  </button>
                );
              })}
          </div>
        </div>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Session</th>
              <th>Source</th>
              <th>Model</th>
              <th className="num">Input</th>
              <th className="num">Output</th>
              <th className="num">Total</th>
              <th className="num">Calls / Cache</th>
              <th>Health</th>
              <th className="num">Time</th>
            </tr>
          </thead>
          <tbody>
            {displayList.length === 0 ? (
              <tr>
                <td className="name muted">No sessions recorded for this filter</td>
                {Array.from({ length: 8 }).map((_, i) => (
                  <td key={i}></td>
                ))}
              </tr>
            ) : (
              displayList.map((entry, idx) => {
                const s = entry.s;
                const color = colorFor(s.model, indexMap);
                const tier = tierForModel(s.model);
                const callsStr = (s.api_call_count || 0) + 'c' + (s.cache_hit_pct ? ' · ' + s.cache_hit_pct + '%' : '');
                const timeStr = s.active
                  ? fmtHm(s.started_at_iso) + ' → running'
                  : fmtHm(s.started_at_iso) + ' → ' + fmtHm(s.ended_at_iso);

                return (
                  <tr key={idx} className="sess-row-click" onClick={() => onInspect(s.id)}>
                    <td style={entry.isChild ? { paddingLeft: '26px' } : undefined}>
                      {entry.isChild && <span className="tree-child-prefix">└─</span>}
                      {s.active && <span className="kpi-live-dot"></span>}
                      {s.id || ''}
                      {entry.childCount > 0 && (
                        <span className="sub-badge">+{entry.childCount} sub</span>
                      )}
                    </td>
                    <td>
                      <span className="source-pill">{s.source || '—'}</span>
                    </td>
                    <td className="name">
                      <span
                        style={{
                          display: 'inline-block',
                          width: '7px',
                          height: '7px',
                          borderRadius: '2px',
                          marginRight: '7px',
                          verticalAlign: 'middle',
                          backgroundColor: color,
                        }}
                      ></span>
                      {s.model || ''}
                      <span className={`tier-chip tier-${tier}`}>{tier}</span>
                      {(s.tool_call_count || 0) > 40 && (
                        <span className="cap-badge">{s.tool_call_count}t</span>
                      )}
                      {(s.input_tokens || 0) > 50000 && <span className="cap-badge">high ctx</span>}
                    </td>
                    <td className="num muted">{fmtTokens(s.input_tokens)}</td>
                    <td className="num muted">{fmtTokens(s.output_tokens)}</td>
                    <td className="num">
                      <div className="sess-total-wrap">
                        <span style={{ fontWeight: 650 }}>{fmtTokens(s.total_tokens)}</span>
                        <span className="sess-bar">
                          <span
                            className="sess-fill"
                            style={{
                              width: Math.max(2, ((Number(s.total_tokens) || 0) / maxTok) * 100).toFixed(1) + '%',
                              backgroundColor: color,
                            }}
                          ></span>
                        </span>
                      </div>
                    </td>
                    <td className="num muted">{callsStr}</td>
                    <td>
                      <HealthPill health={s.health} />
                    </td>
                    <td className={s.active ? 'num sess-time-live' : 'num rel'}>{timeStr}</td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// Port renderHealthPill (1748-1752)
function HealthPill({ health }: { health: string }) {
  const h = health || 'ok';
  const labels: Record<string, string> = { ok: '● ok', retry: '↻ retry', loop: '⚠ loop', heavy: '⚡ heavy' };
  return <span className={`health-pill health-${h}`}>{labels[h] || h}</span>;
}

// Port renderFleetInsights (1197-1222) — export for use in Shell
export function FleetInsights({ sessions }: { sessions: SessionRow[] }) {
  const list = sessions || [];
  if (!list.length) return null;

  const subs = list.filter((s) => (s.source || '').toLowerCase() === 'subagent');
  const tinySubs = subs.filter((s) => tierForModel(s.model) === 'tiny');
  const overTools = list.filter((s) => (s.tool_call_count || 0) > 40);
  const highCtx = list.filter((s) => (s.input_tokens || 0) > 50000);

  const bullets: string[] = [];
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

  if (bullets.length === 0) return null;

  return (
    <div className="fleet-insights">
      {bullets.slice(0, 3).map((txt, i) => (
        <div key={i} className="fleet-bullet">
          • {txt}
        </div>
      ))}
    </div>
  );
}
