'use client';
// Orchestration flow DAG + Fleet health gauge + Live activity feed.
// Port of dashboard.py orchestrationSection + renderOrchestrationFlow / drawFlowEdges / renderFleetHealth / renderLiveActivity.

import { useState, useMemo, useRef, useEffect, useCallback } from 'react';
import { fmtTokens, relTime, colorFor, modelIndexMap } from '../lib/format-client';
import { tierForModel } from './ModelsTable';
import type { ModelRow, SessionRow } from '../lib/types';
import { usePoll } from '../lib/hooks';
import { sessionLabel } from '../lib/session-label';
import type { OrchestrationPayload } from './orchestration-types';

interface OrchestrationFlowProps {
  sessions: SessionRow[];
  models: ModelRow[];
  onInspect: (id: string) => void;
}

interface FlowEdge {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  active: boolean;
  color: string;
}

interface PendingConn {
  parentId: string;
  childId: string;
  active: boolean;
  color: string;
}

function fmtDuration(sec: number | null | undefined): string {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m < 60) return `${m}m ${rem}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

export function OrchestrationFlow({ sessions, models, onInspect }: OrchestrationFlowProps) {
  const [flowWindowMins, setFlowWindowMins] = useState(0);
  const [focus, setFocus] = useState<'live' | 'all'>('live');
  const [edges, setEdges] = useState<FlowEdge[]>([]);
  const [svgSize, setSvgSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });

  const canvasRef = useRef<HTMLDivElement>(null);
  const nodeRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  const indexMap = useMemo(() => modelIndexMap(models), [models]);

  const { groups, maxTok, connections } = useMemo(() => {
    const nowSec = Date.now() / 1000;
    const cutoffSec = flowWindowMins > 0 ? nowSec - flowWindowMins * 60 : 0;
    const windowed = (sessions || []).filter(
      (s) => !cutoffSec || s.active || (s.started_at_ts || 0) >= cutoffSec
    );

    if (!windowed.length) {
      return { groups: [], maxTok: 1, connections: [] as PendingConn[] };
    }

    const byId = new Map(windowed.map((s) => [s.id, s]));
    const childrenOf = new Map<string, SessionRow[]>();
    const roots: SessionRow[] = [];

    for (const s of windowed) {
      if (s.parent_session_id && byId.has(s.parent_session_id)) {
        const arr = childrenOf.get(s.parent_session_id) || [];
        arr.push(s);
        childrenOf.set(s.parent_session_id, arr);
      } else {
        roots.push(s);
      }
    }

    roots.sort((a, b) => {
      const ca = (childrenOf.get(a.id) || []).length > 0 ? 1 : 0;
      const cb = (childrenOf.get(b.id) || []).length > 0 ? 1 : 0;
      if (ca !== cb) return cb - ca;
      return (b.started_at_ts || 0) - (a.started_at_ts || 0);
    });

    const hasDelegated = roots.some((r) => (childrenOf.get(r.id) || []).length > 0);
    const maxTok = Math.max(1, ...windowed.map((s) => Number(s.total_tokens) || 0));
    const groups: Array<{ root: SessionRow; kids: SessionRow[] }> = [];
    const connections: PendingConn[] = [];

    for (const root of roots.slice(0, 8)) {
      const kids = childrenOf.get(root.id) || [];
      if (kids.length === 0 && hasDelegated && connections.length >= 6) {
        continue;
      }
      groups.push({ root, kids });
      for (const k of kids) {
        const isActive = !!(root.active || k.active);
        connections.push({
          parentId: root.id,
          childId: k.id,
          active: isActive,
          color: isActive ? '#38bdf8' : colorFor(k.model || root.model, indexMap),
        });
      }
    }

    return { groups, maxTok, connections };
  }, [sessions, flowWindowMins]);

  // Live-first orchestration data (always polled; only consumed in Live mode).
  const orchPoll = usePoll<OrchestrationPayload>('/api/orchestration', 4000);

  // Effective groups/connections: Live mode renders the live root + children;
  // falls back to historical groups when there is no live root yet.
  const { effectiveGroups, effectiveConnections, liveDispatches } = useMemo(() => {
    if (focus === 'live' && orchPoll.data && orchPoll.data.root) {
      const root = orchPoll.data.root;
      const children = orchPoll.data.children || [];
      const conns: PendingConn[] = children.map((child) => {
        const isActive = !!(root.active || child.active);
        return {
          parentId: root.id,
          childId: child.id,
          active: isActive,
          color: isActive ? '#38bdf8' : colorFor(child.model || root.model, indexMap),
        };
      });
      return {
        effectiveGroups: [{ root, kids: children }],
        effectiveConnections: conns,
        liveDispatches: orchPoll.data.dispatches || [],
      };
    }
    return {
      effectiveGroups: groups,
      effectiveConnections: connections,
      liveDispatches: focus === 'live' ? orchPoll.data?.dispatches || [] : [],
    };
  }, [focus, orchPoll.data, groups, connections, indexMap]);

  const liveOrch = focus === 'live' ? orchPoll.data : null;
  const liveRoot = liveOrch?.root || null;
  const liveKids = liveOrch?.children || [];
  const rootLabel = liveRoot ? sessionLabel(liveRoot, 48) : '—';
  const showEmptyLive =
    focus === 'live' && !liveRoot && effectiveGroups.length === 0;

  // Task dispatch strip helpers (Live mode only).
  const dispatchAgentCount = useMemo(() => {
    const ids = new Set<string>();
    for (const d of liveDispatches) {
      if (d.child_session_id) ids.add(d.child_session_id);
    }
    return ids.size;
  }, [liveDispatches]);

  const dispatchDotClass = (state: string): string => {
    const s = state.toLowerCase();
    if (s === 'running') return 'is-running';
    if (s === 'completed' || s === 'delivered' || s === 'done') return 'is-done';
    if (s === 'failed' || s === 'error') return 'is-failed';
    return 'is-pending';
  };

  const renderDispatchChips = () => {
    if (liveDispatches.length === 0) return null;
    return (
      <div className="dispatch-strip">
        <div className="dispatch-strip-head">
          <span className="dispatch-strip-title">Task dispatches</span>
          <span className="dispatch-count">
            {liveDispatches.length} tasks · {dispatchAgentCount} agents
          </span>
        </div>
        <div className="dispatch-chips">
          {liveDispatches.map((d) => {
            const clickable = !!d.child_session_id;
            const route = d.task_route;
            const routeCls =
              route && ['fast', 'standard', 'deep', 'tiny'].includes(route)
                ? `tier-${route}`
                : 'tier-standard';
            return (
              <div
                key={d.delegation_id}
                className={`dispatch-chip ${dispatchDotClass(d.state)}`}
                data-clickable={clickable ? 'true' : undefined}
                title={d.task_label || d.delegation_id.slice(0, 12)}
                onClick={clickable ? () => onInspect(d.child_session_id as string) : undefined}
              >
                <span className="chip-dot" />
                <span className="chip-label">{d.task_label || d.delegation_id.slice(0, 12)}</span>
                {route && <span className={`chip-route ${routeCls}`}>{route}</span>}
                <span className="chip-time">{relTime(d.dispatched_at_iso)}</span>
              </div>
            );
          })}
        </div>
      </div>
    );
  };

  const computeEdges = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      setEdges([]);
      return;
    }
    const cRect = canvas.getBoundingClientRect();
    const scrollTop = canvas.scrollTop || 0;
    setSvgSize({ w: canvas.clientWidth, h: canvas.scrollHeight });

    const nextEdges: FlowEdge[] = [];
    for (const conn of effectiveConnections) {
      const pEl = nodeRefs.current.get(conn.parentId);
      const cEl = nodeRefs.current.get(conn.childId);
      if (!pEl || !cEl) continue;
      const pR = pEl.getBoundingClientRect();
      const cR = cEl.getBoundingClientRect();
      const x1 = pR.right - cRect.left;
      const y1 = pR.top - cRect.top + scrollTop + Math.min(28, pR.height / 2);
      const x2 = cR.left - cRect.left;
      const y2 = cR.top - cRect.top + scrollTop + Math.min(28, cR.height / 2);
      if (x2 <= x1 + 4) continue;
      nextEdges.push({ x1, y1, x2, y2, active: conn.active, color: conn.color });
    }
    setEdges(nextEdges);
  }, [effectiveConnections]);

  useEffect(() => {
    const id = requestAnimationFrame(computeEdges);
    const ro = typeof ResizeObserver !== 'undefined' && canvasRef.current
      ? new ResizeObserver(() => computeEdges())
      : null;
    if (ro && canvasRef.current) ro.observe(canvasRef.current);
    window.addEventListener('resize', computeEdges);
    return () => {
      cancelAnimationFrame(id);
      ro?.disconnect();
      window.removeEventListener('resize', computeEdges);
    };
  }, [computeEdges]);

  const setNodeRef = (id: string) => (el: HTMLDivElement | null) => {
    if (el) nodeRefs.current.set(id, el);
    else nodeRefs.current.delete(id);
  };

  // Fleet health metrics
  const list = sessions || [];
  const total = list.length;
  const healthyCount = list.filter((s) => (s.health || 'ok') === 'ok').length;
  const pct = total > 0 ? Math.round((healthyCount / total) * 100) : 100;
  const activeCount = list.filter((s) => s.active).length;
  const healthColor = pct >= 90 ? '#34d399' : pct >= 70 ? '#fbbf24' : '#f87171';
  const healthStatus = pct >= 90 ? 'HEALTHY' : pct >= 70 ? 'DEGRADED' : 'NEEDS ATTENTION';

  const totIn = list.reduce((s, r) => s + (r.input_tokens || 0), 0);
  const totCr = list.reduce((s, r) => s + (r.cache_read_tokens || 0), 0);
  const totOut = list.reduce((s, r) => s + (r.output_tokens || 0), 0);
  const cacheRatio = totIn + totCr > 0 ? Math.round((totCr / (totIn + totCr)) * 100) : 0;
  const outRatio = totIn + totOut > 0 ? Math.min(100, Math.round((totOut / (totIn + totOut)) * 100)) : 0;
  const arcLen = Math.PI * 30;
  const arcDash = (pct / 100) * arcLen;

  const renderNodeCard = (s: SessionRow, isParent: boolean) => {
    const titleTxt = sessionLabel(s);
    const statusCls = s.active
      ? 'flow-status-running'
      : s.health && s.health !== 'ok'
        ? 'flow-status-warn'
        : 'flow-status-done';
    const statusTxt = s.active
      ? '● RUNNING'
      : s.health && s.health !== 'ok'
        ? `⚠ ${s.health.toUpperCase()}`
        : '● DONE';
    const tier = tierForModel(s.model);
    const barPct = Math.max(3, ((Number(s.total_tokens) || 0) / Math.max(1, maxTok)) * 100).toFixed(1);

    return (
      <div
        key={s.id}
        ref={setNodeRef(s.id)}
        className={`flow-node ${isParent ? 'is-parent' : ''} ${s.active ? 'is-running' : ''}`}
        onClick={() => onInspect(s.id)}
      >
        <div className="flow-node-top">
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', minWidth: 0 }}>
            <span className="flow-node-title">{titleTxt}</span>
            <span className={`flow-status ${statusCls}`}>{statusTxt}</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', flex: '0 0 auto' }}>
            <span className="flow-node-model">{s.model || ''}</span>
            <span className={`tier-chip tier-${tier}`}>{tier}</span>
          </div>
        </div>

        <div className="flow-metrics">
          <span>↓ {fmtTokens(s.input_tokens)}</span>
          <span>↑ {fmtTokens(s.output_tokens)}</span>
          <span>⚙ {s.tool_call_count || 0}</span>
          <span className="muted">{fmtDuration(s.duration_sec)}</span>
        </div>

        <div className="flow-bar">
          <div
            className="flow-bar-fill"
            style={{ width: `${barPct}%`, backgroundColor: colorFor(s.model, indexMap) }}
          />
        </div>

        <div className="flow-id">
          {s.id} · {relTime(s.started_at_iso)}
        </div>
      </div>
    );
  };

  return (
    <div className="flow-layout" data-section="overview flow">
      <div className="section-card flow-main-card">
        <div className="section-head">
          <div>
            <h2 className="section-title">Orchestration flow</h2>
            <span className="section-sub">
              Parent conductors → delegated subagents · click any node to inspect
            </span>
          </div>
          <div className="range-pills" role="group" aria-label="Orchestration focus">
            {[
              { key: 'live' as const, label: 'Live' },
              { key: 'all' as const, label: 'All' },
            ].map(({ key, label }) => (
              <button
                key={key}
                type="button"
                className={`range-pill ${focus === key ? 'is-active' : ''}`}
                onClick={() => setFocus(key)}
              >
                {label}
              </button>
            ))}
          </div>
          {focus === 'all' && (
            <div className="range-pills" role="group" aria-label="Orchestration window">
              {[
                { mins: 15, label: '15m' },
                { mins: 60, label: '1h' },
                { mins: 1440, label: '24h' },
                { mins: 0, label: 'All' },
              ].map(({ mins, label }) => (
                <button
                  key={mins}
                  type="button"
                  className={`range-pill ${flowWindowMins === mins ? 'is-active' : ''}`}
                  onClick={() => setFlowWindowMins(mins)}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
        </div>

        {focus === 'live' && (() => {
          const isLive = !!liveRoot;
          const bannerCls = [
            'flow-focus-banner',
            isLive ? 'is-live' : 'is-idle',
            orchPoll.data?.degraded ? 'is-degraded' : '',
          ].filter(Boolean).join(' ');
          if (orchPoll.error && !orchPoll.data) {
            return (
              <div className={bannerCls}>
                <span className="banner-dot" />
                <span>Live feed unavailable</span>
              </div>
            );
          }
          if (isLive) {
            return (
              <div className={bannerCls}>
                <span className="banner-dot" />
                <span>
                  LIVE · watching {rootLabel} ·{' '}
                  {liveKids.length === 0 ? 'direct run' : `${liveKids.length} agents`}
                </span>
              </div>
            );
          }
          const lastCompleted = (orchPoll.data?.dispatches || []).find(
            (d) => d.completed_at_ts !== null
          );
          const lastLabel =
            (lastCompleted?.task_label || 'run') +
            (lastCompleted ? ` · ${relTime(lastCompleted.dispatched_at_iso)}` : '');
          return (
            <div className={bannerCls}>
              <span className="banner-dot" />
              <span>
                Idle · no live run · showing last completed {lastLabel}
              </span>
            </div>
          );
        })()}

        <div ref={canvasRef} className="flow-canvas">
          <svg
            className="flow-svg"
            width={svgSize.w}
            height={svgSize.h}
          >
            {edges.map((e, i) => {
              const dx = Math.max(24, (e.x2 - e.x1) * 0.5);
              const d = `M${e.x1.toFixed(1)},${e.y1.toFixed(1)} C${(e.x1 + dx).toFixed(1)},${e.y1.toFixed(1)} ${(e.x2 - dx).toFixed(1)},${e.y2.toFixed(1)} ${e.x2.toFixed(1)},${e.y2.toFixed(1)}`;
              return (
                <g key={i}>
                  <path
                    d={d}
                    fill="none"
                    stroke={e.color}
                    strokeOpacity={e.active ? 0.25 : 0.2}
                    strokeWidth={e.active ? 2 : 1.4}
                  />
                  <path
                    d={d}
                    fill="none"
                    className={e.active ? 'flow-edge-active' : 'flow-edge-idle'}
                    stroke={e.color}
                    strokeOpacity={e.active ? 1 : 0.8}
                    strokeWidth={e.active ? 1.8 : 1.4}
                    strokeLinecap="round"
                  />
                  <circle r={e.active ? 3 : 2.2} fill={e.color}>
                    <animateMotion dur={e.active ? '1.5s' : '2.6s'} repeatCount="indefinite" path={d} />
                  </circle>
                  <circle
                    cx={e.x2.toFixed(1)}
                    cy={e.y2.toFixed(1)}
                    r={2.5}
                    fill={e.color}
                  />
                </g>
              );
            })}
          </svg>

          {showEmptyLive ? (
            <div className="muted">No agent runs yet</div>
          ) : (
            effectiveGroups.map(({ root, kids }) => (
              <div key={root.id} className="flow-group">
                {renderNodeCard(root, true)}
                <div className="flow-children">
                  {kids.length === 0 ? (
                    <div className="muted">Direct run (no subagents spawned)</div>
                  ) : (
                    kids.map((k) => renderNodeCard(k, false))
                  )}
                </div>
              </div>
            ))
          )}
          {renderDispatchChips()}
        </div>
      </div>

      <div className="fleet-side">
        <div className="section-card">
          <div className="section-head" style={{ marginBottom: '10px' }}>
            <h2 className="section-title">Fleet health</h2>
            <span className="section-sub" style={{ margin: 0 }}>Live</span>
          </div>
          <div className="fleet-gauge-row">
            <svg width="76" height="46" viewBox="0 0 76 46">
              <path
                d="M 8 40 A 30 30 0 0 1 68 40"
                fill="none"
                stroke="#172033"
                strokeWidth={6}
                strokeLinecap="round"
              />
              <path
                d="M 8 40 A 30 30 0 0 1 68 40"
                fill="none"
                stroke={healthColor}
                strokeWidth={6}
                strokeLinecap="round"
                strokeDasharray={`${arcDash.toFixed(1)} ${arcLen.toFixed(1)}`}
              />
              <text
                x={38}
                y={38}
                textAnchor="middle"
                fill="#f1f5f9"
                fontSize={12}
                fontWeight="700"
              >
                {pct}%
              </text>
            </svg>
            <div>
              <div className="fleet-status-big" style={{ color: healthColor }}>
                {healthStatus}
              </div>
              <div className="section-sub" style={{ margin: '2px 0 0' }}>
                {pct}% clean · {activeCount} running · {total} total
              </div>
            </div>
          </div>
          <div className="fleet-health-rows" style={{ marginTop: '10px' }}>
            {[
              { lbl: 'Clean run rate', valPct: pct, col: healthColor },
              { lbl: 'Cache-read ratio', valPct: cacheRatio, col: '#38bdf8' },
              { lbl: 'Output / total ratio', valPct: outRatio, col: '#a78bfa' },
            ].map(({ lbl, valPct, col }) => (
              <div key={lbl} className="fleet-metric-row">
                <div className="fleet-metric-top">
                  <span className="muted">{lbl}</span>
                  <span>{valPct}%</span>
                </div>
                <div className="flow-bar">
                  <div
                    className="flow-bar-fill"
                    style={{ width: `${valPct}%`, backgroundColor: col }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="section-card">
          <div className="section-head" style={{ marginBottom: '10px' }}>
            <h2 className="section-title">Live activity</h2>
            <span className="section-sub" style={{ margin: 0 }}>
              Recent completions &amp; dispatches
            </span>
          </div>
          <div className="activity-feed">
            {list.length === 0 ? (
              <div className="muted">No recent agent activity</div>
            ) : (
              list.slice(0, 10).map((s) => {
                const title = sessionLabel(s);
                const action = s.active ? 'running' : `finished · ${fmtTokens(s.output_tokens)} out`;
                return (
                  <div
                    key={s.id}
                    className="activity-row"
                    onClick={() => onInspect(s.id)}
                  >
                    <span className="activity-icon">{s.active ? '●' : '✓'}</span>
                    <div style={{ minWidth: 0 }}>
                      <div className="running-id">
                        {title} {action}
                      </div>
                      <div className="running-meta">
                        {s.model || ''} · {relTime(s.started_at_iso)}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
