'use client';
// Antigravity quota panel — live quota tracking with shadcn-style radial charts.

import React, { useState, useEffect } from 'react';
import type { AntigravityPayload } from '../lib/types';
import { usePoll } from '../lib/hooks';

interface AntigravityCardProps {
  agyPoll: ReturnType<typeof usePoll<AntigravityPayload>>;
}

function fmtCountdown(ms: number): string {
  if (ms <= 0) return 'Resetting soon';
  const totalSec = Math.floor(ms / 1000);
  const d = Math.floor(totalSec / 86400);
  const h = Math.floor((totalSec % 86400) / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  if (d > 0) return `${d}d ${h}h ${m}m`;
  if (h > 0) return `${h}h ${m}m ${String(s).padStart(2, '0')}s`;
  return `${m}m ${String(s).padStart(2, '0')}s`;
}

export function AntigravityCard({ agyPoll }: AntigravityCardProps) {
  const { data, error, reload } = agyPoll;
  const [refreshing, setRefreshing] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [hoveredKey, setHoveredKey] = useState<string | null>(null);

  useEffect(() => {
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  const handleRefresh = () => {
    setRefreshing(true);
    fetch('/api/antigravity?refresh=1')
      .then((res) => res.json())
      .then(() => reload())
      .catch(() => {})
      .finally(() => setRefreshing(false));
  };

  const groups = data?.groups || [];
  const sub = groups.length
    ? groups.map((g) => g.name + (g.description ? ' · ' + g.description : '')).join(' | ')
    : 'Account quota';
  const upd = data?.fetched_at ? 'updated ' + String(data.fetched_at).slice(11, 19) : '';

  const radius = 38;
  const circumference = 2 * Math.PI * radius;

  return (
    <div className="section-card" data-section="overview tokens">
      <div className="section-head" style={{ marginBottom: '12px' }}>
        <div>
          <h2 className="section-title">Antigravity quota</h2>
          <span className="section-sub">
            {data && data.available ? sub : error ? error : 'Loading account quota…'}
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <span className={`live-badge ${data?.available ? 'fresh' : 'stale'}`}>
            {data?.available ? '● LIVE' : '● OFFLINE'}
          </span>
          <span className="section-sub" style={{ margin: 0 }}>
            {upd ? `${upd} · 30s` : ''}
          </span>
          <button type="button" className="scn-reset-btn" onClick={handleRefresh} disabled={refreshing}>
            {refreshing ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
      </div>

      {!data || !data.available ? (
        <div className="muted">
          {error || (data && data.error) ? data?.error || error : 'Could not fetch Antigravity quota'}
        </div>
      ) : groups.length === 0 ? (
        <div className="muted">No quota groups reported</div>
      ) : (
        <div className="agy-grid">
          {groups.map((g, gi) =>
            (g.buckets || []).map((b, bi) => {
              const key = `${gi}-${bi}`;
              const remFrac = Math.max(0, Math.min(1, Number(b.remaining_fraction) || 0));
              const remPct = Math.round(remFrac * 100);
              const usedPct = 100 - remPct;
              const barColor = remPct >= 50 ? '#34d399' : remPct >= 20 ? '#f59e0b' : '#f87171';
              const dashOffset = circumference * (1 - remFrac);

              let resetStr = '';
              let countdownStr = '';
              if (b.reset_time) {
                const rd = new Date(b.reset_time);
                if (!isNaN(rd.getTime())) {
                  resetStr = rd.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
                  countdownStr = fmtCountdown(rd.getTime() - nowMs);
                }
              }

              return (
                <div
                  key={key}
                  className="agy-bucket"
                  onMouseEnter={() => setHoveredKey(key)}
                  onMouseLeave={() => setHoveredKey(null)}
                >
                  <div className="agy-radial-wrap">
                    <svg className="agy-radial-svg" viewBox="0 0 96 96" aria-label={`${b.name || 'Quota'} ${remPct}% remaining`}>
                      <circle
                        cx={48}
                        cy={48}
                        r={radius}
                        fill="none"
                        stroke="#151c2c"
                        strokeWidth={8}
                      />
                      <circle
                        cx={48}
                        cy={48}
                        r={radius}
                        fill="none"
                        stroke={barColor}
                        strokeWidth={8}
                        strokeLinecap="round"
                        strokeDasharray={circumference}
                        strokeDashoffset={dashOffset}
                        className="agy-radial-arc"
                        style={{ filter: `drop-shadow(0 0 6px ${barColor}55)` }}
                      />
                    </svg>
                    <div className="agy-radial-center">
                      <span className="agy-radial-pct" style={{ color: barColor }}>
                        {remPct}%
                      </span>
                      <span className="agy-radial-sub">left</span>
                    </div>
                  </div>

                  <div className="agy-bucket-info">
                    <div className="agy-bucket-name">{b.name || b.window || 'Quota'}</div>
                    <div className="agy-bucket-pills">
                      <span className="agy-bucket-pill">
                        <span className="agy-bucket-dot" style={{ backgroundColor: barColor }}></span>
                        <span>{remPct}% remaining</span>
                      </span>
                      <span className="agy-bucket-pill" style={{ color: 'var(--text-muted)' }}>
                        <span className="agy-bucket-dot" style={{ backgroundColor: '#334155' }}></span>
                        <span>{usedPct}% used</span>
                      </span>
                    </div>
                    {b.description && <div className="agy-bucket-desc">{b.description}</div>}
                    {countdownStr && (
                      <div className="agy-bucket-reset">
                        <span>⏱ {countdownStr}</span>
                        <span style={{ color: 'var(--text-muted)' }}>· {resetStr}</span>
                      </div>
                    )}
                  </div>

                  {hoveredKey === key && (
                    <div
                      className="chart-tooltip"
                      style={{ top: '-10px', right: '12px', transform: 'translateY(-100%)' }}
                    >
                      <div className="chart-tooltip-time">
                        <span>{b.name || b.window || 'Quota'}</span>
                        <span style={{ color: barColor }}>{remPct}% left</span>
                      </div>
                      <div className="chart-tooltip-row">
                        <span className="chart-tooltip-name">
                          <span className="chart-tooltip-swatch" style={{ backgroundColor: barColor }}></span>
                          <span>Remaining</span>
                        </span>
                        <span className="chart-tooltip-val">{remPct}%</span>
                      </div>
                      <div className="chart-tooltip-row">
                        <span className="chart-tooltip-name">
                          <span className="chart-tooltip-swatch" style={{ backgroundColor: '#334155' }}></span>
                          <span>Used</span>
                        </span>
                        <span className="chart-tooltip-val">{usedPct}%</span>
                      </div>
                      {resetStr && (
                        <div className="chart-tooltip-row">
                          <span className="chart-tooltip-name">Resets</span>
                          <span className="chart-tooltip-val">{resetStr}</span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
