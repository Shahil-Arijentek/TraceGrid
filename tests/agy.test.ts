// Task 3 tests — agy subprocess fetch + 60s TTL cache + last-good state store.
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  fetchAntigravityUsage,
  getAntigravity,
  resetAgyCache,
  AGY_CACHE_TTL_S,
  type AgyPayload,
  type Runner,
  type RunnerResult,
} from '../lib/agy.ts';
import { lastGood, resetState } from '../lib/state.ts';

const okJson = JSON.stringify({
  command: {
    data: {
      description: 'Antigravity quota',
      groups: [{ name: 'g1', pct: 42 }],
    },
  },
});

function makeRunner(result: Partial<RunnerResult> & { throws?: Error }): Runner {
  return async () => {
    if (result.throws) throw result.throws;
    return {
      stdout: result.stdout ?? okJson,
      stderr: result.stderr ?? '',
      code: result.code ?? 0,
    };
  };
}

describe('fetchAntigravityUsage', () => {
  test('parses {command:{data:{description,groups}}} on success', async () => {
    const p = await fetchAntigravityUsage(makeRunner({}), () => '/bin/agy');
    assert.equal(p.available, true);
    assert.equal(p.description, 'Antigravity quota');
    assert.deepEqual(p.groups, [{ name: 'g1', pct: 42 }]);
    assert.ok(typeof p.fetched_at === 'string' && p.fetched_at.length > 0);
    assert.ok(!('error' in p) || p.error === undefined);
  });

  test('CLI missing -> {available:false, error:"agy CLI not found"}', async () => {
    const p = await fetchAntigravityUsage(makeRunner({}), () => null);
    assert.deepEqual(p, { available: false, error: 'agy CLI not found' });
  });

  test('nonzero exit -> error from stderr (or stdout)', async () => {
    const p = await fetchAntigravityUsage(
      makeRunner({ code: 3, stdout: 'some out', stderr: 'boom err' }),
      () => '/bin/agy',
    );
    assert.equal(p.available, false);
    assert.equal(p.error, 'boom err');
  });

  test('nonzero exit with empty stderr falls back to stdout', async () => {
    const p = await fetchAntigravityUsage(
      makeRunner({ code: 7, stdout: 'fallback out\n', stderr: '' }),
      () => '/bin/agy',
    );
    assert.equal(p.available, false);
    assert.equal(p.error, 'fallback out');
  });

  test('nonzero exit with nothing at all -> "exit <code>"', async () => {
    const p = await fetchAntigravityUsage(
      makeRunner({ code: 9, stdout: '', stderr: '' }),
      () => '/bin/agy',
    );
    assert.equal(p.error, 'exit 9');
  });

  test('invalid JSON -> {available:false, error:<message>}', async () => {
    const p = await fetchAntigravityUsage(makeRunner({ stdout: 'not json' }), () => '/bin/agy');
    assert.equal(p.available, false);
    assert.ok(typeof p.error === 'string' && p.error.length > 0);
  });

  test('runner throws (timeout/ENOENT) -> {available:false, error:<message>}', async () => {
    const p = await fetchAntigravityUsage(makeRunner({ throws: new Error('timed out') }), () => '/bin/agy');
    assert.equal(p.available, false);
    assert.equal(p.error, 'timed out');
  });

  test('missing command/data keys -> available with defaults', async () => {
    const p = await fetchAntigravityUsage(
      makeRunner({ stdout: JSON.stringify({ command: {} }) }),
      () => '/bin/agy',
    );
    assert.equal(p.available, true);
    assert.equal(p.description, '');
    assert.deepEqual(p.groups, []);
  });
});

describe('getAntigravity cache', () => {
  test('second call within TTL does not re-run the runner', async () => {
    resetAgyCache();
    let calls = 0;
    const runner: Runner = async () => {
      calls++;
      return { stdout: okJson, stderr: '', code: 0 };
    };
    let now = 1000;
    const clock = () => now;
    const a = await getAntigravity(false, runner, clock, () => '/bin/agy');
    const b = await getAntigravity(false, runner, clock, () => '/bin/agy');
    assert.equal(calls, 1);
    assert.deepEqual(a, b);
  });

  test('force=true bypasses the cache', async () => {
    resetAgyCache();
    let calls = 0;
    const runner: Runner = async () => {
      calls++;
      return { stdout: okJson, stderr: '', code: 0 };
    };
    await getAntigravity(false, runner, () => 1000, () => '/bin/agy');
    await getAntigravity(true, runner, () => 1500, () => '/bin/agy');
    assert.equal(calls, 2);
  });

  test('after TTL expiry it re-runs', async () => {
    resetAgyCache();
    let calls = 0;
    const runner: Runner = async () => {
      calls++;
      return { stdout: okJson, stderr: '', code: 0 };
    };
    let now = 0;
    const clock = () => now;
    await getAntigravity(false, runner, clock, () => '/bin/agy');
    now = AGY_CACHE_TTL_S * 1000 + 1;
    await getAntigravity(false, runner, clock, () => '/bin/agy');
    assert.equal(calls, 2);
  });

  test('failure with warm cache -> stale:true + old payload + error', async () => {
    resetAgyCache();
    let first = true;
    const runner: Runner = async () => {
      if (first) {
        first = false;
        return { stdout: okJson, stderr: '', code: 0 };
      }
      return { stdout: '', stderr: 'cli exploded', code: 2 };
    };
    let now = 0;
    const clock = () => now;
    const warm = await getAntigravity(false, runner, clock, () => '/bin/agy');
    assert.equal(warm.available, true);
    now = AGY_CACHE_TTL_S * 1000 + 1;
    const stale = await getAntigravity(false, runner, clock, () => '/bin/agy');
    assert.equal(stale.available, true); // stale payload shape preserved
    assert.equal(stale.stale, true);
    assert.equal(stale.error, 'cli exploded');
    assert.equal(stale.description, warm.description);
  });

  test('failure with cold cache -> error payload, no stale marker', async () => {
    resetAgyCache();
    const runner: Runner = async () => ({ stdout: '', stderr: 'cold fail', code: 1 });
    const p = await getAntigravity(false, runner, () => 0, () => '/bin/agy');
    assert.equal(p.available, false);
    assert.equal(p.error, 'cold fail');
    assert.ok(!('stale' in p));
  });
});

describe('lastGood state store', () => {
  test('independent slots for stats / calendar / day', () => {
    resetState();
    assert.equal(lastGood.stats, null);
    assert.equal(lastGood.calendar, null);
    assert.equal(lastGood.day.size, 0);
    lastGood.stats = { a: 1 };
    lastGood.calendar = { b: 2 };
    lastGood.day.set('2026-12-07', { models: [], sessions: [], degraded: false });
    assert.deepEqual(lastGood.stats, { a: 1 });
    assert.deepEqual(lastGood.calendar, { b: 2 });
    assert.equal(lastGood.day.get('2026-12-07')?.degraded, false);
    // day map keyed by date: different date is independent
    assert.equal(lastGood.day.get('2026-12-06'), undefined);
  });

  test('resetState clears everything', () => {
    lastGood.stats = { a: 1 };
    lastGood.day.set('x', { models: [], sessions: [], degraded: false });
    resetState();
    assert.equal(lastGood.stats, null);
    assert.equal(lastGood.day.size, 0);
  });
});
