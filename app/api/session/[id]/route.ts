// GET /api/session/[id] — port of dashboard.py L274-292.
import { UsageDB } from '../../../../lib/usage-db.ts';
import { getLiteLLMSessionDetail } from '../../../../lib/litellm-telemetry.ts';
import {
  dbFileMissing, dbPathFromEnv, json, missingDbResponse,
} from '../../../../lib/http.ts';

type Ctx = { params: Promise<{ id: string }> };

export async function GET(_req: Request, ctx: Ctx): Promise<Response> {
  const { id } = await ctx.params;
  if (!id) return json(404, { error: 'missing session id' });

  const dbPath = dbPathFromEnv();
  if (dbFileMissing(dbPath)) return missingDbResponse(dbPath);
  try {
    const db = new UsageDB(dbPath);
    const detail = db.sessionDetail(id) ?? getLiteLLMSessionDetail(id);
    if (detail === null) return json(404, { error: `session not found: ${id}` });
    return json(200, detail);
  } catch (e) {
    return json(503, { error: String((e as { message?: string })?.message || e) });
  }
}
