'use client';
// Calendar heatmap popover — port of renderCalendar (2359-2550) + stale note (2315-2323).

import { useState, useMemo } from 'react';
import { fmtTokens } from '../lib/format-client';
import type { TrendRow } from '../lib/types';

interface CalendarHeatmapProps {
  calRows: TrendRow[];
  trendRows: TrendRow[];
  trendRangeDays: number;
  selectedDate: string | null;
  rangeStart: string | null;
  rangeEnd: string | null;
  degraded: boolean;
  onSelectDay: (date: string) => void;
  onSelectRange: (start: string, end: string) => void;
  open: boolean;
  onClose: () => void;
}

const CAL_WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

export function CalendarHeatmap({
  calRows,
  trendRows,
  trendRangeDays,
  selectedDate,
  rangeStart,
  rangeEnd,
  degraded,
  onSelectDay,
  onSelectRange,
  open,
  onClose,
}: CalendarHeatmapProps) {
  const [viewMonth, setViewMonth] = useState(() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1);
  });
  const [locale, setLocale] = useState('en-US');

  const viewYear = viewMonth.getFullYear();
  const viewMonthIdx = viewMonth.getMonth();

  const { dayTotals, today, todayStr, minMonth, maxMonth } = useMemo(() => {
    const dayTotals = new Map<string, number>();
    for (const r of calRows || []) {
      if (!r || !r.date) continue;
      dayTotals.set(r.date, (dayTotals.get(r.date) || 0) + (Number(r.total_tokens) || 0));
    }
    for (const r of trendRows || []) {
      if (!r || !r.date) continue;
      if (!dayTotals.has(r.date)) {
        dayTotals.set(r.date, Number(r.total_tokens) || 0);
      }
    }
    const today = new Date();
    const todayStr = fmtDateKey(today);
    const minMonth = new Date(today.getFullYear(), today.getMonth() - 11, 1);
    const maxMonth = new Date(today.getFullYear(), today.getMonth(), 1);
    return { dayTotals, today, todayStr, minMonth, maxMonth };
  }, [calRows, trendRows]);

  if (!open) return null;

  const isRtl = locale.startsWith('ar') || locale.startsWith('he');
  const monthFmt = new Intl.DateTimeFormat(locale, { month: locale === 'en-US' ? 'short' : 'long' });
  const weekdayFmt = new Intl.DateTimeFormat(locale, { weekday: 'short' });

  const activeWindowSet = new Set<string>(
    rangeStart && rangeEnd
      ? datesBetween(rangeStart, rangeEnd)
      : lastNDays(trendRangeDays, selectedDate || todayStr)
  );

  const firstOfMonth = new Date(viewYear, viewMonthIdx, 1);
  const startDow = firstOfMonth.getDay();
  const daysInMonth = new Date(viewYear, viewMonthIdx + 1, 0).getDate();
  const totalCells = Math.ceil((startDow + daysInMonth) / 7) * 7;

  const cells: Array<{
    dateStr: string;
    dayNum: number;
    isOutside: boolean;
    isFuture: boolean;
    isToday: boolean;
    isSelected: boolean;
    inWindow: boolean;
    total: number;
  }> = [];

  for (let idx = 0; idx < totalCells; idx++) {
    const cellDate = new Date(viewYear, viewMonthIdx, 1 - startDow + idx);
    const dateStr = fmtDateKey(cellDate);
    const isOutside = cellDate.getMonth() !== viewMonthIdx;
    const isFuture = dateStr > todayStr;
    const isToday = dateStr === todayStr;
    const isSelected = rangeStart && rangeEnd
      ? dateStr === rangeStart || dateStr === rangeEnd
      : selectedDate ? dateStr === selectedDate : false;
    const inWindow = activeWindowSet.has(dateStr);
    const total = dayTotals.get(dateStr) || 0;

    cells.push({ dateStr, dayNum: cellDate.getDate(), isOutside, isFuture, isToday, isSelected, inWindow, total });
  }

  const handleDayClick = (cell: (typeof cells)[0]) => {
    if (cell.isFuture) return;

    if (!rangeStart || rangeEnd !== null || cell.dateStr === rangeStart) {
      // Single select
      onSelectDay(cell.dateStr);
      if (cell.isOutside) {
        const p = cell.dateStr.split('-').map(Number);
        setViewMonth(new Date(p[0], p[1] - 1, 1));
      }
    } else {
      // Range select
      const s = cell.dateStr < rangeStart ? cell.dateStr : rangeStart;
      const e = cell.dateStr < rangeStart ? rangeStart : cell.dateStr;
      onSelectRange(s, e);
    }
    onClose();
  };

  const triggerText = rangeStart && rangeEnd
    ? fmtMonthDay(rangeStart) + ' – ' + fmtShort(rangeEnd)
    : fmtShort(selectedDate || todayStr);

  return (
    <div className="chart-card scn-cal-card is-open" dir={isRtl ? 'rtl' : 'ltr'}>
      <div className="scn-cal-topbar">
        <select
          className="scn-cal-locale"
          aria-label="Calendar language"
          value={locale}
          onChange={(e) => setLocale(e.target.value)}
        >
          <option value="en-US">English</option>
          <option value="ar-SA">Arabic (العربية)</option>
          <option value="he-IL">Hebrew (עברית)</option>
        </select>
        <button
          type="button"
          className="icon-btn"
          aria-label="Close calendar"
          onClick={onClose}
        >
          ✕
        </button>
      </div>
      <div className="scn-cal-surface">
      <div className="scn-cal-header">
        <button
          type="button"
          className="scn-cal-nav"
          aria-label="Previous month"
          disabled={viewYear < minMonth.getFullYear() || (viewYear === minMonth.getFullYear() && viewMonthIdx <= minMonth.getMonth())}
          onClick={() => setViewMonth(new Date(viewYear, viewMonthIdx - 1, 1))}
        >
          <ChevronSvg dir="prev" />
        </button>

        <div className="scn-cal-selects">
          <select
            className="scn-cal-select"
            aria-label="Select month"
            value={viewMonthIdx}
            onChange={(e) => setViewMonth(new Date(viewYear, Number(e.target.value), 1))}
          >
            {Array.from({ length: 12 }, (_, m) => {
              const candidate = new Date(viewYear, m, 1);
              if (candidate < minMonth || candidate > maxMonth) return null;
              return (
                <option key={m} value={m}>
                  {monthFmt.format(new Date(viewYear, m, 1))}
                </option>
              );
            })}
          </select>

          <select
            className="scn-cal-select"
            aria-label="Select year"
            value={viewYear}
            onChange={(e) => setViewMonth(new Date(Number(e.target.value), viewMonthIdx, 1))}
          >
            {Array.from({ length: 12 }, (_, i) => {
              const y = maxMonth.getFullYear() - i;
              if (y < minMonth.getFullYear()) return null;
              return (
                <option key={y} value={y}>
                  {y}
                </option>
              );
            })}
          </select>
        </div>

        <button
          type="button"
          className="scn-cal-nav"
          aria-label="Next month"
          disabled={viewYear > maxMonth.getFullYear() || (viewYear === maxMonth.getFullYear() && viewMonthIdx >= maxMonth.getMonth())}
          onClick={() => setViewMonth(new Date(viewYear, viewMonthIdx + 1, 1))}
        >
          <ChevronSvg dir="next" />
        </button>
      </div>

      <div className="scn-cal-weekdays">
        {Array.from({ length: 7 }, (_, w) => (
          <div key={w} className="scn-cal-weekday">
            {locale === 'en-US' ? CAL_WEEKDAYS[w] : weekdayFmt.format(new Date(2026, 0, 4 + w))}
          </div>
        ))}
      </div>

      <div className="scn-cal-grid">
        {cells.map((cell) => (
          <button
            key={cell.dateStr}
            type="button"
            className={`scn-cal-day ${cell.isOutside ? 'is-outside' : ''} ${cell.total > 0 ? 'has-usage' : ''} ${cell.isToday ? 'is-today' : ''} ${cell.inWindow ? 'is-in-window' : ''} ${cell.isSelected ? 'is-selected' : ''}`}
            title={cell.dateStr + (cell.total ? ' · ' + fmtTokens(cell.total) + ' tokens' : ' · no tokens')}
            disabled={cell.isFuture}
            onClick={() => handleDayClick(cell)}
          >
            {cell.dayNum}
            {cell.total > 0 && <span className="scn-cal-dot"></span>}
          </button>
        ))}
      </div>

      {degraded && (
        <div className="scn-cal-stale">Showing stale data — could not reach the database.</div>
      )}

      <div className="scn-cal-trigger-text">{triggerText}</div>
      </div>
    </div>
  );
}

function ChevronSvg({ dir }: { dir: 'prev' | 'next' }) {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points={dir === 'prev' ? '15 18 9 12 15 6' : '9 18 15 12 9 6'} />
    </svg>
  );
}

function fmtShort(iso: string): string {
  const p = String(iso).split('-').map(Number);
  if (p.length !== 3) return iso;
  return new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function fmtMonthDay(iso: string): string {
  const p = String(iso).split('-').map(Number);
  if (p.length !== 3) return iso;
  return new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

function fmtDateKey(d: Date): string {
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}

function lastNDays(n: number, end?: string | null): string[] {
  const dates: string[] = [];
  const endD = end ? new Date(end + 'T00:00:00') : new Date();
  for (let i = n - 1; i >= 0; i--) {
    const d = new Date(endD);
    d.setDate(d.getDate() - i);
    dates.push(fmtDateKey(d));
  }
  return dates;
}

function datesBetween(start: string, end: string): string[] {
  const dates: string[] = [];
  const s = new Date(start + 'T00:00:00');
  const e = new Date(end + 'T00:00:00');
  const cur = new Date(s);
  while (cur <= e) {
    dates.push(fmtDateKey(cur));
    cur.setDate(cur.getDate() + 1);
  }
  return dates;
}
