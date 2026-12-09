// Read-only query layer over the Hermes agent state.db.
// Port of usage_db.py — every public reading method opens a fresh
// read-only connection per call (file:<path>?mode=ro, busy_timeout=2000)
// and never writes to the DB. On a busy/locked error the call is retried
// up to 3 times with backoff (100/300 ms), then the error propagates.

import { DatabaseSync } from 'node:sqlite';
import { homedir } from 'node:os';
import { isAbsolute } from 'node:path';
import type {
  DayPayload, ModelRow, ObservabilityPayload, OrchestrationDispatch,
  OrchestrationPayload, SessionDetail, SessionRow,
  Summary, TrendRow,
} from './types.ts';

export const BUSY_TIMEOUT_MS = 2000;
export const MAX_ATTEMPTS = 3;
export const BACKOFF_MS = [100, 300] as const; // before attempt 2 and attempt 3

const OPTIONAL_SESSION_COLS = [
  'parent_session_id', 'title', 'cwd', 'git_branch',
  'message_count', 'tool_call_count', 'api_call_count',
  'cache_read_tokens', 'cache_write_tokens', 'reasoning_tokens',
  'last_activity_at', 'last_activity_description',
  'rewind_count', 'compression_ineffective_count', 'end_reason', 'tool_names',
] as const;

const FILE_PATH_RE = /(?:\/[A-Za-z0-9._-]+){2,}/g;

function expanduser(p: string): string {
  if (p === '~') return homedir();
  if (p.startsWith('~/')) return homedir() + p.slice(1);
  return p;
}

/** 1234 -> '1.2K', 22649423 -> '22.6M', 0 -> '0'. */
export function formatTokens(n: number | null): string {
  let v = n === null || n === undefined ? 0 : Number(n);
  if (!Number.isFinite(v)) v = 0;
  if (Math.abs(v) < 1000) return String(Math.trunc(v));
  const fmt = (value: number, divisor: number, suffix: string) =>
    (value / divisor).toFixed(1) + suffix;
  if (Math.abs(v) < 1_000_000) return fmt(v, 1_000, 'K');
  if (Math.abs(v) < 1_000_000_000) return fmt(v, 1_000_000, 'M');
  return fmt(v, 1_000_000_000, 'B');
}

/** unixepoch seconds -> local 'YYYY-MM-DD HH:MM' (Python isoformat(sep=" ", timespec="minutes")). */
function iso(ts: number | null | undefined): string | null {
  if (ts === null || ts === undefined) return null;
  const d = new Date(ts * 1000);
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
    `${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** Local date key 'YYYY-MM-DD' from unixepoch seconds (Python .date().isoformat()). */
function localDateKey(ts: number): string {
  const d = new Date(ts * 1000);
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Local 'YYYY-MM-DD HH:MM:SS' — mirrors lib/http.ts nowStamp() (data layer stays import-free). */
function nowStampLocal(): string {
  const d = new Date();
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
    `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/** First non-empty string among the candidate slots, trimmed to 80 chars. */
function firstLabel(candidates: unknown[]): string | null {
  for (const c of candidates) {
    if (typeof c === 'string' && c.trim() !== '') return c.trim().slice(0, 80);
  }
  return null;
}

/** Extract a display label from a defensively-parsed task_json value. */
function taskLabel(parsed: unknown): string | null {
  if (typeof parsed === 'string') return parsed.slice(0, 80);
  if (parsed === null || typeof parsed !== 'object') return null;
  const obj = parsed as Record<string, unknown>;
  if (Array.isArray(obj.tasks)) {
    const tasks = obj.tasks as unknown[];
    if (tasks.length > 0 && typeof tasks[0] === 'object' && tasks[0] !== null) {
      const first = tasks[0] as Record<string, unknown>;
      return firstLabel([first['label'], first['name'], first['title'], first['goal']]);
    }
  }
  return firstLabel([obj['label'], obj['name'], obj['title'], obj['goal']]);
}

/** Extract a route/option from a defensively-parsed task_json value. */
function taskRoute(parsed: unknown): string | null {
  if (parsed === null || typeof parsed !== 'object') return null;
  const obj = parsed as Record<string, unknown>;
  const direct = typeof obj['option'] === 'string' ? obj['option']
    : typeof obj['route'] === 'string' ? obj['route'] : null;
  if (direct !== null) return direct;
  if (Array.isArray(obj.tasks)) {
    const tasks = obj.tasks as unknown[];
    if (tasks.length > 0 && typeof tasks[0] === 'object' && tasks[0] !== null) {
      const first = tasks[0] as Record<string, unknown>;
      if (typeof first['option'] === 'string') return first['option'];
    }
  }
  return null;
}

type Row = Record<string, unknown>;

function tableExists(conn: DatabaseSync, name: string): boolean {
  const row = conn.prepare(
    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?"
  ).get(name);
  return row !== undefined;
}

function tableColumns(conn: DatabaseSync, name: string): Set<string> {
  const rows = conn.prepare(`PRAGMA table_info(${name})`).all() as Row[];
  return new Set(rows.map((r) => String(r.name)));
}

function num(v: unknown): number {
  return v === null || v === undefined ? 0 : Number(v);
}

function sessionHealth(item: SessionRow): string {
  if ((item.rewind_count || 0) > 0 || (item.compression_ineffective_count || 0) > 0) {
    return 'retry';
  }
  const calls = item.api_call_count || 0;
  const outTok = item.output_tokens || 0;
  if (calls >= 15 && outTok < calls * 80) return 'loop';
  if (calls >= 30) return 'heavy';
  return 'ok';
}

function querySessions(
  conn: DatabaseSync, limit?: number,
): (SessionRow & { started_at?: number | null })[] {
  const cols = tableColumns(conn, 'sessions');
  const base = [
    'id', 'source', 'model', 'display_name',
    'COALESCE(input_tokens, 0)', 'COALESCE(output_tokens, 0)',
    'COALESCE(estimated_cost_usd, 0)', 'started_at', 'ended_at',
  ];
  const optPresent = OPTIONAL_SESSION_COLS.filter((c) => cols.has(c));
  const selectSql = base.concat(optPresent).join(', ');
  let sql = `SELECT ${selectSql} FROM sessions ORDER BY started_at DESC`;
  const params: unknown[] = [];
  if (limit !== undefined && limit !== null) {
    sql += ' LIMIT ?';
    params.push(limit);
  }
  const rows = conn.prepare(sql).all(...(params as never[])) as Row[];
  const out: (SessionRow & { started_at?: number | null })[] = [];
  for (const row of rows) {
    const startedAt = (row.started_at as number | null) ?? null;
    const endedAt = (row.ended_at as number | null) ?? null;
    const extra: Record<string, unknown> = {};
    for (const c of optPresent) extra[c] = row[c];
    const cacheR = Math.trunc(num(extra['cache_read_tokens']));
    const inTok = num(row['COALESCE(input_tokens, 0)']);
    const denom = inTok + cacheR;
    const cacheHit = denom > 0 && cacheR > 0
      ? Math.round((cacheR / denom) * 1000) / 10
      : 0.0;
    let durSec: number | null = null;
    if (startedAt !== null) {
      const endTs = endedAt !== null ? endedAt : Date.now() / 1000;
      durSec = Math.max(0, Math.trunc(endTs - startedAt));
    }
    const item = {
      id: row.id as string,
      source: (row.source as string | null) ?? null,
      model: (row.model as string | null) ?? null,
      display_name: (row.display_name as string | null) ?? null,
      input_tokens: inTok,
      output_tokens: num(row['COALESCE(output_tokens, 0)']),
      total_tokens: inTok + num(row['COALESCE(output_tokens, 0)']),
      estimated_cost_usd: num(row['COALESCE(estimated_cost_usd, 0)']),
      started_at_iso: iso(startedAt),
      ended_at_iso: iso(endedAt),
      started_at_ts: startedAt,
      duration_sec: durSec,
      active: endedAt === null,
      started_at: startedAt,
      parent_session_id: (extra['parent_session_id'] as string | null) ?? null,
      title: (extra['title'] as string | null) ?? null,
      cwd: (extra['cwd'] as string | null) ?? null,
      git_branch: (extra['git_branch'] as string | null) ?? null,
      message_count: Math.trunc(num(extra['message_count'])),
      tool_call_count: Math.trunc(num(extra['tool_call_count'])),
      api_call_count: Math.trunc(num(extra['api_call_count'])),
      cache_read_tokens: cacheR,
      cache_write_tokens: Math.trunc(num(extra['cache_write_tokens'])),
      reasoning_tokens: Math.trunc(num(extra['reasoning_tokens'])),
      cache_hit_pct: cacheHit,
      last_activity_at_iso: iso((extra['last_activity_at'] as number | null) ?? null),
      last_activity_description:
        (extra['last_activity_description'] as string | null) ?? null,
      rewind_count: Math.trunc(num(extra['rewind_count'])),
      compression_ineffective_count:
        Math.trunc(num(extra['compression_ineffective_count'])),
      end_reason: (extra['end_reason'] as string | null) ?? null,
      tool_names: (extra['tool_names'] as string | null) ?? null,
      health: 'ok', // assigned below once the object exists
    } as SessionRow & { started_at?: number | null };
    item.health = sessionHealth(item);
    out.push(item);
  }
  return out;
}

function isBusyError(e: unknown): boolean {
  const err = e as { code?: string; message?: string; name?: string };
  const msg = String(err?.message || '');
  return /locked|busy/i.test(msg) ||
    err?.name === 'SqliteError' ||
    err?.code === 'SQLITE_BUSY' || err?.code === 'SQLITE_LOCKED';
}

function valueError(msg: string): Error {
  const e = new Error(msg);
  e.name = 'ValueError';
  return e;
}

export class UsageDB {
  path: string;

  constructor(path: string) {
    this.path = expanduser(path);
  }

  connect(): DatabaseSync {
    // file: URI with mode=ro; percent-encode everything except '/'
    // (Python: quote(path, safe='/')).
    const enc = this.path.split('/').map(encodeURIComponent).join('/');
    const conn = new DatabaseSync(`file:${enc}?mode=ro`);
    conn.exec(`PRAGMA busy_timeout = ${BUSY_TIMEOUT_MS}`);
    return conn;
  }

  private read<T>(fn: (conn: DatabaseSync) => T): T {
    for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt++) {
      let conn: DatabaseSync;
      try {
        conn = this.connect();
      } catch (e) {
        // Connection-level failure (locked/busy) — retry; else propagate.
        if (!isBusyError(e) || attempt === MAX_ATTEMPTS - 1) throw e;
        const ms = BACKOFF_MS[attempt];
        const start = Date.now();
        while (Date.now() - start < ms) { /* synchronous backoff */ }
        continue;
      }
      try {
        return fn(conn);
      } catch (e) {
        if (!isBusyError(e) || attempt === MAX_ATTEMPTS - 1) throw e;
        const ms = BACKOFF_MS[attempt];
        const start = Date.now();
        while (Date.now() - start < ms) { /* synchronous backoff */ }
      } finally {
        conn.close();
      }
    }
    throw new Error('unreachable: retry loop exhausted');
  }

  // -- public read methods ------------------------------------------------

  summary(): Summary {
    return this.read((conn) => {
      const row = conn.prepare(`
        SELECT
            COALESCE(SUM(input_tokens), 0) AS input_tokens,
            COALESCE(SUM(output_tokens), 0) AS output_tokens,
            COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
            COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,
            COALESCE(SUM(estimated_cost_usd), 0) AS estimated_cost_usd,
            COUNT(*) AS sessions,
            COUNT(*) FILTER (WHERE ended_at IS NULL) AS active_sessions
        FROM sessions
      `).get() as unknown as Row;
      const inputTokens = Number(row['input_tokens']);
      const outputTokens = Number(row['output_tokens']);
      const cacheRead = Number(row['cache_read_tokens']);
      const cacheWrite = Number(row['cache_write_tokens']);
      const cost = Number(row['estimated_cost_usd']);
      const sessions = Number(row['sessions']);
      const active = Number(row['active_sessions']);
      return {
        total_tokens: inputTokens + outputTokens,
        input_tokens: inputTokens,
        output_tokens: outputTokens,
        cache_read_tokens: cacheRead,
        cache_write_tokens: cacheWrite,
        sessions,
        active_sessions: active,
        estimated_cost_usd: cost,
      };
    });
  }

  perModel(): ModelRow[] {
    return this.read((conn) => {
      const rows = conn.prepare(`
        SELECT
            model,
            COUNT(DISTINCT session_id),
            COALESCE(SUM(api_call_count), 0),
            COALESCE(SUM(input_tokens), 0),
            COALESCE(SUM(output_tokens), 0),
            COALESCE(SUM(cache_read_tokens), 0),
            COALESCE(SUM(cache_write_tokens), 0),
            COALESCE(SUM(reasoning_tokens), 0),
            COALESCE(SUM(estimated_cost_usd), 0),
            MAX(last_seen)
        FROM session_model_usage
        GROUP BY model
      `).all() as Row[];
      const out: ModelRow[] = rows.map((r) => {
        const inputTokens = num(r['COALESCE(SUM(input_tokens), 0)']);
        const outputTokens = num(r['COALESCE(SUM(output_tokens), 0)']);
        return {
          model: (r['model'] as string | null) ?? null,
          sessions: num(r['COUNT(DISTINCT session_id)']),
          api_calls: num(r['COALESCE(SUM(api_call_count), 0)']),
          input_tokens: inputTokens,
          output_tokens: outputTokens,
          cache_read_tokens: num(r['COALESCE(SUM(cache_read_tokens), 0)']),
          cache_write_tokens: num(r['COALESCE(SUM(cache_write_tokens), 0)']),
          reasoning_tokens: num(r['COALESCE(SUM(reasoning_tokens), 0)']),
          total_tokens: inputTokens + outputTokens,
          estimated_cost_usd: num(r['COALESCE(SUM(estimated_cost_usd), 0)']),
          last_seen_iso: iso((r['MAX(last_seen)'] as number | null) ?? null),
        };
      });
      out.sort((a, b) => b.total_tokens - a.total_tokens);
      return out;
    });
  }

  private trendRows(cutoff: number): TrendRow[] {
    return this.read((conn) => {
      const rows = conn.prepare(`
        SELECT s.started_at AS started_at, m.model AS model,
               COALESCE(SUM(m.input_tokens + m.output_tokens), 0) AS total
        FROM sessions s
        JOIN session_model_usage m ON m.session_id = s.id
        GROUP BY s.id, m.model
      `).all() as Row[];
      const buckets = new Map<string, TrendRow>();
      for (const r of rows) {
        const startedAt = r['started_at'] as number | null;
        if (startedAt === null || startedAt < cutoff) continue;
        const day = localDateKey(startedAt);
        const model = (r['model'] as string | null) ?? null;
        const total = num(r['total']);
        const key = `${day}\u0000${model ?? ''}`;
        const existing = buckets.get(key);
        if (existing) existing.total_tokens += total;
        else buckets.set(key, { date: day, model, total_tokens: total });
      }
      // Python sorted() on (day, model) tuples — string sort, None-first.
      return [...buckets.values()].sort((a, b) => {
        if (a.date !== b.date) return a.date < b.date ? -1 : 1;
        const am = a.model ?? '', bm = b.model ?? '';
        return am < bm ? -1 : am > bm ? 1 : 0;
      });
    });
  }

  trend(days = 14): TrendRow[] {
    return this.trendRows(Date.now() / 1000 - days * 86400.0);
  }

  recentSessions(limit = 50): SessionRow[] {
    return this.read((conn) => {
      const rows = querySessions(conn, limit);
      for (const r of rows) delete r.started_at;
      return rows;
    });
  }

  calendar(months = 6): TrendRow[] {
    return this.trendRows(Date.now() / 1000 - months * 30.4375 * 86400.0);
  }

  day(dateIso: string): DayPayload {
    // Strict 'YYYY-MM-DD' with round-trip check (Python strptime parity).
    if (typeof dateIso !== 'string') throw valueError(`invalid date: ${JSON.stringify(dateIso)}`);
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateIso);
    if (!m) throw valueError(`invalid date: ${JSON.stringify(dateIso)}`);
    const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
    if (mo < 1 || mo > 12 || d < 1 || d > 31) throw valueError(`invalid date: ${JSON.stringify(dateIso)}`);
    const dt = new Date(y, mo - 1, d);
    if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) {
      throw valueError(`invalid date: ${JSON.stringify(dateIso)}`);
    }
    // Rebuild the canonical key and compare (rejects 2026-13-45 style).
    const canonical = `${String(y).padStart(4, '0')}-${String(mo).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
    if (canonical !== dateIso) throw valueError(`invalid date: ${JSON.stringify(dateIso)}`);

    return this.read((conn) => {
      const allSess = querySessions(conn);
      const sessions: SessionRow[] = [];
      for (const s of allSess) {
        const ts = s.started_at ?? null;
        delete s.started_at;
        if (ts === null) continue;
        if (localDateKey(ts) !== dateIso) continue;
        sessions.push(s);
      }

      const muRows = conn.prepare(`
        SELECT s.started_at AS started_at, m.model AS model, m.session_id AS session_id,
               COALESCE(m.api_call_count, 0) AS api_calls, COALESCE(m.input_tokens, 0) AS input_tokens,
               COALESCE(m.output_tokens, 0) AS output_tokens, COALESCE(m.cache_read_tokens, 0) AS cache_read_tokens,
               COALESCE(m.cache_write_tokens, 0) AS cache_write_tokens, COALESCE(m.reasoning_tokens, 0) AS reasoning_tokens,
               COALESCE(m.estimated_cost_usd, 0) AS estimated_cost_usd, m.last_seen AS last_seen
        FROM sessions s
        JOIN session_model_usage m ON m.session_id = s.id
      `).all() as Row[];

      interface Agg {
        model: string | null;
        sessions: Set<string>;
        api_calls: number;
        input_tokens: number;
        output_tokens: number;
        cache_read_tokens: number;
        cache_write_tokens: number;
        reasoning_tokens: number;
        estimated_cost_usd: number;
        last_seen: number | null;
      }
      const agg = new Map<string, Agg>();
      for (const r of muRows) {
        const startedAt = r['started_at'] as number | null;
        if (startedAt === null) continue;
        if (localDateKey(startedAt) !== dateIso) continue;
        const model = (r['model'] as string | null) ?? null;
        const key = model ?? '\u0000null';
        let a = agg.get(key);
        if (!a) {
          a = {
            model, sessions: new Set(), api_calls: 0,
            input_tokens: 0, output_tokens: 0,
            cache_read_tokens: 0, cache_write_tokens: 0,
            reasoning_tokens: 0, estimated_cost_usd: 0.0,
            last_seen: null,
          };
          agg.set(key, a);
        }
        const sid = r['session_id'] as string;
        a.sessions.add(sid);
        a.api_calls += num(r['api_calls']);
        a.input_tokens += num(r['input_tokens']);
        a.output_tokens += num(r['output_tokens']);
        a.cache_read_tokens += num(r['cache_read_tokens']);
        a.cache_write_tokens += num(r['cache_write_tokens']);
        a.reasoning_tokens += num(r['reasoning_tokens']);
        a.estimated_cost_usd += num(r['estimated_cost_usd']);
        const lastSeen = r['last_seen'] as number | null;
        if (lastSeen !== null && (a.last_seen === null || lastSeen > a.last_seen)) {
          a.last_seen = lastSeen;
        }
      }

      const models: ModelRow[] = [...agg.values()].map((a) => ({
        model: a.model,
        sessions: a.sessions.size,
        api_calls: a.api_calls,
        input_tokens: a.input_tokens,
        output_tokens: a.output_tokens,
        cache_read_tokens: a.cache_read_tokens,
        cache_write_tokens: a.cache_write_tokens,
        reasoning_tokens: a.reasoning_tokens,
        total_tokens: a.input_tokens + a.output_tokens,
        estimated_cost_usd: a.estimated_cost_usd,
        last_seen_iso: iso(a.last_seen),
      }));
      models.sort((x, y) => y.total_tokens - x.total_tokens);
      return { models, sessions };
    });
  }

  observability(days = 14): ObservabilityPayload {
    const cutoff = Date.now() / 1000 - days * 86400.0;

    return this.read((conn) => {
      const sessions = querySessions(conn, 300);
      const recent = sessions.filter((s) => (s.started_at ?? 0) >= cutoff);
      for (const s of recent) delete s.started_at;

      const alerts = recent
        .filter((s) => s.health !== 'ok')
        .slice(0, 10)
        .map((s) => ({
          id: s.id,
          model: s.model,
          source: s.source,
          health: s.health,
          api_call_count: s.api_call_count,
          tool_call_count: s.tool_call_count,
          rewind_count: s.rewind_count,
          compression_ineffective_count: s.compression_ineffective_count,
          total_tokens: s.total_tokens,
        }));

      const toolCounts = new Map<string, number>();
      const fileCounts = new Map<string, number>();

      if (tableExists(conn, 'messages')) {
        const msgCols = tableColumns(conn, 'messages');
        if (msgCols.has('tool_name') && msgCols.has('timestamp')) {
          const rows = conn.prepare(
            'SELECT tool_name FROM messages WHERE tool_name IS NOT NULL AND timestamp >= ?',
          ).all(cutoff as never) as Row[];
          for (const r of rows) {
            const tname = String(r['tool_name']);
            toolCounts.set(tname, (toolCounts.get(tname) || 0) + 1);
          }
        }
        if (msgCols.has('tool_calls') && msgCols.has('timestamp')) {
          const rows = conn.prepare(
            'SELECT tool_calls FROM messages WHERE tool_calls IS NOT NULL AND timestamp >= ? ORDER BY id DESC LIMIT 1500',
          ).all(cutoff) as Row[];
          for (const r of rows) {
            const tcRaw = r['tool_calls'];
            if (tcRaw === null || tcRaw === undefined || tcRaw === '') continue;
            FILE_PATH_RE.lastIndex = 0;
            let match: RegExpExecArray | null;
            while ((match = FILE_PATH_RE.exec(String(tcRaw))) !== null) {
              const p = match[0];
              if (p.length < 120 && !p.startsWith('//')) {
                fileCounts.set(p, (fileCounts.get(p) || 0) + 1);
              }
            }
          }
        }
      }

      const topTools = [...toolCounts.entries()]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 12)
        .map(([k, v]) => ({ tool: k, calls: v }));
      const hotspotFiles = [...fileCounts.entries()]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 10)
        .map(([k, v]) => ({ path: k, touches: v }));

      const totIn = recent.reduce((acc, s) => acc + s.input_tokens, 0);
      const totCr = recent.reduce((acc, s) => acc + s.cache_read_tokens, 0);
      const totReason = recent.reduce((acc, s) => acc + s.reasoning_tokens, 0);
      const totOut = recent.reduce((acc, s) => acc + s.output_tokens, 0);
      const cachePct = (totIn + totCr) > 0
        ? Math.round((totCr / (totIn + totCr)) * 1000) / 10
        : 0.0;

      return {
        top_tools: topTools,
        hotspot_files: hotspotFiles,
        alerts,
        cache_hit_pct: cachePct,
        reasoning_tokens: totReason,
        output_tokens: totOut,
      };
    });
  }

  sessionDetail(sessionId: string): SessionDetail | null {
    return this.read((conn) => {
      const allSess = querySessions(conn);
      let target: SessionRow | null = null;
      const children: SessionRow[] = [];
      for (const s of allSess) {
        delete s.started_at;
        if (s.id === sessionId) target = s;
        else if (s.parent_session_id === sessionId) children.push(s);
      }
      if (target === null) return null;

      const turns: SessionDetail['turns'] = [];
      if (tableExists(conn, 'messages')) {
        const msgCols = tableColumns(conn, 'messages');
        const want = ['id', 'role', 'timestamp', 'token_count', 'tool_name',
          'tool_calls', 'finish_reason', 'compacted', 'reasoning', 'content']
          .filter((c) => msgCols.has(c));
        if (want.length > 0) {
          const sql = `SELECT ${want.join(', ')} FROM messages WHERE session_id = ? ORDER BY id ASC LIMIT 150`;
          const rows = conn.prepare(sql).all(sessionId) as Row[];
          for (const row of rows) {
            const m: Record<string, unknown> = {};
            for (const c of want) m[c] = row[c];
            const toolsInvoked: string[] = [];
            const tcRaw = m['tool_calls'];
            if (tcRaw) {
              try {
                const parsed = JSON.parse(String(tcRaw));
                if (Array.isArray(parsed)) {
                  for (const tc of parsed) {
                    const fn = (tc?.function?.name as string) || (tc?.name as string);
                    if (fn) toolsInvoked.push(fn);
                  }
                }
              } catch {
                // parity: swallow parse errors
              }
            }
            const contentStr = String(m['content'] ?? '').trim();
            turns.push({
              id: (m['id'] as number | null) ?? null,
              role: (m['role'] as string) || 'unknown',
              timestamp_iso: iso((m['timestamp'] as number | null) ?? null),
              token_count: Math.trunc(num(m['token_count'])),
              tool_name: (m['tool_name'] as string | null) ?? null,
              tools: toolsInvoked,
              finish_reason: (m['finish_reason'] as string | null) ?? null,
              compacted: Boolean(m['compacted']),
              has_reasoning: Boolean(m['reasoning']),
              preview: contentStr.slice(0, 160) + (contentStr.length > 160 ? '…' : ''),
            });
          }
        }
      }

      return { session: target, children, turns };
    });
  }

  orchestration(): OrchestrationPayload {
    return this.read((conn) => {
      const allSess = querySessions(conn);
      const byId = new Map<string, SessionRow & { started_at?: number | null }>();
      for (const s of allSess) byId.set(s.id, s);

      // A session is a root if it has no parent or its parent is absent.
      const roots = allSess.filter(
        (s) => !s.parent_session_id || !byId.has(s.parent_session_id),
      );
      // 'active' is computed as ended_at === null by querySessions().
      const liveRoots = roots.filter((s) => s.active);
      const liveRootCount = liveRoots.length;
      const byStartDesc = (a: { started_at?: number | null },
        b: { started_at?: number | null }) => (b.started_at ?? 0) - (a.started_at ?? 0);

      let root: (SessionRow & { started_at?: number | null }) | null = null;
      let live = false;
      if (liveRoots.length > 0) {
        root = [...liveRoots].sort(byStartDesc)[0];
        live = true;
      } else if (roots.length > 0) {
        root = [...roots].sort(byStartDesc)[0];
      }

      const children: (SessionRow & { started_at?: number | null })[] = [];
      if (root !== null) {
        for (const s of allSess) {
          if (s.parent_session_id === root.id) children.push(s);
        }
        children.sort((a, b) => (a.started_at ?? 0) - (b.started_at ?? 0));
      }

      const dispatches: OrchestrationDispatch[] = [];
      if (root !== null && tableExists(conn, 'async_delegations')) {
        const rows = conn.prepare(`
          SELECT delegation_id, state, dispatched_at, completed_at, task_json
          FROM async_delegations
          WHERE parent_session_id = ? OR origin_session_id = ? OR origin_session = ?
          ORDER BY dispatched_at DESC LIMIT 50
        `).all(root.id, root.id, root.id) as Row[];

        // Candidate children: 'Subagent:' titled, sorted by start ascending.
        interface ChildCand { id: string; started_at_ts: number; claimed: boolean }
        const childCands: ChildCand[] = children
          .filter((c) => c.title !== null && c.title.startsWith('Subagent:'))
          .map((c) => ({ id: c.id, started_at_ts: c.started_at ?? 0, claimed: false }));
        childCands.sort((a, b) => a.started_at_ts - b.started_at_ts);

        for (const row of rows) {
          let parsed: unknown = null;
          const rawTask = row['task_json'];
          if (rawTask !== null && rawTask !== undefined) {
            try {
              parsed = JSON.parse(String(rawTask));
            } catch {
              // parity: swallow garbage task_json
            }
          }

          // Greedy nearest-in-time unclaimed child, 1s tolerance window.
          let childMatch: string | null = null;
          const dispatchedAt = (row['dispatched_at'] as number | null) ?? null;
          if (dispatchedAt !== null) {
            const cutoff = dispatchedAt - 1;
            for (const c of childCands) {
              if (!c.claimed && c.started_at_ts >= cutoff) {
                childMatch = c.id;
                c.claimed = true;
                break;
              }
            }
          }

          dispatches.push({
            delegation_id: String(row['delegation_id']),
            state: String(row['state']),
            dispatched_at_ts: dispatchedAt,
            dispatched_at_iso: iso(dispatchedAt),
            completed_at_ts: (row['completed_at'] as number | null) ?? null,
            task_label: taskLabel(parsed),
            task_route: taskRoute(parsed),
            child_session_id: childMatch,
          });
        }
      }

      if (root !== null) delete root.started_at;
      for (const c of children) delete c.started_at;

      return {
        root,
        children,
        live,
        live_root_count: liveRootCount,
        dispatches,
        generated_at: nowStampLocal(),
      };
    });
  }
}
