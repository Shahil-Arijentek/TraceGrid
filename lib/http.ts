// Shared HTTP helpers for API route handlers.
// Parity target: dashboard.py do_GET error contracts (L158-298).

import { statSync } from 'node:fs';
import { homedir } from 'node:os';
import { isAbsolute } from 'node:path';

export const DEFAULT_DB = '~/.hermes/state.db';
export const TREND_DAYS = 14;
export const SESSIONS_LIMIT = 50;

export function expandUser(p: string): string {
  if (p === '~') return homedir();
  if (p.startsWith('~/')) return homedir() + p.slice(1);
  return p;
}

/** Resolves the DB path: USAGE_DB env (expanded), else the default. */
export function dbPathFromEnv(): string {
  return expandUser(process.env.USAGE_DB || DEFAULT_DB);
}

export function json(status: number, payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8' },
  });
}

/** 503 database file not found: <expanded path> — checked BEFORE any query. */
export function missingDbResponse(expandedPath: string): Response {
  return json(503, { error: `database file not found: ${expandedPath}` });
}

export function dbFileMissing(expandedPath: string): boolean {
  try {
    return !statSync(expandedPath).isFile();
  } catch {
    return true;
  }
}

/** 'YYYY-MM-DD HH:MM:SS' local time (Python isoformat(sep=" ", timespec="seconds")). */
export function nowStamp(): string {
  const d = new Date();
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
    `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/**
 * Map a thrown error to an error Response, or null when the caller should
 * handle it. ENOENT-style failures (database file not found) never degrade:
 * always 503 {error}. Other DB errors fall back to lastGood when present.
 */
export function dbErrorResponse(e: unknown, lastGoodPayload: Record<string, unknown> | null): Response | null {
  const code = (e as { code?: string })?.code;
  const msg = String((e as { message?: string })?.message || e);
  if (code === 'ENOENT' || /no such file/i.test(msg)) {
    return json(503, { error: msg });
  }
  if (lastGoodPayload) {
    return json(200, { ...lastGoodPayload, degraded: true });
  }
  return json(503, { error: msg });
}

/** Strict 'YYYY-MM-DD' validation with calendar round-trip (Python strptime parity). */
export function validDate(dateIso: string): boolean {
  if (typeof dateIso !== 'string') return false;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateIso);
  if (!m) return false;
  const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
  if (mo < 1 || mo > 12 || d < 1 || d > 31) return false;
  const dt = new Date(y, mo - 1, d);
  return dt.getFullYear() === y && dt.getMonth() === mo - 1 && dt.getDate() === d;
}
