// GET /api/observability — port of dashboard.py L263-273.
// NOTE: no degraded fallback here (parity — Python has none for this route).
import { UsageDB } from '../../../lib/usage-db.ts';
import {
  dbFileMissing, dbPathFromEnv, json, missingDbResponse,
} from '../../../lib/http.ts';

export async function GET(_req?: Request): Promise<Response> {
  const dbPath = dbPathFromEnv();
  if (dbFileMissing(dbPath)) return missingDbResponse(dbPath);
  try {
    const db = new UsageDB(dbPath);
    return json(200, db.observability(14));
  } catch (e) {
    return json(503, { error: String((e as { message?: string })?.message || e) });
  }
}
