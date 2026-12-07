'use client';
// Main dashboard component — composes Shell + all data panels.
// Port of dashboard.py load() (2940-2955) and render() (3383-3390).

import { useState } from 'react';
import { Shell } from './Shell';
import { SummaryCards } from './SummaryCards';
import { ModelsTable } from './ModelsTable';
import { SessionsTable } from './SessionsTable';
import { AntigravityCard } from './AntigravityCard';
import { TrendChart } from './TrendChart';
import { CalendarHeatmap } from './CalendarHeatmap';
import { ObservabilityPanel } from './ObservabilityPanel';
import { SessionDrawer } from './SessionDrawer';
import { usePoll } from '../lib/hooks';
import type { StatsPayload, AntigravityPayload, CalendarPayload } from '../lib/types';

export default function Dashboard() {
  const [activeNav, setActiveNav] = useState<'overview' | 'flow' | 'tokens' | 'models' | 'sessions'>('overview');
  const [inspectorId, setInspectorId] = useState<string | null>(null);
  const [trendRangeDays, setTrendRangeDays] = useState(14);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [rangeStart, setRangeStart] = useState<string | null>(null);
  const [rangeEnd, setRangeEnd] = useState<string | null>(null);
  const [calendarOpen, setCalendarOpen] = useState(false);

  const statsPoll = usePoll<StatsPayload>('/api/stats', 5000);
  const agyPoll = usePoll<AntigravityPayload>('/api/antigravity', 60000);
  const calPoll = usePoll<CalendarPayload>('/api/calendar', 60000);

  const stats = statsPoll.data;
  const calRows = calPoll.data?.calendar || [];

  return (
    <>
      <Shell
        stats={statsPoll}
        activeNav={activeNav}
        onNavChange={setActiveNav}
        inspectorId={inspectorId}
        onInspect={setInspectorId}
        onCloseInspector={() => setInspectorId(null)}
      >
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
        <AntigravityCard agyPoll={agyPoll} />
        <ModelsTable models={stats?.models || []} trend={stats?.trend || []} />
        <SessionsTable sessions={stats?.sessions || []} onInspect={setInspectorId} />
        <ObservabilityPanel onInspect={setInspectorId} />
      </Shell>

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

      <SessionDrawer
        sessionId={inspectorId}
        onClose={() => setInspectorId(null)}
        onInspect={setInspectorId}
      />
    </>
  );
}
