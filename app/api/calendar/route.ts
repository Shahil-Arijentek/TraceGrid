// GET /api/calendar — port of dashboard.py L207-227.
import { UsageDB } from '../../../lib/usage-db.ts';
import { mergeTrend, readLiteLLMEvents } from '../../../lib/litellm-telemetry.ts';
import {
  dbErrorResponse, dbFileMissing, dbPathFromEnv, json, missingDbResponse,
} from '../../../lib/http.ts';
import { lastGood } from '../../../lib/state.ts';

export async function GET(_req?: Request): Promise<Response> {
  const dbPath = dbPathFromEnv();
  if (dbFileMissing(dbPath)) return missingDbResponse(dbPath);
  try {
    const db = new UsageDB(dbPath);
    const events = readLiteLLMEvents();
    const cutoff = Date.now() / 1000 - 6 * 30.4375 * 86400.0;
    const payload = { calendar: mergeTrend(db.calendar(6), events, cutoff), degraded: false };
    lastGood.calendar = payload;
    return json(200, payload);
  } catch (e) {
    const resp = dbErrorResponse(e, lastGood.calendar);
    return resp ?? json(503, { error: String(e) });
  }
}
