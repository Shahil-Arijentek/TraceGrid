import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  getLiteLLMSessionDetail,
  mergeDay,
  mergeModels,
  mergeOrchestration,
  mergeSessions,
  mergeSummary,
  mergeTrend,
  readLiteLLMEvents,
} from '../lib/litellm-telemetry.ts';
import type { OrchestrationPayload, Summary } from '../lib/types.ts';

describe('litellm-telemetry', () => {
  it('returns empty list when file is missing', () => {
    const events = readLiteLLMEvents('/tmp/does-not-exist-litellm-events-99999.jsonl');
    assert.deepEqual(events, []);
  });

  it('parses valid lines and skips malformed ones', () => {
    const dir = mkdtempSync(join(tmpdir(), 'litellm-tel-'));
    try {
      const file = join(dir, 'events.jsonl');
      const nowTs = Date.now() / 1000;
      const ev1 = {
        id: 'litellm-1',
        role: 'coder',
        model: 'qwen4-35b-a3b',
        source: 'litellm-mcp',
        task_preview: 'Write palindrome function',
        input_tokens: 755,
        output_tokens: 732,
        total_tokens: 1487,
        started_at_ts: nowTs - 10,
        ended_at_ts: nowTs - 6,
        duration_ms: 4000,
        status: 'done',
        error: null,
        parent_session_id: 'antigravity-2026-12-14',
      };
      writeFileSync(file, `${JSON.stringify(ev1)}\n{bad json\n\n`, 'utf8');

      const events = readLiteLLMEvents(file);
      assert.equal(events.length, 1);
      assert.equal(events[0].id, 'litellm-1');
      assert.equal(events[0].total_tokens, 1487);

      const baseSummary: Summary = {
        total_tokens: 1000,
        input_tokens: 800,
        output_tokens: 200,
        cache_read_tokens: 0,
        cache_write_tokens: 0,
        sessions: 2,
        active_sessions: 0,
        estimated_cost_usd: 0,
      };
      const mergedSummary = mergeSummary(baseSummary, events);
      assert.equal(mergedSummary.input_tokens, 1555);
      assert.equal(mergedSummary.output_tokens, 932);
      assert.equal(mergedSummary.total_tokens, 2487);
      assert.equal(mergedSummary.sessions, 3);

      const mergedModels = mergeModels([], events);
      assert.equal(mergedModels.length, 1);
      assert.equal(mergedModels[0].model, 'qwen4-35b-a3b');
      assert.equal(mergedModels[0].api_calls, 1);

      const trend = mergeTrend([], events, nowTs - 86400);
      assert.equal(trend.length, 1);
      assert.equal(trend[0].total_tokens, 1487);

      const sessions = mergeSessions([], events, 10);
      assert.equal(sessions.length, 1);
      assert.equal(sessions[0].title, 'Subagent: coder — Write palindrome function');

      const dayKey = trend[0].date;
      const day = mergeDay({ models: [], sessions: [] }, dayKey, events);
      assert.equal(day.sessions.length, 1);
      assert.equal(day.models.length, 1);

      const baseOrch: OrchestrationPayload = {
        root: null,
        children: [],
        live: false,
        live_root_count: 0,
        dispatches: [],
        generated_at: '2026-12-14 11:25:00',
      };
      const orch = mergeOrchestration(baseOrch, events);
      assert.equal(orch.root?.id, 'antigravity-2026-12-14');
      assert.equal(orch.children.length, 1);
      assert.equal(orch.dispatches.length, 1);
      assert.equal(orch.dispatches[0].state, 'completed');

      const childDetail = getLiteLLMSessionDetail('litellm-1', events);
      assert.equal(childDetail?.session.id, 'litellm-1');
      assert.equal(childDetail?.turns.length, 2);

      const parentDetail = getLiteLLMSessionDetail('antigravity-2026-12-14', events);
      assert.equal(parentDetail?.session.id, 'antigravity-2026-12-14');
      assert.equal(parentDetail?.children.length, 1);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });

  it('shows Antigravity orchestrator over an older solo live Hermes session', () => {
    const nowTs = Date.now() / 1000;
    const events = [
      {
        id: 'litellm-2',
        role: 'coder',
        model: 'qwen4-35b-a3b',
        source: 'litellm-mcp',
        task_preview: 'Build widget',
        input_tokens: 100,
        output_tokens: 200,
        total_tokens: 300,
        started_at_ts: nowTs - 60,
        ended_at_ts: nowTs - 10,
        duration_ms: 50000,
        status: 'done' as const,
        error: null,
        parent_session_id: 'antigravity-2026-12-17',
      },
    ];
    const soloLiveHermes: OrchestrationPayload = {
      root: {
        id: 'hermes-gui-1',
        source: 'gui',
        model: 'glm-5.4',
        display_name: null,
        input_tokens: 0,
        output_tokens: 0,
        total_tokens: 0,
        estimated_cost_usd: 0,
        started_at_iso: '2026-12-17 12:00',
        ended_at_iso: null,
        started_at_ts: nowTs - 3600,
        duration_sec: 3600,
        active: true,
        parent_session_id: null,
        title: null,
        cwd: null,
        git_branch: null,
        message_count: 0,
        tool_call_count: 0,
        api_call_count: 0,
        cache_read_tokens: 0,
        cache_write_tokens: 0,
        reasoning_tokens: 0,
        cache_hit_pct: 0,
        last_activity_at_iso: null,
        last_activity_description: null,
        rewind_count: 0,
        compression_ineffective_count: 0,
        end_reason: null,
        tool_names: null,
        health: 'ok',
      },
      children: [],
      live: true,
      live_root_count: 1,
      dispatches: [],
      generated_at: '2026-12-17 17:38:00',
    };

    const merged = mergeOrchestration(soloLiveHermes, events);
    assert.equal(merged.root?.id, 'antigravity-2026-12-17');
    assert.equal(merged.children.length, 1);

    // When Hermes is actively orchestrating its own children and Antigravity is idle, keep Hermes.
    const hermesWithChildren: OrchestrationPayload = {
      ...soloLiveHermes,
      children: [{ ...soloLiveHermes.root!, id: 'hermes-child-1', parent_session_id: 'hermes-gui-1' }],
    };
    assert.equal(mergeOrchestration(hermesWithChildren, events).root?.id, 'hermes-gui-1');

    // When Antigravity has a currently running subagent, show Antigravity.
    const runningEvents = [{ ...events[0], status: 'running' as const, ended_at_ts: null }];
    const runningMerged = mergeOrchestration(hermesWithChildren, runningEvents);
    assert.equal(runningMerged.root?.id, 'antigravity-2026-12-17');
    assert.equal(runningMerged.live, true);
  });
});
