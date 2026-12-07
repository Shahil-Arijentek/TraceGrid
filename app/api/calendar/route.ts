// GET /api/calendar — port of dashboard.py L207-227.
import { UsageDB } from '../../../lib/usage-db.ts';
import {
  dbErrorResponse, dbFileMissing, dbPathFromEnv, json, missingDbResponse,
} from '../../../lib/http.ts';
import { lastGood } from '../../../lib/state.ts';

export async function GET(_req?: Request): Promise<Response> {
  const dbPath = dbPathFromEnv();
  if (dbFileMissing(dbPath)) return missingDbResponse(dbPath);
  try {
    const db = new UsageDB(dbPath);
    const payload = { calendar: db.calendar(6), degraded: false };
    lastGood.calendar = payload;
    return json(200, payload);
  } catch (e) {
    const resp = dbErrorResponse(e, lastGood.calendar);
    return resp ?? json(503, { error: String(e) });
  }
}
