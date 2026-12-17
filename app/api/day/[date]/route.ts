// GET /api/day/[date] — port of dashboard.py L228-262.
import { UsageDB } from '../../../../lib/usage-db.ts';
import { mergeDay, readLiteLLMEvents } from '../../../../lib/litellm-telemetry.ts';
import {
  dbErrorResponse, dbFileMissing, dbPathFromEnv, json, missingDbResponse, validDate,
} from '../../../../lib/http.ts';
import { lastGood } from '../../../../lib/state.ts';

type Ctx = { params: Promise<{ date: string }> };

export async function GET(_req: Request, ctx: Ctx): Promise<Response> {
  const { date } = await ctx.params;
  if (!validDate(date)) return json(404, { error: `invalid date: ${date}` });

  const dbPath = dbPathFromEnv();
  if (dbFileMissing(dbPath)) return missingDbResponse(dbPath);
  try {
    const db = new UsageDB(dbPath);
    const day = mergeDay(db.day(date), date, readLiteLLMEvents());
    const payload = { models: day.models, sessions: day.sessions, degraded: false };
    lastGood.day.set(date, payload);
    return json(200, payload);
  } catch (e) {
    const code = (e as { code?: string })?.code;
    const msg = String((e as { message?: string })?.message || e);
    // ValueError-equivalent from UsageDB.day() -> 404 (Python L252-253)
    if ((e as { name?: string })?.name === 'ValueError') {
      return json(404, { error: msg });
    }
    if (code === 'ENOENT' || /no such file/i.test(msg)) {
      return json(503, { error: msg });
    }
    const prev = lastGood.day.get(date);
    if (prev) return json(200, { ...prev, degraded: true });
    return json(503, { error: msg });
  }
}
