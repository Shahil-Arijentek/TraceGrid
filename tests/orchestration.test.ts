import { test } from 'node:test';
import assert from 'node:assert';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';

import { UsageDB } from '../lib/usage-db.ts';

interface SessionSpec {
  id: string;
  parent_session_id?: string | null;
  started_at: number;
  ended_at?: number | null;
  title?: string | null;
}

const SESSION_SCHEMA = `
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    source TEXT,
    display_name TEXT,
    model TEXT,
    parent_session_id TEXT,
    started_at REAL,
    ended_at REAL,
    input_tokens REAL,
    output_tokens REAL,
    cache_read_tokens REAL,
    cache_write_tokens REAL,
    reasoning_tokens REAL,
    tool_call_count REAL,
    api_call_count REAL,
    title TEXT,
    estimated_cost_usd REAL
);
CREATE TABLE session_model_usage (
    session_id TEXT REFERENCES sessions(id),
    model TEXT,
    api_call_count REAL,
    input_tokens REAL,
    output_tokens REAL,
    cache_read_tokens REAL,
    cache_write_tokens REAL,
    reasoning_tokens REAL,
    estimated_cost_usd REAL,
    first_seen REAL,
    last_seen REAL
);
`;

const DELEGATION_SCHEMA = `
CREATE TABLE async_delegations (
    delegation_id TEXT PRIMARY KEY,
    origin_session TEXT,
    origin_session_id TEXT,
    parent_session_id TEXT,
    state TEXT,
    dispatched_at REAL,
    completed_at REAL,
    updated_at REAL,
    event_json TEXT,
    result_json TEXT,
    delivery_state TEXT,
    task_json TEXT
);
`;

function freshDir(): string {
  return mkdtempSync(join(tmpdir(), 'orchestration_test_'));
}

function insertSession(conn: DatabaseSync, spec: SessionSpec): void {
  conn.prepare('INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)')
    .run(spec.id, 'cli', `Display ${spec.id}`, 'model-a',
      spec.parent_session_id ?? null, spec.started_at, spec.ended_at ?? null,
      100, 50, 10, 5, 2, 3, 4, spec.title ?? null, 0.01);
}

function insertDelegation(conn: DatabaseSync, delegationId: string, parentId: string,
  dispatchedAt: number, taskJson: string | null, state = 'dispatched'): void {
  conn.prepare('INSERT INTO async_delegations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)')
    .run(delegationId, parentId, parentId, parentId, state,
      dispatchedAt, null, dispatchedAt, null, null, 'delivered', taskJson);
}

function buildDb(dir: string, sessions: SessionSpec[],
  withDelegations = true, delegations: [string, string, number, string | null][] = []): string {
  const dbPath = join(dir, 'state.db');
  const conn = new DatabaseSync(dbPath);
  conn.exec(SESSION_SCHEMA);
  if (withDelegations) conn.exec(DELEGATION_SCHEMA);
  for (const s of sessions) insertSession(conn, s);
  for (const [did, pid, ts, tj] of delegations) insertDelegation(conn, did, pid, ts, tj);
  conn.close();
  return dbPath;
}

const NOW = Date.now() / 1000;

// ---- test 1: picks the most recent live root ------------------------------

test('orchestration: picks the most recent live root', () => {
  const dir = freshDir();
  try {
    const dbPath = buildDb(dir, [
      { id: 'root-old-live', started_at: NOW - 5000, ended_at: null },
      { id: 'root-new-live', started_at: NOW - 100, ended_at: null },
      { id: 'root-ended', started_at: NOW - 9000, ended_at: NOW - 8000 },
    ]);
    const db = new UsageDB(dbPath);
    const payload = db.orchestration();
    assert.equal(payload.root?.id, 'root-new-live');
    assert.equal(payload.live, true);
    assert.equal(payload.live_root_count, 2);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- test 2: fallback to last completed run when nothing is live ----------

test('orchestration: falls back to the last completed run when nothing is live', () => {
  const dir = freshDir();
  try {
    const dbPath = buildDb(dir, [
      { id: 'r1', started_at: NOW - 9000, ended_at: NOW - 2000 },
      { id: 'r2', started_at: NOW - 3000, ended_at: NOW - 1000 }, // latest STARTED
      { id: 'r3', started_at: NOW - 8000, ended_at: NOW - 500 }, // latest ENDED
    ]);
    const db = new UsageDB(dbPath);
    const payload = db.orchestration();
    assert.equal(payload.root?.id, 'r2');
    assert.equal(payload.live, false);
    assert.equal(payload.live_root_count, 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- test 3: children grouped under root, sorted by start -----------------

test('orchestration: children grouped under root and sorted by start', () => {
  const dir = freshDir();
  try {
    const dbPath = buildDb(dir, [
      { id: 'root', started_at: NOW - 6000, ended_at: null },
      { id: 'child-b', parent_session_id: 'root', started_at: NOW - 4000 },
      { id: 'child-a', parent_session_id: 'root', started_at: NOW - 5000 },
      { id: 'child-c', parent_session_id: 'root', started_at: NOW - 3000 },
      { id: 'unrelated', started_at: NOW - 7000, ended_at: null },
    ]);
    const db = new UsageDB(dbPath);
    const payload = db.orchestration();
    const childIds = payload.children.map((c) => c.id);
    assert.deepEqual(childIds, ['child-a', 'child-b', 'child-c']);
    assert.ok(!childIds.includes('unrelated'));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- test 4: orphan (missing parent) is treated as root -------------------

test('orchestration: orphan (parent missing) is treated as root', () => {
  const dir = freshDir();
  try {
    const dbPath = buildDb(dir, [
      { id: 'orphan', parent_session_id: 'ghost', started_at: NOW - 100, ended_at: null },
      { id: 'old-root', started_at: NOW - 9000, ended_at: NOW - 8000 },
    ]);
    const db = new UsageDB(dbPath);
    const payload = db.orchestration();
    assert.equal(payload.root?.id, 'orphan');
    assert.equal(payload.live, true);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- test 5: dispatches extracted and matched to children -----------------

test('orchestration: dispatches extracted from async_delegations and matched to children', () => {
  const dir = freshDir();
  try {
    const tRoot = NOW - 1000;
    const dbPath = buildDb(dir, [
      { id: 'root', started_at: tRoot, ended_at: null },
      { id: 'child-alpha', parent_session_id: 'root', started_at: tRoot + 10, title: 'Subagent: alpha' },
      { id: 'child-beta', parent_session_id: 'root', started_at: tRoot + 20, title: 'Subagent: beta' },
    ], true, [
      ['d1', 'root', tRoot + 5, '{"goal":"write tests","option":"fast"}'],
      ['d2', 'root', tRoot + 15, '{"label":"refactor X","option":"deep"}'],
    ]);
    const db = new UsageDB(dbPath);
    const payload = db.orchestration();
    assert.equal(payload.dispatches.length, 2);
    // ORDER BY dispatched_at DESC → d2 first, then d1
    const d2 = payload.dispatches[0];
    const d1 = payload.dispatches[1];
    assert.equal(d2.delegation_id, 'd2');
    assert.equal(d1.delegation_id, 'd1');
    assert.equal(d1.task_label, 'write tests');
    assert.equal(d1.task_route, 'fast');
    assert.equal(d1.child_session_id, 'child-alpha');
    assert.equal(d2.task_label, 'refactor X');
    assert.equal(d2.task_route, 'deep');
    assert.equal(d2.child_session_id, 'child-beta');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- test 6: empty db returns null root -----------------------------------

test('orchestration: empty db returns null root', () => {
  const dir = freshDir();
  try {
    const dbPath = buildDb(dir, []);
    const db = new UsageDB(dbPath);
    const payload = db.orchestration();
    assert.equal(payload.root, null);
    assert.deepEqual(payload.children, []);
    assert.deepEqual(payload.dispatches, []);
    assert.equal(payload.live, false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- test 7: no async_delegations table → empty dispatches ----------------

test('orchestration: no async_delegations table → empty dispatches', () => {
  const dir = freshDir();
  try {
    const dbPath = buildDb(dir, [
      { id: 'root', started_at: NOW - 100, ended_at: null },
    ], false);
    const db = new UsageDB(dbPath);
    const payload = db.orchestration();
    assert.equal(payload.dispatches.length, 0);
    assert.equal(payload.root?.id, 'root');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});