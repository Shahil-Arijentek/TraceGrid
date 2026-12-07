// GET /api/stats — port of dashboard.py L185-206.
import { UsageDB } from '../../../lib/usage-db.ts';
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
    const payload = {
      summary: db.summary(),
      models: db.perModel(),
      trend: db.trend(TREND_DAYS),
      sessions: db.recentSessions(SESSIONS_LIMIT),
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
