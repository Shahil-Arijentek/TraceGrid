// GET /api/antigravity — port of dashboard.py L164-184.
import { getAntigravity } from '../../../lib/agy.ts';

export async function GET(req: Request): Promise<Response> {
  const url = new URL(req.url);
  const force = url.searchParams.get('refresh') === '1';
  const payload = await getAntigravity(force);
  return Response.json(payload);
}
