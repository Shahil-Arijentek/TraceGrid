'use client';
// Summary KPI cards — port of dashboard.py renderSummary (1224-1332).

import React, { useMemo, useRef, useEffect } from 'react';
import { fmtTokens, fmtCost, fmtDateKey, fmtDeltaTokens, fmtDeltaCount } from '../lib/format-client';
import type { Summary, SessionRow, TrendRow } from '../lib/types';

interface SummaryCardsProps {
  summary: Summary | null;
  sessions: SessionRow[];
  trend: TrendRow[];
  calRows: TrendRow[]; // merged trend from calendar
}

export function SummaryCards({ summary, sessions, trend, calRows }: SummaryCardsProps) {
  const prevSummaryRef = useRef<Summary | null>(null);

  const stats = useMemo(() => {
    if (!summary) return null;

    const inTok = Number(summary.input_tokens) || 0;
    const outTok = Number(summary.output_tokens) || 0;
    const totalTok = Number(summary.total_tokens) || 0;
    const inPct = inTok + outTok > 0 ? (inTok / (inTok + outTok)) * 100 : 100;

    // Card 1: Tokens (all time)
    const card1 = {
      label: 'Tokens · all time',
      value: fmtTokens(totalTok),
      splitBar: {
        inWidth: inPct.toFixed(1) + '%',
        outWidth: (100 - inPct).toFixed(1) + '%',
        inLabel: fmtTokens(inTok) + ' input',
        outLabel: fmtTokens(outTok) + ' output',
      },
    };

    // Card 2: Cache reads
    const cacheRead = Number(summary.cache_read_tokens) || 0;
    const cacheWrite = Number(summary.cache_write_tokens) || 0;
    const ratio = inTok > 0 ? (cacheRead / inTok).toFixed(1) + '× the uncached prompt volume' : 'cache hit volume';
    const card2 = {
      label: 'Cache reads',
      value: fmtTokens(cacheRead),
      subStrong: ratio,
      sub: fmtTokens(cacheWrite) + ' cache writes recorded',
    };

    // Card 3: Sessions
    const todayStr = fmtDateKey(new Date());
    const startedToday = (sessions || []).filter((s) => s && s.started_at_iso && String(s.started_at_iso).slice(0, 10) === todayStr).length;
    const card3 = {
      label: 'Sessions',
      value: String(summary.sessions || 0),
      runLine: String(summary.active_sessions || 0) + ' running now',
      sub: startedToday + ' started today',
    };

    // Card 4: Today so far
    const fullByDateModel = calRows.length ? mergedTrendByDateModel(trend || []) : buildByDateModel(trend || []);
    const yestD = new Date();
    yestD.setDate(yestD.getDate() - 1);
    const yestStr = fmtDateKey(yestD);
    const sumMap = (m: Map<string, number> | undefined) => {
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
    const card4 = {
      label: 'Today so far',
      value: fmtTokens(todayTot),
      subStrong: vsYest,
      sub: 'Est. cost ' + fmtCost(costVal) + (costVal === 0 ? ' · all models free' : ''),
    };

    // Delta vs previous payload
    const prev = prevSummaryRef.current;
    let deltaHtml: string | null = null;
    if (prev) {
      const dTokens = totalTok - (Number(prev.total_tokens) || 0);
      const dSessions = (Number(summary.sessions) || 0) - (Number(prev.sessions) || 0);
      const parts: [string, string][] = [];
      if (dTokens !== 0) parts.push([fmtDeltaTokens(dTokens), 'tokens']);
      if (dSessions !== 0) parts.push([fmtDeltaCount(dSessions), Math.abs(dSessions) === 1 ? 'session' : 'sessions']);
      if (parts.length) {
        deltaHtml = parts.map(([val, unit]) => val + ' ' + unit).join(' · ');
      }
    }
    prevSummaryRef.current = summary;

    return { card1, card2, card3, card4, deltaHtml };
  }, [summary, sessions, trend, calRows]);

  if (!stats) return <div className="cards" data-section="overview tokens"></div>;

  return (
    <>
      <div className="cards" data-section="overview tokens">
        {/* Card 1: Tokens */}
        <div className="card">
          <div className="label">{stats.card1.label}</div>
          <div className="value">{stats.card1.value}</div>
          <div className="kpi-split-bar">
            <div className="kpi-split-in" style={{ width: stats.card1.splitBar.inWidth }}></div>
            <div className="kpi-split-out" style={{ width: stats.card1.splitBar.outWidth }}></div>
          </div>
          <div className="kpi-split-legend">
            <span>
              <span className="kpi-dot" style={{ backgroundColor: '#5b9bf5' }}></span>
              {stats.card1.splitBar.inLabel}
            </span>
            <span>
              <span className="kpi-dot" style={{ backgroundColor: '#f59e0b' }}></span>
              {stats.card1.splitBar.outLabel}
            </span>
          </div>
        </div>

        {/* Card 2: Cache reads */}
        <div className="card">
          <div className="label">{stats.card2.label}</div>
          <div className="value">{stats.card2.value}</div>
          <div className="sub-strong">{stats.card2.subStrong}</div>
          <div className="sub">{stats.card2.sub}</div>
        </div>

        {/* Card 3: Sessions */}
        <div className="card">
          <div className="label">{stats.card3.label}</div>
          <div className="value">{stats.card3.value}</div>
          <div className="sub-strong">
            <span className="kpi-live-dot"></span>
            {stats.card3.runLine}
          </div>
          <div className="sub">{stats.card3.sub}</div>
        </div>

        {/* Card 4: Today so far */}
        <div className="card">
          <div className="label">{stats.card4.label}</div>
          <div className="value">{stats.card4.value}</div>
          <div className="sub-strong">{stats.card4.subStrong}</div>
          <div className="sub">{stats.card4.sub}</div>
        </div>
      </div>

      {/* Live delta line */}
      {stats.deltaHtml && (
        <div className="live-delta" aria-live="polite">
          {stats.deltaHtml}
        </div>
      )}
    </>
  );
}

// Port buildByDateModel (1120-1139) — group trend rows by date, then by model
function buildByDateModel(trend: TrendRow[]): Map<string, Map<string, number>> {
  const map = new Map<string, Map<string, number>>();
  for (const row of trend) {
    if (!map.has(row.date)) map.set(row.date, new Map());
    const m = map.get(row.date)!;
    const modelKey = String(row.model || '');
    m.set(modelKey, (m.get(modelKey) || 0) + (Number(row.total_tokens) || 0));
  }
  return map;
}

// Port mergedTrendByDateModel — merge calendar rows into trend for full history
function mergedTrendByDateModel(trend: TrendRow[]): Map<string, Map<string, number>> {
  // Placeholder: for now just use buildByDateModel
  return buildByDateModel(trend);
}
