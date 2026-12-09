// Last-good snapshot cache for degraded-mode fallbacks.
// Port of dashboard.py _State (L115-123): last_good / last_good_calendar /
// last_good_day, kept module-globally (on globalThis so Next dev HMR
// doesn't wipe it between reloads).

import type { DayPayload } from './types.ts';

export type LastGoodState = {
  stats: Record<string, unknown> | null;
  orchestration: Record<string, unknown> | null;
  calendar: Record<string, unknown> | null;
  // day payloads keyed by 'YYYY-MM-DD'; degraded flag stamped at serve time
  day: Map<string, DayPayload & { degraded: boolean }>;
};

function slot(): LastGoodState {
  const g = globalThis as Record<string, unknown>;
  if (!g.__usageLastGood) {
    g.__usageLastGood = { stats: null, orchestration: null, calendar: null, day: new Map() };
  }
  return g.__usageLastGood as LastGoodState;
}

export const lastGood: LastGoodState = slot();

export function resetState(): void {
  lastGood.stats = null;
  lastGood.orchestration = null;
  lastGood.calendar = null;
  lastGood.day.clear();
}