'use client';
// Main dashboard component — composes Shell + all data panels.
// Port of dashboard.py load() (2940-2955) and render() (3383-3390).

import { useState, useMemo, useEffect, useRef } from 'react';
import { Shell } from './Shell';
import { SummaryCards } from './SummaryCards';
import { ModelsTable } from './ModelsTable';
import { SessionsTable } from './SessionsTable';
import { AntigravityCard } from './AntigravityCard';
import { TrendChart } from './TrendChart';
import { CalendarHeatmap } from './CalendarHeatmap';
import { ObservabilityPanel } from './ObservabilityPanel';
import { OrchestrationFlow } from './OrchestrationFlow';
import { SessionDrawer } from './SessionDrawer';
import {
  LoadingBanner,
  SummaryCardsSkeleton,
  TrendChartSkeleton,
  OrchestrationFlowSkeleton,
  AntigravityCardSkeleton,
  TableCardSkeleton,
} from './Skeletons';
import { usePoll } from '../lib/hooks';
import { consumeSessionParam } from '../lib/deep-link';
import type { StatsPayload, AntigravityPayload, CalendarPayload, SessionRow, ModelRow } from '../lib/types';

function exportCsv(sessions: SessionRow[]) {
  const header = '"Session","Source","Model","Input","Output","Total","Health"';
  const rows = sessions.map((s) => {
    const q = (v: unknown) => '"' + String(v ?? '').replace(/"/g, '""') + '"';
    return [
      q(s.id),
      q(s.source),
      q(s.model),
      q(s.input_tokens || 0),
      q(s.output_tokens || 0),
      q(s.total_tokens || 0),
      q(s.health || ''),
    ].join(',');
  });
  const csv = [header, ...rows].join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'agent-fleet-telemetry-' + new Date().toISOString().slice(0, 10) + '.csv';
  a.click();
  URL.revokeObjectURL(url);
}

export default function Dashboard() {
  const [activeNav, setActiveNav] = useState<'overview' | 'flow' | 'tokens' | 'models' | 'sessions'>('overview');
  const [inspectorId, setInspectorId] = useState<string | null>(null);
  const [trendRangeDays, setTrendRangeDays] = useState(14);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [rangeStart, setRangeStart] = useState<string | null>(null);
  const [rangeEnd, setRangeEnd] = useState<string | null>(null);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [minBootDone, setMinBootDone] = useState(false);

  useEffect(() => {
    const id = setTimeout(() => setMinBootDone(true), 450);
    return () => clearTimeout(id);
  }, []);

  const statsPoll = usePoll<StatsPayload>('/api/stats', 5000);
  const agyPoll = usePoll<AntigravityPayload>('/api/antigravity?refresh=1', 30000);
  const calPoll = usePoll<CalendarPayload>('/api/calendar', 60000);

  const stats = statsPoll.data;
  const calRows = calPoll.data?.calendar || [];
  const isInitialStatsLoading = !minBootDone || (!stats && !statsPoll.error);
  const isInitialAgyLoading = !minBootDone || (!agyPoll.data && !agyPoll.error);

  // Deep link: the menu bar app opens /?session=<id>; honour it once stats land,
  // then strip the param (replaceState so no extra history entries are pushed).
  const deepLinkConsumed = useRef(false);
  useEffect(() => {
    if (deepLinkConsumed.current || !stats) return;
    deepLinkConsumed.current = true;
    const id = consumeSessionParam(window.location.search);
    if (id) {
      setInspectorId(id);
      setActiveNav('overview');
    }
    const p = new URLSearchParams(window.location.search);
    if (p.has('session')) {
      p.delete('session');
      const qs = p.toString();
      window.history.replaceState(null, '', window.location.pathname + (qs ? '?' + qs : ''));
    }
  }, [stats?.sessions]);

  // Global search filter (port of dashboard.py:3419-3437): case-insensitive substring
  // across session id/model/source and model display_name/model.
  const filteredSessions = useMemo(() => {
    const all: SessionRow[] = stats?.sessions || [];
    if (!searchQuery.trim()) return all;
    const q = searchQuery.trim().toLowerCase();
    return all.filter(
      (s) =>
        (s.id || '').toLowerCase().includes(q) ||
        (s.model || '').toLowerCase().includes(q) ||
        (s.source || '').toLowerCase().includes(q),
    );
  }, [stats?.sessions, searchQuery]);

  const filteredModels = useMemo(() => {
    const all: ModelRow[] = stats?.models || [];
    if (!searchQuery.trim()) return all;
    const q = searchQuery.trim().toLowerCase();
    return all.filter(
      (m) =>
        (m.model || '').toLowerCase().includes(q),
    );
  }, [stats?.models, searchQuery]);

  const calendarLabel =
    rangeStart && rangeEnd
      ? `${rangeStart} – ${rangeEnd}`
      : selectedDate || 'Pick date';

  const calendarNode = (
    <CalendarHeatmap
      calRows={calRows}
      trendRows={stats?.trend || []}
      trendRangeDays={trendRangeDays}
      selectedDate={selectedDate}
      rangeStart={rangeStart}
      rangeEnd={rangeEnd}
      degraded={!!calPoll.degraded}
      onSelectDay={(d) => {
        setRangeStart(d);
        setRangeEnd(null);
        setSelectedDate(d);
      }}
      onSelectRange={(s, e) => {
        setRangeStart(s);
        setRangeEnd(e);
        setSelectedDate(e);
      }}
      open={calendarOpen}
      onClose={() => setCalendarOpen(false)}
    />
  );

  return (
    <>
      <Shell
        stats={statsPoll}
        activeNav={activeNav}
        onNavChange={setActiveNav}
        inspectorId={inspectorId}
        onInspect={setInspectorId}
        onCloseInspector={() => setInspectorId(null)}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        onExportCsv={() => exportCsv(filteredSessions)}
        trendRangeDays={trendRangeDays}
        onRangeChange={setTrendRangeDays}
        calendarOpen={calendarOpen}
        onToggleCalendar={() => setCalendarOpen((v) => !v)}
        calendarLabel={calendarLabel}
        calendarNode={calendarNode}
        showReset={!!(selectedDate || rangeStart)}
        onResetDate={() => {
          setSelectedDate(null);
          setRangeStart(null);
          setRangeEnd(null);
        }}
        isLoading={isInitialStatsLoading}
      >
        {isInitialStatsLoading && <LoadingBanner />}
        {(activeNav === 'overview' || activeNav === 'tokens') && (
          <>
            {isInitialStatsLoading ? (
              <>
                <SummaryCardsSkeleton />
                <TrendChartSkeleton />
              </>
            ) : (
              <>
                <SummaryCards
                  summary={stats?.summary || null}
                  sessions={stats?.sessions || []}
                  trend={stats?.trend || []}
                  calRows={calRows}
                />
                <TrendChart
                  trend={stats?.trend || []}
                  models={stats?.models || []}
                  calendarRows={calRows}
                  trendRangeDays={trendRangeDays}
                  onRangeChange={setTrendRangeDays}
                  selectedDate={selectedDate}
                  onSelectDate={setSelectedDate}
                />
              </>
            )}
            {isInitialAgyLoading ? <AntigravityCardSkeleton /> : <AntigravityCard agyPoll={agyPoll} />}
          </>
        )}
        {(activeNav === 'overview' || activeNav === 'flow') && (
          isInitialStatsLoading ? (
            <OrchestrationFlowSkeleton />
          ) : (
            <OrchestrationFlow
              sessions={filteredSessions}
              models={stats?.models || []}
              onInspect={setInspectorId}
            />
          )
        )}
        {(activeNav === 'overview' || activeNav === 'models') && (
          isInitialStatsLoading ? (
            <TableCardSkeleton titleWidth={90} rows={5} />
          ) : (
            <ModelsTable models={filteredModels} trend={stats?.trend || []} />
          )
        )}
        {(activeNav === 'overview' || activeNav === 'sessions') && (
          isInitialStatsLoading ? (
            <TableCardSkeleton titleWidth={110} rows={6} />
          ) : (
            <SessionsTable sessions={filteredSessions} onInspect={setInspectorId} />
          )
        )}
        {(activeNav === 'overview' || activeNav === 'models') && (
          <ObservabilityPanel onInspect={setInspectorId} />
        )}
      </Shell>

      <SessionDrawer
        sessionId={inspectorId}
        onClose={() => setInspectorId(null)}
        onInspect={setInspectorId}
      />
    </>
  );
}
