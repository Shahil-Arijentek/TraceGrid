'use client';
// Shimmer skeleton loaders matching each dashboard section's exact layout.

import React from 'react';

export function LoadingBanner() {
  return (
    <div className="loader-banner" role="status" aria-live="polite">
      <div className="loader-left">
        <span className="loader-spinner" aria-hidden="true">
          <span className="loader-spinner-ring" />
          <span className="loader-spinner-core" />
        </span>
        <div>
          <div className="loader-title">Syncing live agent telemetry…</div>
          <div className="loader-sub">Reading sessions, token usage, and orchestration graph</div>
        </div>
      </div>
      <span className="loader-pill">state.db · read-only</span>
    </div>
  );
}

export function Skeleton({
  width = '100%',
  height = '14px',
  circle = false,
  style,
}: {
  width?: string | number;
  height?: string | number;
  circle?: boolean;
  style?: React.CSSProperties;
}) {
  return (
    <span
      className={`skeleton ${circle ? 'skeleton-circle' : ''}`}
      style={{ width, height, ...style }}
      aria-hidden="true"
    />
  );
}

export function SummaryCardsSkeleton() {
  return (
    <div className="cards" data-section="overview tokens" aria-busy="true" aria-label="Loading summary metrics">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="card">
          <Skeleton width="42%" height={11} />
          <Skeleton width="58%" height={28} style={{ marginTop: 4 }} />
          <Skeleton width="100%" height={4} style={{ marginTop: 4 }} />
          <Skeleton width="76%" height={11} style={{ marginTop: 2 }} />
        </div>
      ))}
    </div>
  );
}

export function TrendChartSkeleton() {
  return (
    <div className="section-card" data-section="overview tokens" aria-busy="true" aria-label="Loading token usage trend">
      <div className="section-head">
        <div>
          <Skeleton width={150} height={16} />
          <Skeleton width={230} height={11} style={{ marginTop: 6 }} />
        </div>
        <Skeleton width={132} height={28} />
      </div>
      <div style={{ padding: '16px 0 8px' }}>
        <svg viewBox="0 0 760 220" width="100%" height="220" style={{ display: 'block', opacity: 0.55 }}>
          {[40, 95, 150, 200].map((y) => (
            <line
              key={y}
              x1={40}
              y1={y}
              x2={748}
              y2={y}
              stroke="rgba(148, 163, 184, 0.1)"
              strokeDasharray="3 3"
            />
          ))}
          <path
            d="M 40 175 C 160 155, 240 110, 360 135 C 480 160, 580 85, 748 105"
            fill="none"
            stroke="#243044"
            strokeWidth={2.5}
            strokeLinecap="round"
          />
          <path
            d="M 40 190 C 180 185, 280 150, 420 165 C 560 180, 640 130, 748 145"
            fill="none"
            stroke="#1b2434"
            strokeWidth={2}
            strokeLinecap="round"
          />
        </svg>
      </div>
      <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', marginTop: 8 }}>
        {[90, 110, 82, 104, 78].map((w, i) => (
          <Skeleton key={i} width={w} height={18} />
        ))}
      </div>
    </div>
  );
}

export function OrchestrationFlowSkeleton() {
  return (
    <div className="flow-layout" data-section="overview flow" aria-busy="true" aria-label="Loading orchestration flow">
      <div className="section-card flow-main-card">
        <div className="section-head">
          <div>
            <Skeleton width={140} height={16} />
            <Skeleton width={280} height={11} style={{ marginTop: 6 }} />
          </div>
          <Skeleton width={136} height={28} />
        </div>
        <div className="flow-canvas">
          {[0, 1].map((g) => (
            <div key={g} className="flow-group">
              <div className="flow-node is-parent">
                <Skeleton width="72%" height={14} />
                <Skeleton width="48%" height={11} />
                <Skeleton width="88%" height={11} />
                <Skeleton width="100%" height={3} />
              </div>
              <div className="flow-children">
                <div className="flow-node">
                  <Skeleton width="66%" height={14} />
                  <Skeleton width="44%" height={11} />
                  <Skeleton width="100%" height={3} />
                </div>
                {g === 1 && (
                  <div className="flow-node">
                    <Skeleton width="60%" height={14} />
                    <Skeleton width="40%" height={11} />
                    <Skeleton width="100%" height={3} />
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="fleet-side">
        <div className="section-card">
          <div className="section-head" style={{ marginBottom: 12 }}>
            <Skeleton width={100} height={16} />
            <Skeleton width={36} height={12} />
          </div>
          <div className="fleet-gauge-row">
            <Skeleton width={76} height={46} />
            <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 6 }}>
              <Skeleton width="70%" height={16} />
              <Skeleton width="85%" height={11} />
            </div>
          </div>
          <div className="fleet-health-rows" style={{ marginTop: 12 }}>
            {[0, 1, 2].map((i) => (
              <div key={i} className="fleet-metric-row">
                <Skeleton width="100%" height={10} />
                <Skeleton width="100%" height={4} />
              </div>
            ))}
          </div>
        </div>

        <div className="section-card">
          <div className="section-head" style={{ marginBottom: 12 }}>
            <Skeleton width={95} height={16} />
            <Skeleton width={110} height={11} />
          </div>
          <div className="activity-feed">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="activity-row">
                <Skeleton width={16} height={16} />
                <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <Skeleton width="82%" height={12} />
                  <Skeleton width="55%" height={10} />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export function AntigravityCardSkeleton() {
  return (
    <div className="section-card" data-section="overview tokens" aria-busy="true" aria-label="Loading Antigravity quota">
      <div className="section-head" style={{ marginBottom: 12 }}>
        <div>
          <Skeleton width={135} height={16} />
          <Skeleton width={240} height={11} style={{ marginTop: 6 }} />
        </div>
        <Skeleton width={140} height={28} />
      </div>
      <div className="agy-grid">
        {[0, 1].map((i) => (
          <div key={i} className="agy-bucket">
            <Skeleton width={96} height={96} circle />
            <div className="agy-bucket-info">
              <Skeleton width="65%" height={14} />
              <Skeleton width="80%" height={12} />
              <Skeleton width="90%" height={11} />
              <Skeleton width="55%" height={20} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function TableCardSkeleton({ titleWidth = 110, rows = 5 }: { titleWidth?: number; rows?: number }) {
  return (
    <div className="section-card" aria-busy="true">
      <div className="section-head" style={{ marginBottom: 12 }}>
        <Skeleton width={titleWidth} height={16} />
        <Skeleton width={140} height={12} />
      </div>
      <div>
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="skeleton-row">
            <Skeleton width="28%" height={13} />
            <Skeleton width="18%" height={13} />
            <Skeleton width="16%" height={13} />
            <Skeleton width="14%" height={13} />
            <Skeleton width="12%" height={13} />
          </div>
        ))}
      </div>
    </div>
  );
}
