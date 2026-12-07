'use client';
// Antigravity quota panel — port of renderAntigravity (3032-3094) + loadAntigravity (3096-3107).

import React, { useState, useEffect } from 'react';
import type { AntigravityPayload } from '../lib/types';
import { usePoll } from '../lib/hooks';

interface AntigravityCardProps {
  agyPoll: ReturnType<typeof usePoll<AntigravityPayload>>;
}

export function AntigravityCard({ agyPoll }: AntigravityCardProps) {
  const { data, error, reload } = agyPoll;
  const [refreshing, setRefreshing] = useState(false);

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

  return (
    <div className="section-card" data-section="overview tokens">
      <div className="section-head" style={{ marginBottom: '10px' }}>
        <div>
          <h2 className="section-title">Antigravity quota</h2>
          <span className="section-sub">
            {data && data.available ? sub : error ? error : 'Loading account quota…'}
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span className="section-sub" style={{ margin: 0 }}>
            {upd}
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
              const remFrac = Math.max(0, Math.min(1, Number(b.remaining_fraction) || 0));
              const remPct = Math.round(remFrac * 100);
              const usedPct = 100 - remPct;
              const barColor = remPct >= 50 ? '#34d399' : remPct >= 20 ? '#f59e0b' : '#f87171';

              let resetStr = '';
              if (b.reset_time) {
                const rd = new Date(b.reset_time);
                if (!isNaN(rd.getTime())) {
                  resetStr = 'Resets ' + rd.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
                }
              }

              return (
                <div key={`${gi}-${bi}`} className="agy-bucket">
                  <div className="agy-bucket-top">
                    <span className="agy-bucket-name">{b.name || b.window || 'Quota'}</span>
                    <span>
                      <span className="agy-bucket-pct" style={{ color: barColor }}>
                        {remPct}%
                      </span>
                      <span className="agy-bucket-used">remaining · {usedPct}% used</span>
                    </span>
                  </div>
                  <div className="agy-bar">
                    <div
                      className="agy-fill"
                      style={{
                        width: (remFrac * 100).toFixed(1) + '%',
                        backgroundColor: barColor,
                      }}
                    ></div>
                  </div>
                  <div className="agy-bucket-meta">
                    <span>{b.description || ''}</span>
                    {resetStr && <span>{resetStr}</span>}
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
