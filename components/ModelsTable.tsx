'use client';
// Models table with tier strip — port of renderModels (1334-1387) + renderTierStrip (1165-1195).

import React from 'react';
import { fmtTokens, relTime, colorFor, modelIndexMap, fmtDateKey } from '../lib/format-client';
import type { ModelRow, TrendRow } from '../lib/types';

interface ModelsTableProps {
  models: ModelRow[];
  trend: TrendRow[];
}

export function ModelsTable({ models, trend }: ModelsTableProps) {
  const indexMap = modelIndexMap(models);
  const dates = last14Days();
  const byDateModel = buildByDateModel(trend);
  const totalAll = models.reduce((sum, m) => sum + (Number(m.total_tokens) || 0), 0);

  return (
    <div className="section-card" data-section="overview models">
      <div className="section-head">
        <h2 className="section-title">Models</h2>
        <span className="section-sub" style={{ margin: 0 }}>
          All-time totals, sorted by share
        </span>
      </div>

      {/* Tier strip */}
      <div className="tier-strip">
        <TierStrip models={models} totalAll={totalAll} />
      </div>

      {/* Models table */}
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Model</th>
              <th>Share of tokens</th>
              <th className="num">Total</th>
              <th className="num">Input</th>
              <th className="num">Output</th>
              <th className="num">Sessions</th>
              <th className="num">Calls</th>
              <th className="num">14-day trend</th>
              <th className="num">Last seen</th>
            </tr>
          </thead>
          <tbody>
            {models.length === 0 ? (
              <tr>
                <td className="name">No model usage recorded yet</td>
                {Array.from({ length: 8 }).map((_, i) => (
                  <td key={i}></td>
                ))}
              </tr>
            ) : (
              models.map((m, idx) => {
                const color = colorFor(m.model, indexMap);
                const share = totalAll > 0 ? m.total_tokens / totalAll : 0;
                const pctNum = share * 100;
                const pctStr = pctNum >= 1 ? Math.round(pctNum) : pctNum.toFixed(1);

                return (
                  <tr key={idx}>
                    <td className="name">
                      <span
                        style={{
                          display: 'inline-block',
                          width: '8px',
                          height: '8px',
                          borderRadius: '2px',
                          marginRight: '8px',
                          verticalAlign: 'middle',
                          backgroundColor: color,
                        }}
                      ></span>
                      {m.model || ''}
                    </td>
                    <td>
                      <div className="share-wrap">
                        <div className="share-bar">
                          <div
                            className="share-fill"
                            style={{
                              width: (share * 100).toFixed(1) + '%',
                              backgroundColor: color,
                            }}
                          ></div>
                        </div>
                        <span className="share-pct">{pctStr}%</span>
                      </div>
                    </td>
                    <td className="num" style={{ fontWeight: 650 }}>
                      {fmtTokens(m.total_tokens)}
                    </td>
                    <td className="num muted">{fmtTokens(m.input_tokens)}</td>
                    <td className="num muted">{fmtTokens(m.output_tokens)}</td>
                    <td className="num muted">{m.sessions}</td>
                    <td className="num muted">{m.api_calls}</td>
                    <td className="num">
                      <Sparkline model={m.model} dates={dates} byDateModel={byDateModel} color={color} />
                    </td>
                    <td className="rel num">{relTime(m.last_seen_iso)}</td>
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

// Port renderTierStrip (1165-1195)
function TierStrip({ models, totalAll }: { models: ModelRow[]; totalAll: number }) {
  const totals = { tiny: 0, fast: 0, standard: 0, deep: 0 };
  for (const m of models || []) {
    const t = tierForModel(m.model);
    totals[t] += Number(m.total_tokens) || 0;
  }
  const denom = totalAll > 0 ? totalAll : 1;

  return (
    <>
      <div className="tier-bar">
        {(['tiny', 'fast', 'standard', 'deep'] as const).map((key) => {
          const val = totals[key];
          const pct = (val / denom) * 100;
          if (val <= 0) return null;
          return (
            <div
              key={key}
              className="tier-seg"
              style={{
                width: Math.max(1, pct).toFixed(1) + '%',
                backgroundColor: TIER_META[key].color,
              }}
            ></div>
          );
        })}
      </div>
      <div className="tier-legend">
        {(['tiny', 'fast', 'standard', 'deep'] as const).map((key) => {
          const val = totals[key];
          const pct = (val / denom) * 100;
          return (
            <span key={key}>
              <span className="kpi-dot" style={{ backgroundColor: TIER_META[key].color }}></span>
              {key} {Math.round(pct)}% ({fmtTokens(val)})
            </span>
          );
        })}
      </div>
    </>
  );
}

const TIER_META = {
  tiny: { label: 'tiny', color: '#f59e0b' },
  fast: { label: 'fast', color: '#34d399' },
  standard: { label: 'standard', color: '#5b9bf5' },
  deep: { label: 'deep', color: '#a78bfa' },
};

// Port tierForModel (1156-1163)
export function tierForModel(model: string | null | undefined): 'tiny' | 'fast' | 'standard' | 'deep' {
  const m = String(model || '').toLowerCase();
  if (!m) return 'standard';
  if (m.includes('mini') || m.includes('nano') || m.includes('haiku')) return 'tiny';
  if (m.includes('flash') || m.includes('air') || m.includes('bolt') || m.includes('qwen4') || m.includes('a3b')) return 'fast';
  if (m.includes('max') || m.includes('pro') || m.includes('atlas') || m.includes('opus')) return 'deep';
  return 'standard';
}

// Port buildByDateModel (1120-1139)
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

// Port last14Days (1111-1119)
function last14Days(): string[] {
  const days: string[] = [];
  for (let i = 13; i >= 0; i--) {
    const d = new Date();
    d.setDate(d.getDate() - i);
    days.push(fmtDateKey(d));
  }
  return days;
}

// Port sparklineFor (1103-1110) — tiny SVG sparkline for 14-day trend
function Sparkline({
  model,
  dates,
  byDateModel,
  color,
}: {
  model: string | null;
  dates: string[];
  byDateModel: Map<string, Map<string, number>>;
  color: string;
}) {
  const series = dates.map((d) => {
    const m = byDateModel.get(d);
    return m ? m.get(String(model || '')) || 0 : 0;
  });
  const max = Math.max(...series, 1);
  const points = series.map((v, i) => `${(i / 13) * 60},${20 - (v / max) * 18}`).join(' ');

  return (
    <svg width="60" height="20" style={{ display: 'inline-block', verticalAlign: 'middle' }}>
      <polyline points={points} fill="none" stroke={color} strokeWidth="1.5" />
    </svg>
  );
}
