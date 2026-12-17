// GET /api/orchestration — live-first orchestration view (root + children + dispatches).
import { UsageDB } from '../../../lib/usage-db.ts';
import { mergeOrchestration, readLiteLLMEvents } from '../../../lib/litellm-telemetry.ts';
import {
  dbErrorResponse, dbFileMissing,
  dbPathFromEnv, json, missingDbResponse, nowStamp,
} from '../../../lib/http.ts';
import { lastGood } from '../../../lib/state.ts';

export async function GET(_req?: Request): Promise<Response> {
  const dbPath = dbPathFromEnv();
  if (dbFileMissing(dbPath)) return missingDbResponse(dbPath);
  try {
    const db = new UsageDB(dbPath);
    const payload = mergeOrchestration(db.orchestration(), readLiteLLMEvents());
    lastGood.orchestration = payload as unknown as Record<string, unknown>;
    return json(200, payload);
  } catch (e) {
    const resp = dbErrorResponse(e, lastGood.orchestration);
    if (resp) return resp;
    // degraded payload must carry a FRESH generated_at
    const degraded = { ...(lastGood.orchestration as Record<string, unknown>), degraded: true, generated_at: nowStamp() };
    return json(200, degraded);
  }
}