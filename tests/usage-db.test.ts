import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';

import { buildFixtureDb, localDay, today } from './fixtures.ts';
import { UsageDB, formatTokens } from '../lib/usage-db.ts';

let tmpdirPath: string;
let dbPath: string;
let db: UsageDB;

function freshDb(): UsageDB {
  tmpdirPath = mkdtempSync(join(tmpdir(), 'usage_db_test_'));
  dbPath = join(tmpdirPath, 'state.db');
  buildFixtureDb(dbPath);
  return new UsageDB(dbPath);
}

function insertOldSession(
  conn: DatabaseSync, id: string, ageDays: number, inTok: number, outTok: number,
) {
  const backdated = Date.now() / 1000 - ageDays * 86400.0;
  conn.prepare('INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)')
    .run(id, 'cli', 'Old Session', 'model-a', backdated, backdated + 600,
      inTok, outTok, 0, 0, 0, 0.01);
  conn.prepare('INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)')
    .run(id, 'model-a', 1, inTok, outTok, 0, 0, 0, 0.01, backdated, backdated + 600);
}

// ---- formatTokens (port of TestFmtTokens) --------------------------------

test('fmtTokens: zero', () => assert.equal(formatTokens(0), '0'));
test('fmtTokens: thousands', () => assert.equal(formatTokens(1234), '1.2K'));
test('fmtTokens: millions', () => assert.equal(formatTokens(22649423), '22.6M'));
test('fmtTokens: small and exact boundaries', () => {
  assert.equal(formatTokens(999), '999');
  assert.equal(formatTokens(1000), '1.0K');
  assert.equal(formatTokens(1000000), '1.0M');
});
test('fmtTokens: negative and float', () => {
  assert.equal(formatTokens(-5), '-5');
  assert.equal(formatTokens(1500.4), '1.5K');
});
test('fmtTokens: null -> "0"', () => assert.equal(formatTokens(null as unknown as number), '0'));

// ---- Summary (port of TestSummary) ----------------------------------------

test('summary: totals and keys', () => {
  db = freshDb();
  const s = db.summary();
  assert.deepEqual(new Set(Object.keys(s)), new Set([
    'total_tokens', 'input_tokens', 'output_tokens',
    'cache_read_tokens', 'cache_write_tokens',
    'sessions', 'active_sessions', 'estimated_cost_usd',
  ]));
  assert.equal(s.input_tokens, 25101 + 0 + 1000);
  assert.equal(s.output_tokens, 2219 + 0 + 500);
  assert.equal(s.cache_read_tokens, 100 + 0 + 10);
  assert.equal(s.cache_write_tokens, 50 + 0 + 5);
  assert.equal(s.total_tokens, 25101 + 2219 + 1000 + 500);
  assert.equal(s.sessions, 3);
  assert.equal(s.active_sessions, 1);
  assert.ok(Math.abs(s.estimated_cost_usd - 0.07) < 1e-9, `cost ${s.estimated_cost_usd}`);
});

// ---- perModel (port of TestPerModel) --------------------------------------

test('perModel: grouping, order and zero row', () => {
  db = freshDb();
  const rows = db.perModel();
  const models = rows.map((r) => r.model);
  assert.equal(models[0], 'model-a');
  assert.ok(models.includes('model-b'));
  assert.equal(rows.length, 2);

  const a = rows.find((r) => r.model === 'model-a')!;
  for (const key of ['model', 'sessions', 'api_calls', 'input_tokens',
    'output_tokens', 'cache_read_tokens', 'cache_write_tokens',
    'reasoning_tokens', 'total_tokens', 'estimated_cost_usd',
    'last_seen_iso']) {
    assert.ok(key in a, `missing key ${key}`);
  }
  assert.equal(a.sessions, 2);
  assert.equal(a.api_calls, 3 + 2);
  assert.equal(a.input_tokens, 25101 + 1000);
  assert.equal(a.output_tokens, 2219 + 500);
  assert.equal(a.cache_read_tokens, 100 + 10);
  assert.equal(a.cache_write_tokens, 50 + 5);
  assert.equal(a.reasoning_tokens, 10 + 2);
  assert.equal(a.total_tokens, a.input_tokens + a.output_tokens);
  assert.ok(Math.abs(a.estimated_cost_usd - 0.05) < 1e-9);
  assert.notEqual(a.last_seen_iso, null);

  const b = rows.find((r) => r.model === 'model-b')!;
  assert.equal(b.sessions, 1);
  assert.equal(b.api_calls, 1);
  assert.equal(b.total_tokens, 0);
  assert.equal(b.estimated_cost_usd, 0.0);
  assert.notEqual(b.last_seen_iso, null);
});

test('perModel: sorted by total_tokens desc', () => {
  db = freshDb();
  const totals = db.perModel().map((r) => r.total_tokens);
  assert.deepEqual(totals, [...totals].sort((x, y) => y - x));
});

// ---- recentSessions (port of TestRecentSessions) --------------------------

test('recentSessions: active flag and fields', () => {
  db = freshDb();
  const rows = db.recentSessions();
  assert.equal(rows.length, 3);
  const byId = Object.fromEntries(rows.map((r) => [r.id, r]));
  for (const key of ['id', 'source', 'model', 'display_name', 'input_tokens',
    'output_tokens', 'total_tokens', 'estimated_cost_usd',
    'started_at_iso', 'ended_at_iso', 'active']) {
    assert.ok(key in byId['s1'], `missing key ${key}`);
  }
  assert.equal(byId['s1'].active, false);
  assert.equal(byId['s2'].active, false);
  assert.equal(byId['s3'].active, true);
  assert.equal(byId['s3'].ended_at_iso, null);
  assert.equal(typeof byId['s1'].ended_at_iso, 'string');
  assert.equal(byId['s1'].total_tokens, 25101 + 2219);
  assert.ok(Math.abs(byId['s2'].estimated_cost_usd - 0.0) < 1e-9);
  assert.ok(Math.abs(byId['s1'].estimated_cost_usd - 0.05) < 1e-9);
  // raw started_at must be popped from public output
  assert.ok(!('started_at' in byId['s1']));
});

test('recentSessions: limit', () => {
  db = freshDb();
  assert.equal(db.recentSessions(2).length, 2);
});

// ---- URI escaping (port of TestURIEscaping) -------------------------------

test('path with ? and # connects (mode=ro URI escaping)', () => {
  const dir = mkdtempSync(join(tmpdir(), 'usage_db_uri_'));
  try {
    const weirdPath = join(dir, 'dash?board#test.db');
    buildFixtureDb(weirdPath);
    const weirdDb = new UsageDB(weirdPath);
    const summary = weirdDb.summary();
    assert.equal(summary.sessions, 3);
    assert.equal(summary.input_tokens, 25101 + 0 + 1000);
    assert.equal(weirdDb.recentSessions(5).length, 3);
    const models = weirdDb.perModel().map((r) => r.model);
    assert.ok(models.includes('model-a'));
    assert.ok(models.includes('model-b'));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- trend (port of TestTrend) ---------------------------------------------

test('trend: buckets and join', () => {
  db = freshDb();
  const rows = db.trend(30);
  const models = rows.map((r) => r.model);
  assert.ok(models.includes('model-a'));
  assert.ok(models.includes('model-b'));
  for (const r of rows) {
    assert.deepEqual(new Set(Object.keys(r)), new Set(['date', 'model', 'total_tokens']));
    assert.ok(r.total_tokens >= 0);
  }
});

test('trend: excludes old days', () => {
  db = freshDb();
  const conn = new DatabaseSync(dbPath);
  insertOldSession(conn, 's_old', 31, Math.floor(42000 * 0.7), Math.floor(42000 * 0.3));
  conn.close();

  const oldDate = localDay(Date.now() / 1000 - 31 * 86400.0);
  const short = db.trend(30);
  assert.ok(!short.some((r) => r.date === oldDate), 'old date must be excluded at days=30');
  const shortTokensForOld = short
    .filter((r) => r.model === 'model-a' && r.date === oldDate)
    .reduce((acc, r) => acc + r.total_tokens, 0);
  assert.equal(shortTokensForOld, 0);

  const longRows = db.trend(60);
  const oldTotals = longRows
    .filter((r) => r.model === 'model-a' && r.date === oldDate)
    .map((r) => r.total_tokens);
  assert.equal(oldTotals.length, 1);
  assert.equal(oldTotals[0], Math.floor(42000 * 0.7) + Math.floor(42000 * 0.3));
});

// ---- read-only (port of TestReadOnly) --------------------------------------

test('write attempt on a fresh read-only connection throws', () => {
  db = freshDb();
  const conn = db.connect();
  try {
    assert.throws(() => {
      conn.prepare("INSERT INTO sessions VALUES ('x','s','d','m',1,1,1,1,1,1,1,1)").run();
    }, /readonly|read-only/i);
  } finally {
    conn.close();
  }
});

// ---- retry (port of TestRetry) ---------------------------------------------

test('three busy/locked errors propagate after 3 attempts', () => {
  db = freshDb();
  let calls = 0;
  const origConnect = db.connect.bind(db);
  db.connect = (() => {
    calls++;
    const err = new Error('database is locked') as Error & { code?: string };
    err.code = 'ERR_SQLITE_ERROR';
    throw err;
  }) as typeof db.connect;
  assert.throws(() => db.summary());
  assert.equal(calls, 3);
  db.connect = origConnect;
});

test('non-busy errors propagate immediately without retry', () => {
  db = freshDb();
  let calls = 0;
  db.connect = (() => {
    calls++;
    throw new Error('disk on fire');
  }) as typeof db.connect;
  assert.throws(() => db.summary(), /disk on fire/);
  assert.equal(calls, 1);
});

// ---- calendar (port of TestCalendar) ---------------------------------------

test('calendar: dates and models within cutoff', () => {
  db = freshDb();
  const rows = db.calendar(6);
  const dates = new Set(rows.map((r) => r.date));
  assert.ok(dates.has(today()), 'today must be present');
  for (const r of rows) {
    assert.deepEqual(new Set(Object.keys(r)), new Set(['date', 'model', 'total_tokens']));
    assert.ok(r.total_tokens >= 0);
  }
  const total = rows.reduce((acc, r) => acc + r.total_tokens, 0);
  assert.equal(total, 25101 + 2219 + 1000 + 500);
});

test('calendar: excludes old days, includes in long window', () => {
  db = freshDb();
  const conn = new DatabaseSync(dbPath);
  insertOldSession(conn, 's_old_cal', 200, 700, 300);
  conn.close();

  const oldDate = localDay(Date.now() / 1000 - 200 * 86400.0);
  const shortRows = db.calendar(6);
  assert.ok(!shortRows.some((r) => r.date === oldDate));
  const longRows = db.calendar(12);
  assert.ok(longRows.some((r) => r.date === oldDate));
});

test('calendar: groups per model per date', () => {
  db = freshDb();
  const rows = db.calendar(6);
  for (const r of rows) assert.equal(r.date, today());
  const byModel: Record<string, number> = {};
  for (const r of rows) byModel[r.model!] = (byModel[r.model!] || 0) + r.total_tokens;
  assert.equal(byModel['model-a'], 25101 + 2219 + 1000 + 500);
  assert.equal(byModel['model-b'], 0);
});

// ---- day (port of TestDay) --------------------------------------------------

test('day: filters models and sessions', () => {
  db = freshDb();
  const d = db.day(today());
  assert.deepEqual(new Set(Object.keys(d)), new Set(['models', 'sessions']));
  const models = Object.fromEntries(d.models.map((m) => [m.model, m]));
  assert.ok('model-a' in models);
  const a = models['model-a'];
  for (const key of ['model', 'sessions', 'api_calls', 'input_tokens',
    'output_tokens', 'cache_read_tokens', 'cache_write_tokens',
    'reasoning_tokens', 'total_tokens', 'estimated_cost_usd',
    'last_seen_iso']) {
    assert.ok(key in a, `missing key ${key}`);
  }
  assert.equal(a.sessions, 2);
  assert.equal(a.api_calls, 3 + 2);
  assert.equal(a.input_tokens, 25101 + 1000);
  assert.equal(a.output_tokens, 2219 + 500);
  assert.equal(a.total_tokens, 25101 + 2219 + 1000 + 500);
  const b = models['model-b'];
  assert.equal(b.total_tokens, 0);
  assert.ok(Math.abs(a.estimated_cost_usd - 0.05) < 1e-9);

  const byId = Object.fromEntries(d.sessions.map((s) => [s.id, s]));
  assert.deepEqual(new Set(Object.keys(byId)), new Set(['s1', 's2', 's3']));
  for (const key of ['id', 'source', 'model', 'display_name', 'input_tokens',
    'output_tokens', 'total_tokens', 'estimated_cost_usd',
    'started_at_iso', 'ended_at_iso', 'active']) {
    assert.ok(key in byId['s1'], `missing key ${key}`);
  }
  assert.equal(byId['s1'].active, false);
  assert.equal(byId['s3'].active, true);
  assert.equal(byId['s3'].ended_at_iso, null);
});

test('day: excludes other dates', () => {
  db = freshDb();
  const conn = new DatabaseSync(dbPath);
  insertOldSession(conn, 's_old_2', 200, 700, 300);
  conn.close();

  const oldDate = localDay(Date.now() / 1000 - 200 * 86400.0);
  const dToday = db.day(today());
  assert.deepEqual(new Set(dToday.sessions.map((s) => s.id)), new Set(['s1', 's2', 's3']));
  const dOld = db.day(oldDate);
  assert.deepEqual(new Set(dOld.sessions.map((s) => s.id)), new Set(['s_old_2']));
  assert.equal(dOld.models[0].model, 'model-a');
  assert.equal(dOld.models[0].total_tokens, 1000);
});

test('day: malformed dates raise ValueError', () => {
  db = freshDb();
  for (const bad of ['not-a-date', '2026-13-45', '2026-02-30', '2026-1-5',
    '2026/12/04', '']) {
    let threw: unknown = null;
    try {
      db.day(bad);
    } catch (e) {
      threw = e;
    }
    assert.ok(threw, `expected throw for ${JSON.stringify(bad)}`);
    assert.equal((threw as Error).name, 'ValueError', `expected ValueError for ${JSON.stringify(bad)}`);
  }
});
