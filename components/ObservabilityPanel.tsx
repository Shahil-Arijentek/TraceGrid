'use client';
// Observability panel — port of renderObservability (3110-3177) + loadObservability (3179-3184).

import { usePoll } from '../lib/hooks';
import { fmtTokens } from '../lib/format-client';
import { TableCardSkeleton } from './Skeletons';
import type { ObservabilityPayload } from '../lib/types';

interface ObservabilityPanelProps {
  onInspect: (id: string) => void;
}

export function ObservabilityPanel({ onInspect }: ObservabilityPanelProps) {
  const obsPoll = usePoll<ObservabilityPayload>('/api/observability', 15000);
  const data = obsPoll.data;

  if (!data && !obsPoll.error) {
    return <TableCardSkeleton titleWidth={165} rows={4} />;
  }

  const tools = data?.top_tools || [];
  const alerts = data?.alerts || [];
  const files = data?.hotspot_files || [];
  const maxTool = Math.max(1, ...tools.map((t) => t.calls || 0));
  const maxFile = Math.max(1, ...files.map((f) => f.touches || 0));

  return (
    <div className="section-card" data-section="overview observability">
      <div className="section-head">
        <h2 className="section-title">Tool & file observability</h2>
        <span className="section-sub">14-day window</span>
      </div>

      {data && (
        <div className="obs-cache-label">
          14d cache hit: {data.cache_hit_pct || 0}% · reasoning: {fmtTokens(data.reasoning_tokens || 0)}
        </div>
      )}

      <div className="obs-grid">
        <div>
          <div className="detail-section-title">Top tools</div>
          {tools.length === 0 ? (
            <div className="muted">No tool calls recorded in last 14 days</div>
          ) : (
            tools.slice(0, 8).map((t, i) => (
              <div key={i} className="obs-bar-row">
                <span className="obs-bar-name">{t.tool}</span>
                <div className="obs-bar-track">
                  <div className="obs-bar-fill" style={{ width: ((t.calls / maxTool) * 100).toFixed(1) + '%' }}></div>
                </div>
                <span className="obs-bar-val">{t.calls}</span>
              </div>
            ))
          )}
        </div>

        <div>
          <div className="detail-section-title">Alerts & hotspots</div>
          {alerts.slice(0, 3).map((a, i) => (
            <div key={`alert-${i}`} className="running-item sess-row-click" onClick={() => onInspect(a.id)}>
              <div className="running-left">
                <span className={`health-pill is-${a.health}`}>
                  {a.health === 'ok' ? '● ok' : a.health === 'retry' ? '↻ retry' : a.health === 'loop' ? '⚠ loop' : '⚡ heavy'}
                </span>
                <div style={{ minWidth: 0 }}>
                  <div className="running-id">
                    {a.id} · {a.model || ''}
                  </div>
                  <div className="running-meta">
                    {a.api_call_count || 0} calls · {a.tool_call_count || 0} tools · {fmtTokens(a.total_tokens)}
                  </div>
                </div>
              </div>
              <span className="muted">Inspect →</span>
            </div>
          ))}

          {files.length === 0 && alerts.length === 0 ? (
            <div className="muted">No file hotspots or health alerts recorded</div>
          ) : (
            files.slice(0, 6).map((f, i) => {
              const shortPath = f.path.split('/').slice(-2).join('/');
              return (
                <div key={`file-${i}`} className="obs-bar-row">
                  <span className="obs-bar-name" title={f.path}>
                    {shortPath}
                  </span>
                  <div className="obs-bar-track">
                    <div
                      className="obs-bar-fill"
                      style={{
                        width: ((f.touches / maxFile) * 100).toFixed(1) + '%',
                        background: 'linear-gradient(90deg, #34d399, #38bdf8)',
                      }}
                    ></div>
                  </div>
                  <span className="obs-bar-val">{f.touches}×</span>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
