// Read-only loader and merge helpers for LiteLLM MCP subagent telemetry
// written to ~/.litellm-subagents/events.jsonl (or LITELLM_TELEMETRY_PATH).
// Never throws on missing or malformed files so Hermes stats stay unaffected.

import { readFileSync } from 'node:fs';
import { expandUser } from './http.ts';
import type {
  DayPayload,
  ModelRow,
  OrchestrationDispatch,
  OrchestrationPayload,
  SessionDetail,
  SessionRow,
  Summary,
  TrendRow,
} from './types.ts';

export const DEFAULT_LITELLM_TELEMETRY = '~/.litellm-subagents/events.jsonl';

export interface LiteLLMEvent {
  id: string;
  role: string;
  model: string;
  source: string;
  task_preview: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  started_at_ts: number;
  ended_at_ts: number | null;
  duration_ms: number;
  status: 'done' | 'error' | 'running';
  error: string | null;
  parent_session_id: string;
}

export function litellmPathFromEnv(): string {
  return expandUser(process.env.LITELLM_TELEMETRY_PATH || DEFAULT_LITELLM_TELEMETRY);
}

function iso(ts: number | null | undefined): string | null {
  if (ts === null || ts === undefined || !Number.isFinite(ts)) return null;
  const d = new Date(ts * 1000);
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
    `${p(d.getHours())}:${p(d.getMinutes())}`;
}

function localDateKey(ts: number): string {
  const d = new Date(ts * 1000);
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function num(v: unknown): number {
  const n = Number(v);
  return Number.isFinite(n) && n >= 0 ? n : 0;
}

export function readLiteLLMEvents(filePath: string = litellmPathFromEnv()): LiteLLMEvent[] {
  let raw: string;
  try {
    raw = readFileSync(filePath, 'utf8');
  } catch {
    return [];
  }
  const events: LiteLLMEvent[] = [];
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const obj = JSON.parse(trimmed) as Record<string, unknown>;
      const id = typeof obj.id === 'string' && obj.id ? obj.id : null;
      const role = typeof obj.role === 'string' && obj.role ? obj.role : 'subagent';
      const model = typeof obj.model === 'string' && obj.model ? obj.model : 'litellm';
      const started = Number(obj.started_at_ts);
      if (!id || !Number.isFinite(started)) continue;
      const endedRaw = obj.ended_at_ts;
      const ended = endedRaw !== null && endedRaw !== undefined && Number.isFinite(Number(endedRaw))
        ? Number(endedRaw)
        : null;
      const inputTokens = Math.trunc(num(obj.input_tokens));
      const outputTokens = Math.trunc(num(obj.output_tokens));
      const statusRaw = obj.status;
      const status: LiteLLMEvent['status'] =
        statusRaw === 'error' ? 'error' : statusRaw === 'running' ? 'running' : 'done';
      const parentId =
        typeof obj.parent_session_id === 'string' && obj.parent_session_id
          ? obj.parent_session_id
          : `antigravity-${localDateKey(started)}`;
      events.push({
        id,
        role,
        model,
        source: typeof obj.source === 'string' && obj.source ? obj.source : 'litellm-mcp',
        task_preview: typeof obj.task_preview === 'string' ? obj.task_preview : '',
        input_tokens: inputTokens,
        output_tokens: outputTokens,
        total_tokens: inputTokens + outputTokens,
        started_at_ts: started,
        ended_at_ts: ended,
        duration_ms: Math.trunc(num(obj.duration_ms)),
        status,
        error: typeof obj.error === 'string' ? obj.error : null,
        parent_session_id: parentId,
      });
    } catch {
      // Skip malformed lines without failing the whole dashboard.
    }
  }
  events.sort((a, b) => b.started_at_ts - a.started_at_ts);
  return events;
}

function eventToSession(e: LiteLLMEvent): SessionRow {
  const durSec = e.ended_at_ts !== null
    ? Math.max(0, Math.trunc(e.ended_at_ts - e.started_at_ts))
    : Math.max(0, Math.trunc(e.duration_ms / 1000));
  const title = `Subagent: ${e.role}${e.task_preview ? ` — ${e.task_preview.slice(0, 60)}` : ''}`;
  return {
    id: e.id,
    source: e.source,
    model: e.model,
    display_name: `LiteLLM ${e.role}`,
    input_tokens: e.input_tokens,
    output_tokens: e.output_tokens,
    total_tokens: e.total_tokens,
    estimated_cost_usd: 0,
    started_at_iso: iso(e.started_at_ts),
    ended_at_iso: iso(e.ended_at_ts),
    started_at_ts: e.started_at_ts,
    duration_sec: durSec,
    active: e.status === 'running',
    parent_session_id: e.parent_session_id,
    title,
    cwd: null,
    git_branch: null,
    message_count: 2,
    tool_call_count: 1,
    api_call_count: 1,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    reasoning_tokens: 0,
    cache_hit_pct: 0,
    last_activity_at_iso: iso(e.ended_at_ts ?? e.started_at_ts),
    last_activity_description: e.error ? `Error: ${e.error}` : (e.task_preview || `Ran ${e.role}`),
    rewind_count: e.status === 'error' ? 1 : 0,
    compression_ineffective_count: 0,
    end_reason: e.status === 'error' ? 'error' : 'completed',
    tool_names: `litellm:${e.role}`,
    health: e.status === 'error' ? 'retry' : 'ok',
  };
}

function buildParentSession(parentId: string, children: LiteLLMEvent[]): SessionRow {
  const ordered = [...children].sort((a, b) => a.started_at_ts - b.started_at_ts);
  const firstStart = ordered[0].started_at_ts;
  const lastEnd = ordered.reduce(
    (max, c) => Math.max(max, c.ended_at_ts ?? c.started_at_ts),
    firstStart,
  );
  const inTok = children.reduce((sum, c) => sum + c.input_tokens, 0);
  const outTok = children.reduce((sum, c) => sum + c.output_tokens, 0);
  const hasRunning = children.some((c) => c.status === 'running');
  const hasError = children.some((c) => c.status === 'error');
  const roles = [...new Set(children.map((c) => c.role))].join(', ');
  const orchestratorModel =
    process.env.ANTIGRAVITY_ORCHESTRATOR_MODEL || 'antigravity-orchestrator';
  return {
    id: parentId,
    source: 'antigravity',
    model: orchestratorModel,
    display_name: 'Antigravity Orchestrator',
    input_tokens: inTok,
    output_tokens: outTok,
    total_tokens: inTok + outTok,
    estimated_cost_usd: 0,
    started_at_iso: iso(firstStart),
    ended_at_iso: hasRunning ? null : iso(lastEnd),
    started_at_ts: firstStart,
    duration_sec: Math.max(0, Math.trunc(lastEnd - firstStart)),
    active: hasRunning,
    parent_session_id: null,
    title: `LiteLLM Orchestration (${children.length} ${children.length === 1 ? 'run' : 'runs'}: ${roles})`,
    cwd: null,
    git_branch: null,
    message_count: children.length * 2,
    tool_call_count: children.length,
    api_call_count: children.length,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    reasoning_tokens: 0,
    cache_hit_pct: 0,
    last_activity_at_iso: iso(lastEnd),
    last_activity_description: `Dispatched ${children.length} LiteLLM subagent ${children.length === 1 ? 'call' : 'calls'} (${roles})`,
    rewind_count: hasError ? 1 : 0,
    compression_ineffective_count: 0,
    end_reason: hasRunning ? null : 'completed',
    tool_names: [...new Set(children.map((c) => `litellm:${c.role}`))].join(', '),
    health: hasError ? 'retry' : 'ok',
  };
}

export function mergeSummary(base: Summary, events: LiteLLMEvent[]): Summary {
  if (events.length === 0) return base;
  const inTok = events.reduce((sum, e) => sum + e.input_tokens, 0);
  const outTok = events.reduce((sum, e) => sum + e.output_tokens, 0);
  const active = events.filter((e) => e.status === 'running').length;
  return {
    ...base,
    input_tokens: base.input_tokens + inTok,
    output_tokens: base.output_tokens + outTok,
    total_tokens: base.total_tokens + inTok + outTok,
    sessions: base.sessions + events.length,
    active_sessions: base.active_sessions + active,
  };
}

export function mergeModels(base: ModelRow[], events: LiteLLMEvent[]): ModelRow[] {
  if (events.length === 0) return base;
  const byModel = new Map<string, ModelRow>();
  for (const row of base) {
    byModel.set(row.model ?? '\u0000null', { ...row });
  }
  for (const e of events) {
    const key = e.model;
    const seen = iso(e.ended_at_ts ?? e.started_at_ts);
    const existing = byModel.get(key);
    if (existing) {
      existing.sessions += 1;
      existing.api_calls += 1;
      existing.input_tokens += e.input_tokens;
      existing.output_tokens += e.output_tokens;
      existing.total_tokens += e.total_tokens;
      if (seen && (!existing.last_seen_iso || seen > existing.last_seen_iso)) {
        existing.last_seen_iso = seen;
      }
    } else {
      byModel.set(key, {
        model: e.model,
        sessions: 1,
        api_calls: 1,
        input_tokens: e.input_tokens,
        output_tokens: e.output_tokens,
        cache_read_tokens: 0,
        cache_write_tokens: 0,
        reasoning_tokens: 0,
        total_tokens: e.total_tokens,
        estimated_cost_usd: 0,
        last_seen_iso: seen,
      });
    }
  }
  return [...byModel.values()].sort((a, b) => b.total_tokens - a.total_tokens);
}

export function mergeTrend(base: TrendRow[], events: LiteLLMEvent[], cutoffTs: number): TrendRow[] {
  if (events.length === 0) return base;
  const buckets = new Map<string, TrendRow>();
  for (const row of base) {
    const key = `${row.date}\u0000${row.model ?? ''}`;
    buckets.set(key, { ...row });
  }
  for (const e of events) {
    if (e.started_at_ts < cutoffTs) continue;
    const date = localDateKey(e.started_at_ts);
    const key = `${date}\u0000${e.model}`;
    const existing = buckets.get(key);
    if (existing) existing.total_tokens += e.total_tokens;
    else buckets.set(key, { date, model: e.model, total_tokens: e.total_tokens });
  }
  return [...buckets.values()].sort((a, b) => {
    if (a.date !== b.date) return a.date < b.date ? -1 : 1;
    const am = a.model ?? '', bm = b.model ?? '';
    return am < bm ? -1 : am > bm ? 1 : 0;
  });
}

export function mergeSessions(base: SessionRow[], events: LiteLLMEvent[], limit: number): SessionRow[] {
  if (events.length === 0) return base;
  const combined = [...base, ...events.map(eventToSession)];
  combined.sort((a, b) => (b.started_at_ts ?? 0) - (a.started_at_ts ?? 0));
  return combined.slice(0, limit);
}

export function mergeDay(base: DayPayload, dateIso: string, events: LiteLLMEvent[]): DayPayload {
  const dayEvents = events.filter((e) => localDateKey(e.started_at_ts) === dateIso);
  if (dayEvents.length === 0) return base;
  const sessions = [...base.sessions, ...dayEvents.map(eventToSession)];
  sessions.sort((a, b) => (b.started_at_ts ?? 0) - (a.started_at_ts ?? 0));
  return {
    ...base,
    models: mergeModels(base.models, dayEvents),
    sessions,
  };
}

export function mergeOrchestration(
  base: OrchestrationPayload,
  events: LiteLLMEvent[],
): OrchestrationPayload {
  if (events.length === 0) return base;

  const groups = new Map<string, LiteLLMEvent[]>();
  for (const e of events) {
    const arr = groups.get(e.parent_session_id) || [];
    arr.push(e);
    groups.set(e.parent_session_id, arr);
  }

  let bestParentId: string | null = null;
  let bestLastTs = -1;
  for (const [parentId, items] of groups.entries()) {
    const lastTs = items.reduce((m, x) => Math.max(m, x.ended_at_ts ?? x.started_at_ts), 0);
    if (lastTs > bestLastTs) {
      bestLastTs = lastTs;
      bestParentId = parentId;
    }
  }
  if (!bestParentId) return base;

  const groupEvents = [...(groups.get(bestParentId) || [])].sort(
    (a, b) => a.started_at_ts - b.started_at_ts,
  );
  const root = buildParentSession(bestParentId, groupEvents);

  const baseRootTs = base.root?.started_at_ts ?? 0;
  const baseHasChildren = (base.children?.length ?? 0) > 0;
  // Prefer a live Hermes root only when it is actually orchestrating children
  // (and Antigravity is not currently running) or when it is newer than LiteLLM events.
  if (base.live && base.root && !root.active && (baseHasChildren || baseRootTs > bestLastTs)) {
    return base;
  }
  if (!base.live && base.root && baseRootTs > bestLastTs) {
    return base;
  }
  const children = groupEvents.map(eventToSession);
  const dispatches: OrchestrationDispatch[] = [...groupEvents]
    .sort((a, b) => b.started_at_ts - a.started_at_ts)
    .map((e) => ({
      delegation_id: e.id,
      state: e.status === 'error' ? 'failed' : e.status === 'running' ? 'running' : 'completed',
      dispatched_at_ts: e.started_at_ts,
      dispatched_at_iso: iso(e.started_at_ts),
      completed_at_ts: e.ended_at_ts,
      task_label: `${e.role}: ${e.task_preview || e.model}`,
      task_route: e.model,
      child_session_id: e.id,
    }));

  return {
    root,
    children,
    live: root.active,
    live_root_count: base.live_root_count + (root.active ? 1 : 0),
    dispatches,
    generated_at: base.generated_at,
  };
}

export function getLiteLLMSessionDetail(
  sessionId: string,
  events: LiteLLMEvent[] = readLiteLLMEvents(),
): SessionDetail | null {
  if (events.length === 0) return null;

  const child = events.find((e) => e.id === sessionId);
  if (child) {
    return {
      session: eventToSession(child),
      children: [],
      turns: [
        {
          id: 1,
          role: 'user',
          timestamp_iso: iso(child.started_at_ts),
          token_count: child.input_tokens,
          tool_name: `litellm:${child.role}`,
          tools: [`litellm:${child.role}`],
          finish_reason: null,
          compacted: false,
          has_reasoning: false,
          preview: child.task_preview || `Task dispatched to ${child.role}`,
        },
        {
          id: 2,
          role: 'assistant',
          timestamp_iso: iso(child.ended_at_ts ?? child.started_at_ts),
          token_count: child.output_tokens,
          tool_name: null,
          tools: [],
          finish_reason: child.status === 'error' ? 'error' : 'stop',
          compacted: false,
          has_reasoning: false,
          preview: child.error
            ? `Error: ${child.error}`
            : `Completed in ${child.duration_ms}ms (${child.input_tokens} in / ${child.output_tokens} out)`,
        },
      ],
    };
  }

  const group = events.filter((e) => e.parent_session_id === sessionId);
  if (group.length > 0) {
    const ordered = [...group].sort((a, b) => a.started_at_ts - b.started_at_ts);
    return {
      session: buildParentSession(sessionId, ordered),
      children: ordered.map(eventToSession),
      turns: ordered.map((e, idx) => ({
        id: idx + 1,
        role: 'tool',
        timestamp_iso: iso(e.started_at_ts),
        token_count: e.total_tokens,
        tool_name: `litellm:${e.role}`,
        tools: [`litellm:${e.role}`],
        finish_reason: e.status === 'error' ? 'error' : 'stop',
        compacted: false,
        has_reasoning: false,
        preview: `${e.role} (${e.model}): ${e.task_preview || 'LiteLLM subagent run'}`,
      })),
    };
  }

  return null;
}
