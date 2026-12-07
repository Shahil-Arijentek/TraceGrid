// Fixture DB builder — port of tests/test_usage_db.py build_fixture_db.
import { DatabaseSync } from 'node:sqlite';

export const FIXTURE_SCHEMA = `
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    source TEXT,
    display_name TEXT,
    model TEXT,
    started_at REAL,
    ended_at REAL,
    input_tokens REAL,
    output_tokens REAL,
    cache_read_tokens REAL,
    cache_write_tokens REAL,
    reasoning_tokens REAL,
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

export function buildFixtureDb(path: string): void {
  const now = Date.now() / 1000;
  const tOld = now - 3600.0; // s1: 1h ago, ended
  const tOpen = now - 1800.0; // s3: open

  const conn = new DatabaseSync(path);
  conn.exec(FIXTURE_SCHEMA);
  const insSession = conn.prepare('INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)');
  // s1: 25101 in / 2219 out, cost 0.05, ended
  insSession.run('s1', 'cli', 'Session One', 'model-a', tOld, tOld + 600,
    25101, 2219, 100, 50, 10, 0.05);
  // s2: NULL cost, zero tokens, ended
  insSession.run('s2', 'cli', 'Session Two', 'model-b', tOld + 1000, tOld + 1600,
    0, 0, 0, 0, 0, null);
  // s3: still open (ended_at NULL)
  insSession.run('s3', 'api', 'Session Three', 'model-a', tOpen, null,
    1000, 500, 10, 5, 2, 0.02);

  const insUsage = conn.prepare('INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)');
  insUsage.run('s1', 'model-a', 3, 25101, 2219, 100, 50, 10, 0.03, tOld, tOld + 600);
  insUsage.run('s3', 'model-a', 2, 1000, 500, 10, 5, 2, 0.02, tOpen, null);
  insUsage.run('s2', 'model-b', 1, 0, 0, 0, 0, 0, null, tOld + 1000, tOld + 1600);
  conn.close();
}

// Local-date YYYY-MM-DD for a unixepoch float — test-side mirror of the
// implementation's bucketing (deliberately independent).
export function localDay(ts: number): string {
  const d = new Date(ts * 1000);
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function today(): string {
  return localDay(Date.now() / 1000);
}
