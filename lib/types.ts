// Wire-format types for the dashboard API — parity with usage_db.py output.

export interface Summary {
  total_tokens: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  sessions: number;
  active_sessions: number;
  estimated_cost_usd: number;
}

export interface ModelRow {
  model: string | null;
  sessions: number;
  api_calls: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  last_seen_iso: string | null;
}

export interface TrendRow {
  date: string;
  model: string | null;
  total_tokens: number;
}

export interface SessionRow {
  id: string;
  source: string | null;
  model: string | null;
  display_name: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  started_at_iso: string | null;
  ended_at_iso: string | null;
  started_at_ts: number | null;
  duration_sec: number | null;
  active: boolean;
  // Internal field: present on raw _querySessions output, popped by
  // public methods before returning (Python parity).
  started_at?: number | null;
  parent_session_id: string | null;
  title: string | null;
  cwd: string | null;
  git_branch: string | null;
  message_count: number;
  tool_call_count: number;
  api_call_count: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  reasoning_tokens: number;
  cache_hit_pct: number;
  last_activity_at_iso: string | null;
  last_activity_description: string | null;
  rewind_count: number;
  compression_ineffective_count: number;
  end_reason: string | null;
  tool_names: string | null;
  health: string;
}

export interface StatsPayload {
  summary: Summary;
  models: ModelRow[];
  trend: TrendRow[];
  sessions: SessionRow[];
  generated_at: string;
  degraded?: boolean;
}

export interface DayPayload {
  models: ModelRow[];
  sessions: SessionRow[];
  degraded?: boolean;
}

export interface CalendarPayload {
  calendar: TrendRow[];
  degraded?: boolean;
}

export interface ObservabilityAlert {
  id: string;
  model: string | null;
  source: string | null;
  health: string;
  api_call_count: number;
  tool_call_count: number;
  rewind_count: number;
  compression_ineffective_count: number;
  total_tokens: number;
}

export interface ObservabilityPayload {
  top_tools: { tool: string; calls: number }[];
  hotspot_files: { path: string; touches: number }[];
  alerts: ObservabilityAlert[];
  cache_hit_pct: number;
  reasoning_tokens: number;
  output_tokens: number;
}

export interface Turn {
  id: number | null;
  role: string;
  timestamp_iso: string | null;
  token_count: number;
  tool_name: string | null;
  tools: string[];
  finish_reason: string | null;
  compacted: boolean;
  has_reasoning: boolean;
  preview: string;
}

export interface SessionDetail {
  session: SessionRow;
  children: SessionRow[];
  turns: Turn[];
}

export interface AntigravityBucket {
  name: string;
  window?: string;
  description?: string;
  remaining_fraction: number;
  reset_time?: string;
}

export interface AntigravityGroup {
  name: string;
  description?: string;
  buckets?: AntigravityBucket[];
}

export interface AntigravityPayload {
  available: boolean;
  groups?: AntigravityGroup[];
  fetched_at?: string;
  error?: string;
  stale?: boolean;
}

export interface OrchestrationDispatch {
  delegation_id: string;
  state: string;
  dispatched_at_ts: number | null;
  dispatched_at_iso: string | null;
  completed_at_ts: number | null;
  task_label: string | null;
  task_route: string | null;
  child_session_id: string | null;
}

export interface OrchestrationPayload {
  root: SessionRow | null;
  children: SessionRow[];
  live: boolean;
  live_root_count: number;
  dispatches: OrchestrationDispatch[];
  generated_at: string;
  degraded?: boolean;
}
