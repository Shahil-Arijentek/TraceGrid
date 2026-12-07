'use client';
// Session inspector drawer — port of renderSessionDrawer (3202-3302) + openSessionDrawer (3304-3317).

import { useEffect, useState } from 'react';
import { fmtTokens, fmtHm } from '../lib/format-client';
import { monotonePath, areaPath } from './charts';
import type { SessionDetail, SessionRow } from '../lib/types';

interface SessionDrawerProps {
  sessionId: string | null;
  onClose: () => void;
  onInspect: (id: string) => void;
}

export function SessionDrawer({ sessionId, onClose, onInspect }: SessionDrawerProps) {
  const [data, setData] = useState<SessionDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!sessionId) return;
    setLoading(true);
    setError(null);
    setData(null);
    fetch('/api/session/' + encodeURIComponent(sessionId))
      .then((res) => res.json())
      .then((d) => {
        setData(d);
        setLoading(false);
      })
      .catch(() => {
        setError('Failed to load session trace');
        setLoading(false);
      });
  }, [sessionId]);

  useEffect(() => {
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', handleEsc);
    return () => document.removeEventListener('keydown', handleEsc);
  }, [onClose]);

  if (!sessionId) return null;

  const s: Partial<SessionRow> = data?.session || {};
  const children = data?.children || [];
  const turns = data?.turns || [];

  const title = (s.id || 'Session') + (s.active ? ' · ● live' : '');
  const sub = [s.model, s.source, s.git_branch ? 'branch: ' + s.git_branch : '', s.cwd || ''].filter(Boolean).join(' · ');

  const tokTurns = turns.filter((t) => t.token_count > 0);
  const maxT = Math.max(1, ...tokTurns.map((t) => t.token_count));
  const pts: [number, number][] = tokTurns.map((t, i) => [
    6 + (i / (tokTurns.length - 1 || 1)) * 468,
    58 - (t.token_count / maxT) * 50,
  ]);

  return (
    <>
      <div className={`drawer-backdrop ${sessionId ? 'is-open' : ''}`} onClick={onClose}></div>
      <div className={`session-drawer ${sessionId ? 'is-open' : ''}`}>
        <div className="drawer-head">
          <div>
            <h2 className="drawer-title" id="drawerTitle">{loading ? sessionId : title}</h2>
            <div className="drawer-sub" id="drawerSub">
              {loading ? 'Loading session trace…' : error || sub}
            </div>
          </div>
          <button type="button" className="icon-btn" aria-label="Close inspector" onClick={onClose}>
            ✕
          </button>
        </div>

        <div className="drawer-body" id="drawerBody">
          {loading && <div className="muted">Loading…</div>}
          {error && <div className="muted">{error}</div>}

          {data && (
            <>
              <div className="drawer-kpis">
                <div className="drawer-kpi">
                  <div className="drawer-kpi-label">Cache hit</div>
                  <div className="drawer-kpi-val">{(s.cache_hit_pct || 0)}%</div>
                </div>
                <div className="drawer-kpi">
                  <div className="drawer-kpi-label">API calls</div>
                  <div className="drawer-kpi-val">{s.api_call_count || 0}</div>
                </div>
                <div className="drawer-kpi">
                  <div className="drawer-kpi-label">Tool calls</div>
                  <div className="drawer-kpi-val">{s.tool_call_count || 0}</div>
                </div>
                <div className="drawer-kpi">
                  <div className="drawer-kpi-label">Reasoning</div>
                  <div className="drawer-kpi-val">{fmtTokens(s.reasoning_tokens || 0)}</div>
                </div>
              </div>

              {tokTurns.length >= 2 && (
                <div>
                  <div className="drawer-kpi-label">Context token growth across turns</div>
                  <svg viewBox="0 0 480 64" style={{ width: '100%', height: '64px', marginTop: '6px', display: 'block' }}>
                    <path d={areaPath(pts, 58)} fill="rgba(56, 189, 248, 0.16)" />
                    <path d={monotonePath(pts)} fill="none" stroke="#38bdf8" strokeWidth={2} />
                  </svg>
                </div>
              )}

              {children.length > 0 && (
                <div>
                  <div className="drawer-kpi-label">Spawned subagents ({children.length})</div>
                  <div className="running-list" style={{ marginTop: '6px' }}>
                    {children.map((ch, i) => (
                      <div key={i} className="running-item sess-row-click" onClick={() => onInspect(ch.id)}>
                        <div className="running-left">
                          {ch.active && <span className="running-dot"></span>}
                          <div>
                            <div className="running-id">
                              {ch.id} · {ch.model || ''}
                            </div>
                            <div className="running-meta">
                              {ch.tool_call_count || 0} tools · {ch.api_call_count || 0} calls
                            </div>
                          </div>
                        </div>
                        <span className="running-tok">{fmtTokens(ch.total_tokens)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div>
                <div className="drawer-kpi-label">Turn-by-turn trace ({turns.length})</div>
                <div className="running-list" style={{ marginTop: '6px' }}>
                  {turns.length === 0 ? (
                    <div className="muted">No message turns recorded for this session</div>
                  ) : (
                    turns.map((t, i) => (
                      <div key={i} className="turn-item">
                        <div className="turn-top">
                          <span className={`turn-role turn-role-${t.role || 'user'}`}>
                            {t.role}
                            {t.tool_name ? ' · ' + t.tool_name : ''}
                          </span>
                          <span className="muted">
                            {[
                              t.token_count ? fmtTokens(t.token_count) + ' tok' : '',
                              t.compacted ? 'compacted' : '',
                              t.timestamp_iso ? fmtHm(t.timestamp_iso) : '',
                            ]
                              .filter(Boolean)
                              .join(' · ')}
                          </span>
                        </div>
                        {t.preview && <div className="turn-preview">{t.preview}</div>}
                        {t.tools && t.tools.length > 0 && (
                          <div className="turn-tools">
                            {t.tools.map((fn, j) => (
                              <span key={j} className="turn-tool-chip">
                                {fn}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    ))
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
