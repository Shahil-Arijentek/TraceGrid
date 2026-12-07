// Task 4 tests — six API route handlers, ported from tests/test_dashboard.py.
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, unlinkSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { DatabaseSync } from 'node:sqlite';

import { GET as statsGET } from '../app/api/stats/route.ts';
import { GET as calendarGET } from '../app/api/calendar/route.ts';
import { GET as dayGET } from '../app/api/day/[date]/route.ts';
import { GET as observabilityGET } from '../app/api/observability/route.ts';
import { GET as sessionGET } from '../app/api/session/[id]/route.ts';
import { GET as agyGET } from '../app/api/antigravity/route.ts';
import { resetState, lastGood } from '../lib/state.ts';
import { resetAgyCache } from '../lib/agy.ts';
import { buildFixtureDb } from './fixtures.ts';

function makeDb(): string {
  const dir = mkdtempSync(join(tmpdir(), 'routes_'));
  const p = join(dir, 'state.db');
  buildFixtureDb(p);
  return p;
}

function req(path: string): Request {
  return new Request(`http://x${path}`);
}

// -- helpers for degraded tests --------------------------------------------

/** Break a table so reads throw inside queries (session_model_usage has no FK). */
function breakDb(dbPath: string) {
  const conn = new DatabaseSync(dbPath);
  conn.exec('DROP TABLE session_model_usage');
  conn.close();
}

// ---------------------------------------------------------------------------

describe('GET /api/stats', () => {
  test('200 with all keys, summary shape, models sorted, sessions active flag', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    const res = await statsGET(req('/api/stats'));
    assert.equal(res.status, 200);
    const payload = await res.json() as Record<string, unknown>;
    assert.deepEqual(
      Object.keys(payload).sort(),
      ['degraded', 'generated_at', 'models', 'sessions', 'summary', 'trend'],
    );
    assert.equal(payload.degraded, false);
    assert.match(String(payload.generated_at), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);

    const summary = payload.summary as Record<string, unknown>;
    for (const k of ['total_tokens', 'input_tokens', 'output_tokens',
      'cache_read_tokens', 'cache_write_tokens', 'sessions', 'active_sessions',
      'estimated_cost_usd']) {
      assert.ok(k in summary, `summary missing ${k}`);
    }
    assert.equal(summary.sessions, 3);
    assert.equal(summary.active_sessions, 1);

    const models = payload.models as { total_tokens: number }[];
    assert.ok(models.length >= 2);
    for (let i = 1; i < models.length; i++) {
      assert.ok(models[i - 1].total_tokens >= models[i].total_tokens, 'models sorted desc');
    }

    const trend = payload.trend as unknown[];
    assert.ok(Array.isArray(trend));
    const sessions = payload.sessions as { active: boolean }[];
    assert.equal(sessions.filter((s) => s.active).length, 1);
  });

  test('missing DB file -> 503 with expanded path in error', async () => {
    process.env.USAGE_DB = join(tmpdir(), 'does-not-exist-xyz', 'state.db');
    resetState();
    const res = await statsGET(req('/api/stats'));
    assert.equal(res.status, 503);
    const payload = await res.json() as { error: string };
    assert.ok(payload.error.startsWith('database file not found: '));
  });

  test('query error after retries with warm last-good -> 200 degraded', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    const ok = await statsGET(req('/api/stats'));
    assert.equal(ok.status, 200);
    breakDb(db);
    const res = await statsGET(req('/api/stats'));
    assert.equal(res.status, 200);
    const payload = await res.json() as { degraded: boolean; summary: unknown };
    assert.equal(payload.degraded, true);
    assert.ok(payload.summary); // last-good preserved
    // generated_at is fresh (same format) on degraded responses
  });

  test('query error without last-good -> 503', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    breakDb(db);
    const res = await statsGET(req('/api/stats'));
    assert.equal(res.status, 503);
    const payload = await res.json() as { error: string };
    assert.ok(typeof payload.error === 'string' && payload.error.length > 0);
  });

  test('missing DB 503 even after a good payload (Python parity: file check first)', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    await statsGET(req('/api/stats')); // warms last-good
    process.env.USAGE_DB = join(tmpdir(), 'gone-xyz', 'state.db');
    const res = await statsGET(req('/api/stats'));
    assert.equal(res.status, 503);
  });
});

describe('GET /api/calendar', () => {
  test('200 with calendar key + degraded:false', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    const res = await calendarGET(req('/api/calendar'));
    assert.equal(res.status, 200);
    const payload = await res.json() as { calendar: unknown[]; degraded: boolean };
    assert.ok(Array.isArray(payload.calendar));
    assert.equal(payload.degraded, false);
  });

  test('error with warm cache -> 200 degraded marker', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    await calendarGET(req('/api/calendar'));
    breakDb(db);
    const res = await calendarGET(req('/api/calendar'));
    assert.equal(res.status, 200);
    const payload = await res.json() as { degraded: boolean; calendar: unknown[] };
    assert.equal(payload.degraded, true);
    assert.ok(Array.isArray(payload.calendar));
  });

  test('error without last-good -> 503', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    breakDb(db);
    const res = await calendarGET(req('/api/calendar'));
    assert.equal(res.status, 503);
  });
});

describe('GET /api/day/[date]', () => {
  const ctx = (date: string) => ({ params: Promise.resolve({ date }) });

  test('valid date -> 200 models+sessions', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    const today = new Date();
    const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
    const res = await dayGET(req(`/api/day/${iso}`), ctx(iso));
    assert.equal(res.status, 200);
    const payload = await res.json() as { models: unknown[]; sessions: unknown[]; degraded: boolean };
    assert.ok(Array.isArray(payload.models));
    assert.ok(payload.sessions.length >= 1);
    assert.equal(payload.degraded, false);
  });

  test('malformed date -> 404 invalid date', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    for (const bad of ['not-a-date', '2026-13-45', '2026-02-30', '2026-1-5', '2026-12-04x', '']) {
      const res = await dayGET(req('/api/day/' + bad), ctx(bad));
      assert.equal(res.status, 404, `expected 404 for ${bad}`);
      const payload = await res.json() as { error: string };
      assert.match(payload.error, /^invalid date: /);
    }
  });

  test('day degraded carries marker + only same date', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    const today = new Date();
    const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
    await dayGET(req(`/api/day/${iso}`), ctx(iso));
    breakDb(db);
    const res = await dayGET(req(`/api/day/${iso}`), ctx(iso));
    assert.equal(res.status, 200);
    const payload = await res.json() as { degraded: boolean; models: unknown[] };
    assert.equal(payload.degraded, true);
    assert.ok(Array.isArray(payload.models));
    // different date with no last-good -> 503
    const yesterday = new Date(today.getTime() - 86400_000);
    const iso2 = `${yesterday.getFullYear()}-${String(yesterday.getMonth() + 1).padStart(2, '0')}-${String(yesterday.getDate()).padStart(2, '0')}`;
    const res2 = await dayGET(req(`/api/day/${iso2}`), ctx(iso2));
    assert.equal(res2.status, 503);
  });

  test('missing DB -> 503 before validation of db access', async () => {
    process.env.USAGE_DB = join(tmpdir(), 'gone-route', 'state.db');
    resetState();
    const res = await dayGET(req('/api/day/2026-12-07'), ctx('2026-12-07'));
    assert.equal(res.status, 503);
  });
});

describe('GET /api/observability', () => {
  test('200 with expected shape', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    const res = await observabilityGET(req('/api/observability'));
    assert.equal(res.status, 200);
    const payload = await res.json() as Record<string, unknown>;
    for (const k of ['top_tools', 'hotspot_files', 'alerts',
      'cache_hit_pct', 'reasoning_tokens', 'output_tokens']) {
      assert.ok(k in payload, `missing ${k}`);
    }
  });

  test('error -> 503 (NO degraded fallback — Python parity)', async () => {
    // Drop the whole DB file: observability must 503 (its error branch is
    // the only reachable failure path; there is no degraded fallback).
    process.env.USAGE_DB = join(tmpdir(), 'obs-gone-xyz', 'state.db');
    resetState();
    const res = await observabilityGET(req('/api/observability'));
    assert.equal(res.status, 503);
  });
});

describe('GET /api/session/[id]', () => {
  const ctx = (id: string) => ({ params: Promise.resolve({ id }) });

  test('unknown session -> 404 session not found', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    const res = await sessionGET(req('/api/session/nope'), ctx('nope'));
    assert.equal(res.status, 404);
    const payload = await res.json() as { error: string };
    assert.equal(payload.error, 'session not found: nope');
  });

  test('known session -> 200 with session/children/turns', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    const res = await sessionGET(req('/api/session/s1'), ctx('s1'));
    assert.equal(res.status, 200);
    const payload = await res.json() as Record<string, unknown>;
    assert.ok('session' in payload && 'children' in payload && 'turns' in payload);
  });

  test('empty id -> 404 missing session id', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    // Next would normally not route an empty segment, but pin the contract.
    const res = await sessionGET(req('/api/session/'), ctx(''));
    assert.equal(res.status, 404);
    const payload = await res.json() as { error: string };
    assert.equal(payload.error, 'missing session id');
  });
});

describe('GET /api/antigravity', () => {
  test('parses ?refresh=1 and returns payload (agy likely missing in test env)', async () => {
    resetAgyCache();
    const res = await agyGET(new Request('http://x/api/antigravity?refresh=1'));
    assert.equal(res.status, 200);
    const payload = await res.json() as { available: boolean };
    assert.equal(typeof payload.available, 'boolean');
  });
});

describe('cross-route: last-good independence', () => {
  test('stats degraded does not leak into calendar/day slots', async () => {
    const db = makeDb();
    process.env.USAGE_DB = db;
    resetState();
    await statsGET(req('/api/stats'));
    await calendarGET(req('/api/calendar'));
    assert.notEqual(lastGood.stats, null);
    assert.notEqual(lastGood.calendar, null);
    breakDb(db);
    const s = await statsGET(req('/api/stats'));
    const c = await calendarGET(req('/api/calendar'));
    assert.equal((await s.json() as { degraded: boolean }).degraded, true);
    assert.equal((await c.json() as { degraded: boolean }).degraded, true);
  });
});
