// GET /api/stats — port of dashboard.py L185-206.
import { UsageDB } from '../../../lib/usage-db.ts';
import {
  mergeModels, mergeSessions, mergeSummary, mergeTrend, readLiteLLMEvents,
} from '../../../lib/litellm-telemetry.ts';
import {
  TREND_DAYS, SESSIONS_LIMIT, dbErrorResponse, dbFileMissing,
  dbPathFromEnv, json, missingDbResponse, nowStamp,
} from '../../../lib/http.ts';
import { lastGood } from '../../../lib/state.ts';

export async function GET(_req?: Request): Promise<Response> {
  const dbPath = dbPathFromEnv();
  if (dbFileMissing(dbPath)) return missingDbResponse(dbPath);
  try {
    const db = new UsageDB(dbPath);
    const events = readLiteLLMEvents();
    const trendCutoff = Date.now() / 1000 - TREND_DAYS * 86400.0;
    const payload = {
      summary: mergeSummary(db.summary(), events),
      models: mergeModels(db.perModel(), events),
      trend: mergeTrend(db.trend(TREND_DAYS), events, trendCutoff),
      sessions: mergeSessions(db.recentSessions(SESSIONS_LIMIT), events, SESSIONS_LIMIT),
      generated_at: nowStamp(),
      degraded: false,
    };
    lastGood.stats = payload;
    return json(200, payload);
  } catch (e) {
    const resp = dbErrorResponse(e, lastGood.stats);
    if (resp) return resp;
    // degraded stats must carry a FRESH generated_at (Python L199-203)
    const degraded = { ...(lastGood.stats as Record<string, unknown>), degraded: true, generated_at: nowStamp() };
    return json(200, degraded);
  }
}
