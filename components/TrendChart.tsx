'use client';
// Trend chart — port of renderTrend (1453-1740) + hover/click interactions.

import { useState, useMemo } from 'react';
import { fmtTokens, colorFor, modelIndexMap } from '../lib/format-client';
import { fmtDateKey, lastNDays, datesBetween } from '../lib/format-client';
import { niceCeil, fmtAxisTokens } from './charts';
import type { ModelRow, TrendRow } from '../lib/types';

interface TrendChartProps {
  trend: TrendRow[];
  models: ModelRow[];
  calendarRows: TrendRow[];
  trendRangeDays: number;
  onRangeChange: (days: number) => void;
  selectedDate: string | null;
  onSelectDate: (date: string | null) => void;
}

export function TrendChart({
  trend,
  models,
  calendarRows,
  trendRangeDays,
  onRangeChange,
  selectedDate,
  onSelectDate,
}: TrendChartProps) {
  const [hiddenModels, setHiddenModels] = useState<Set<string>>(new Set());
  const [tooltip, setTooltip] = useState<{ date: string; total: number; rows: Array<{ name: string; val: number; color: string }> } | null>(null);
  const [tooltipPos, setTooltipPos] = useState<{ x: number; y: number }>({ x: 0, y: 0 });

  const indexMap = useMemo(() => modelIndexMap(models), [models]);

  const { dates, seriesData, seriesMeta, dayTotals, maxVal, activeEnd } = useMemo(() => {
    const todayStr = fmtDateKey(new Date());
    const dates = lastNDays(trendRangeDays, selectedDate || todayStr);
    const activeEnd = selectedDate || todayStr;

    // Build byDateModel from trend + calendar
    const buildByDateModel = (rows: TrendRow[]): Map<string, Map<string, number>> => {
      const map = new Map<string, Map<string, number>>();
      for (const r of rows || []) {
        if (!r || !r.date || !r.model) continue;
        if (!map.has(r.date)) map.set(r.date, new Map());
        const mm = map.get(r.date)!;
        mm.set(r.model, (mm.get(r.model) || 0) + (Number(r.total_tokens) || 0));
      }
      return map;
    };

    const fullByDateModel = calendarRows.length
      ? (() => {
          const combined = buildByDateModel(calendarRows);
          const recent = buildByDateModel(trend);
          for (const [d, m] of recent) combined.set(d, m);
          return combined;
        })()
      : buildByDateModel(trend);

    // Filter to date window
    const windowByDateModel = new Map<string, Map<string, number>>();
    for (const d of dates) {
      const m = fullByDateModel.get(d);
      if (m) windowByDateModel.set(d, m);
    }

    // Rank models by total tokens in window
    const modelTotals = new Map<string, number>();
    for (const [, m] of windowByDateModel) {
      for (const [model, v] of m) {
        modelTotals.set(model, (modelTotals.get(model) || 0) + v);
      }
    }
    const orderIndex = new Map<string, number>();
    (models || []).forEach((m, i) => orderIndex.set(m.model || '', i));
    const ranked = [...modelTotals.entries()].sort(
      (a, b) => (b[1] - a[1]) || ((orderIndex.get(a[0]) ?? 99) - (orderIndex.get(b[0]) ?? 99))
    );
    const topNames = ranked.slice(0, 5).map(([n]) => n);
    const otherNames = ranked.slice(5).map(([n]) => n);

    const seriesMeta = topNames.map((name) => ({
      key: name,
      label: name,
      color: colorFor(name, indexMap),
      total: modelTotals.get(name) || 0,
      hidden: hiddenModels.has(name),
    }));
    const otherTotal = otherNames.reduce((sum, n) => sum + (modelTotals.get(n) || 0), 0);
    if (otherNames.length) {
      seriesMeta.push({
        key: '__other__',
        label: 'other',
        color: '#94a3b8',
        total: otherTotal,
        hidden: hiddenModels.has('__other__'),
      });
    }

    const seriesData = seriesMeta.map((s) =>
      dates.map((d) => {
        const m = windowByDateModel.get(d);
        if (!m) return 0;
        if (s.key === '__other__') {
          let sum = 0;
          for (const n of otherNames) sum += m.get(n) || 0;
          return sum;
        }
        return m.get(s.key) || 0;
      })
    );

    const visibleIndices = seriesMeta.map((s, i) => (s.hidden ? -1 : i)).filter((i) => i >= 0);
    const W = 760, H = 250, padL = 48, padR = 12, padTop = 24, padBottom = 28;
    const innerW = W - padL - padR;
    const innerH = H - padTop - padBottom;
    const dayTotals = dates.map((_, i) => visibleIndices.reduce((sum, idx) => sum + (seriesData[idx][i] || 0), 0));
    const rawMax = Math.max(1, ...dayTotals);
    const maxVal = niceCeil(rawMax, 3);

    return { dates, seriesData, seriesMeta, dayTotals, maxVal, activeEnd };
  }, [trend, models, calendarRows, trendRangeDays, selectedDate, hiddenModels, indexMap]);

  const W = 760, H = 250, padL = 48, padR = 12, padTop = 24, padBottom = 28;
  const innerW = W - padL - padR;
  const innerH = H - padTop - padBottom;
  const slot = innerW / dates.length;
  const barW = Math.max(4, Math.min(34, slot * 0.62));
  const xAt = (i: number) => padL + slot * (i + 0.5);
  const yAt = (v: number) => padTop + innerH * (1 - v / maxVal);
  const ticks = [0, 1 / 3, 2 / 3, 1].map((f) => maxVal * f);
  const selIdx = dates.indexOf(activeEnd);

  const toggleModel = (key: string) => {
    setHiddenModels((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const hasData = seriesData.length > 0 && seriesData.some((arr) => arr.some((v) => v > 0));

  const rangeNames: Record<number, string> = {
    7: '7-day window',
    14: '14-day window',
    30: '1-month window',
    180: '6-month window',
  };

  return (
    <div className="section-card" data-section="overview tokens">
      <div className="section-head">
        <div>
          <h2 className="section-title">Token usage trend</h2>
          <span className="section-sub">
            {dates[0]} → {dates[dates.length - 1]} ({rangeNames[trendRangeDays] || `${trendRangeDays} days`})
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <div className="range-pills" role="group" aria-label="Time range">
            <button
              type="button"
              className={`range-pill ${trendRangeDays === 7 ? 'is-active' : ''}`}
              onClick={() => onRangeChange(7)}
            >
              7D
            </button>
            <button
              type="button"
              className={`range-pill ${trendRangeDays === 14 ? 'is-active' : ''}`}
              onClick={() => onRangeChange(14)}
            >
              14D
            </button>
            <button
              type="button"
              className={`range-pill ${trendRangeDays === 30 ? 'is-active' : ''}`}
              onClick={() => onRangeChange(30)}
            >
              1M
            </button>
            <button
              type="button"
              className={`range-pill ${trendRangeDays === 180 ? 'is-active' : ''}`}
              onClick={() => onRangeChange(180)}
            >
              6M
            </button>
          </div>
        </div>
      </div>

      <div style={{ position: 'relative' }}>
        <svg
          viewBox={`0 0 ${W} ${H}`}
          width="100%"
          height="250"
          style={{ display: 'block', maxWidth: '100%', height: 'auto' }}
          onMouseMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const svgX = ((e.clientX - rect.left) / rect.width) * W;
            const rawIdx = Math.floor((svgX - padL) / slot);
            const i = Math.max(0, Math.min(dates.length - 1, rawIdx));
            const cx = xAt(i);
            const hlW = Math.max(barW + 6, Math.min(slot, barW + 10));
            setTooltipPos({ x: cx, y: e.clientY - rect.top });

            const rows = seriesData
              .map((arr, idx) => ({ name: seriesMeta[idx].label, val: arr[i] || 0, color: seriesMeta[idx].color }))
              .filter((r) => r.val > 0)
              .sort((a, b) => b.val - a.val);

            setTooltip({ date: dates[i], total: dayTotals[i] || 0, rows });
          }}
          onMouseLeave={() => setTooltip(null)}
          onClick={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const svgX = ((e.clientX - rect.left) / rect.width) * W;
            const rawIdx = Math.floor((svgX - padL) / slot);
            const i = Math.max(0, Math.min(dates.length - 1, rawIdx));
            onSelectDate(dates[i]);
          }}
        >
          {/* Gridlines + y labels */}
          {ticks.map((t, i) => {
            const y = yAt(t);
            const isZero = t === 0;
            return (
              <g key={i}>
                <line
                  x1={padL}
                  y1={y}
                  x2={W - padR}
                  y2={y}
                  stroke="rgba(148, 163, 184, 0.12)"
                  strokeWidth={1}
                  strokeDasharray={isZero ? '' : '3 3'}
                  opacity={isZero ? 0.9 : 0.7}
                />
                <text x={padL - 10} y={y + 3.5} textAnchor="end" fill="#8b98b0" fontSize={10}>
                  {fmtAxisTokens(t)}
                </text>
              </g>
            );
          })}

          {/* Selected date column highlight */}
          {selIdx >= 0 && (
            <rect
              x={(xAt(selIdx) - Math.max(barW + 10, Math.min(slot - 2, barW + 14)) / 2).toFixed(2)}
              y={padTop - 16}
              width={Math.max(barW + 10, Math.min(slot - 2, barW + 14)).toFixed(2)}
              height={(innerH + 16).toFixed(2)}
              rx={6}
              fill="rgba(148, 163, 184, 0.04)"
              stroke="rgba(148, 163, 184, 0.25)"
              strokeWidth={1}
            />
          )}

          {/* X labels */}
          {dates.map((d, i) => {
            const isSel = i === selIdx;
            const labelStep = dates.length <= 16 ? 1 : Math.ceil(dates.length / 8);
            const showLabel = isSel || i % labelStep === 0 || i === dates.length - 1;
            if (!showLabel) return null;
            const p = d.split('-').map(Number);
            const label = new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', {
              month: 'short',
              day: 'numeric',
            });
            return (
              <text
                key={i}
                x={xAt(i)}
                y={H - 8}
                textAnchor="middle"
                fill={isSel ? '#f1f5f9' : '#8b98b0'}
                fontWeight={isSel ? '650' : '400'}
                fontSize={9.5}
              >
                {label}
              </text>
            );
          })}

          {/* Stacked bars */}
          {hasData && (
            <>
              {dates.map((_, i) => {
                let acc = 0;
                const bx = xAt(i) - barW / 2;
                const stackOrder = [...seriesMeta.map((_, idx) => idx)].sort((a, b) => {
                  const aIsOther = seriesMeta[a].key === '__other__' ? 0 : 1;
                  const bIsOther = seriesMeta[b].key === '__other__' ? 0 : 1;
                  return aIsOther - bIsOther;
                });
                const nonZero = stackOrder.filter((idx) => !seriesMeta[idx].hidden && (seriesData[idx][i] || 0) > 0);

                return nonZero.map((idx, pos) => {
                  const val = seriesData[idx][i] || 0;
                  const yBottom = yAt(acc);
                  const yTop = yAt(acc + val);
                  const h = Math.max(1.5, yBottom - yTop);
                  const isTop = pos === nonZero.length - 1;
                  acc += val;
                  return (
                    <rect
                      key={`${i}-${idx}`}
                      x={bx.toFixed(2)}
                      y={yTop.toFixed(2)}
                      width={barW.toFixed(2)}
                      height={h.toFixed(2)}
                      rx={isTop ? 3 : 0}
                      fill={seriesMeta[idx].color}
                    />
                  );
                });
              })}

              {/* Value labels on top of bars */}
              {dates.length <= 31 &&
                dates.map((_, i) => {
                  let acc = 0;
                  for (const idx of seriesMeta.map((_, idx) => idx)) {
                    if (!seriesMeta[idx].hidden) acc += seriesData[idx][i] || 0;
                  }
                  if (acc <= 0) return null;
                  return (
                    <text
                      key={i}
                      x={xAt(i).toFixed(2)}
                      y={(yAt(acc) - 5).toFixed(2)}
                      textAnchor="middle"
                      fill={i === selIdx ? '#f1f5f9' : '#8b98b0'}
                      fontSize={9}
                      fontWeight={i === selIdx ? '650' : '500'}
                      style={{ fontVariantNumeric: 'tabular-nums' }}
                    >
                      {fmtAxisTokens(acc)}
                    </text>
                  );
                })}
            </>
          )}

          {/* No data message */}
          {!hasData && (
            <text x={380} y={132} textAnchor="middle" fill="#8b98b0" fontSize={13}>
              No usage data for {dates[0]} → {dates[dates.length - 1]}
            </text>
          )}
        </svg>

        {/* Tooltip */}
        {tooltip && (
          <div
            className="chart-tooltip"
            style={{
              position: 'absolute',
              left: `${(tooltipPos.x / W) * 100}%`,
              top: `${tooltipPos.y}px`,
              transform: tooltipPos.x > W * 0.7 ? 'translateX(-110%)' : 'translateX(10px)',
            }}
          >
            <div className="chart-tooltip-time">
              <span>{tooltip.date}</span>
              <span>{fmtTokens(tooltip.total)} total</span>
            </div>
            {tooltip.rows.length === 0 ? (
              <div className="muted">No usage recorded</div>
            ) : (
              tooltip.rows.map((r, i) => (
                <div key={i} className="chart-tooltip-row">
                  <span className="chart-tooltip-name">
                    <span className="chart-tooltip-swatch" style={{ backgroundColor: r.color }}></span>
                    <span>{r.name}</span>
                  </span>
                  <span className="chart-tooltip-val">{fmtTokens(r.val)}</span>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      {/* Legend */}
      <div className="chart-legend">
        {seriesMeta.map((s) => (
          <button
            key={s.key}
            type="button"
            className={`chart-legend-item ${s.hidden ? 'is-hidden' : ''}`}
            onClick={() => toggleModel(s.key)}
          >
            <span className="chart-legend-dot" style={{ backgroundColor: s.color }}></span>
            <span>{s.label}</span>
            <span className="chart-legend-total">{fmtTokens(s.total)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
