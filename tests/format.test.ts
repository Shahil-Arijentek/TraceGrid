// Task 5 tests — pure client-side formatting/date helpers (dashboard.py:1042-1140, 1741-1746).
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  fmtTokens, fmtCost, fmtDeltaTokens, fmtDeltaCost, fmtDeltaCount,
  fmtDateKey, lastNDays, datesBetween, relTime, fmtHm,
  modelIndexMap, colorFor, PALETTE, OTHER_COLOR,
} from '../lib/format-client.ts';

describe('fmtTokens (client parity)', () => {
  test('boundaries match Task 2 server cases', () => {
    assert.equal(fmtTokens(0), '0');
    assert.equal(fmtTokens(999), '999');
    assert.equal(fmtTokens(1000), '1.0K');
    assert.equal(fmtTokens(1234), '1.2K');
    assert.equal(fmtTokens(999999), '1000.0K');
    assert.equal(fmtTokens(1000000), '1.0M');
    assert.equal(fmtTokens(22649423), '22.6M');
    assert.equal(fmtTokens(1500000000), '1.5B');
  });

  test('non-finite -> 0; negatives keep sign', () => {
    assert.equal(fmtTokens(NaN), '0');
    assert.equal(fmtTokens(Infinity), '0');
    assert.equal(fmtTokens(-2500), '-2.5K');
  });

  test('string inputs coerce like Number()', () => {
    assert.equal(fmtTokens('1500'), '1.5K');
    assert.equal(fmtTokens(null), '0');
    assert.equal(fmtTokens(undefined), '0');
  });
});

describe('fmtCost + deltas', () => {
  test('fmtCost two decimals with $', () => {
    assert.equal(fmtCost(0), '$0.00');
    assert.equal(fmtCost(0.05), '$0.05');
    assert.equal(fmtCost(1.2345), '$1.23');
    assert.equal(fmtCost(NaN), '$0.00');
  });

  test('fmtDeltaTokens: +/− sign, empty on 0', () => {
    assert.equal(fmtDeltaTokens(0), '');
    assert.equal(fmtDeltaTokens(1500), '+1.5K');
    assert.equal(fmtDeltaTokens(-1500), '−1.5K'); // U+2212 minus
    assert.equal(fmtDeltaTokens(NaN), '');
  });

  test('fmtDeltaCost and fmtDeltaCount', () => {
    assert.equal(fmtDeltaCost(0), '');
    assert.equal(fmtDeltaCost(0.5), '+$0.50');
    assert.equal(fmtDeltaCost(-0.25), '−$0.25');
    assert.equal(fmtDeltaCount(7), '+7');
    assert.equal(fmtDeltaCount(-3), '−3');
    assert.equal(fmtDeltaCount(0), '');
  });
});

describe('date helpers', () => {
  test('fmtDateKey local zero-padded', () => {
    assert.equal(fmtDateKey(new Date(2026, 11, 7)), '2026-12-07');
    assert.equal(fmtDateKey(new Date(2026, 0, 1)), '2026-01-01');
  });

  test('lastNDays returns n keys ending at anchor (inclusive)', () => {
    const days = lastNDays(3, '2026-12-07');
    assert.deepEqual(days, ['2026-12-05', '2026-12-06', '2026-12-07']);
    assert.equal(lastNDays(1).length, 1);
    assert.equal(lastNDays(7, '2026-03-01')[0], '2026-02-23'); // month rollover
  });

  test('lastNDays without anchor ends today', () => {
    const days = lastNDays(2);
    const now = new Date();
    assert.equal(days[1], fmtDateKey(now));
  });

  test('datesBetween inclusive both ends', () => {
    assert.deepEqual(datesBetween('2026-12-05', '2026-12-07'),
      ['2026-12-05', '2026-12-06', '2026-12-07']);
    assert.deepEqual(datesBetween('2026-12-07', '2026-12-07'), ['2026-12-07']);
  });
});

describe('relTime / fmtHm', () => {
  test('relTime buckets', () => {
    const now = Date.now();
    const iso = (msAgo: number) => {
      const d = new Date(now - msAgo);
      const p = (x: number) => String(x).padStart(2, '0');
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
        `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
    };
    assert.equal(relTime(null), '—');
    assert.equal(relTime(''), '—');
    assert.equal(relTime(iso(30_000)), '30s ago');
    assert.equal(relTime(iso(5 * 60_000)), '5m ago');
    assert.equal(relTime(iso(2 * 3600_000)), '2h ago');
    assert.equal(relTime(iso(3 * 86400_000)), '3d ago');
    assert.equal(relTime(iso(-60_000)), 'just now'); // future clock skew
    assert.equal(relTime('garbage'), 'garbage');
  });

  test('fmtHm falls back to substring for unparseable', () => {
    assert.equal(fmtHm(null), '—');
    assert.equal(fmtHm('2026-12-07 17:38:21').length > 0, true);
    // short garbage: slice(11,16) is '' -> '—'
    assert.equal(fmtHm('xx:yy'), '—');
    // unparseable but long enough: returns the slice(11,16) substring (chars 11-15).
    assert.equal(fmtHm('notadate-at-all 09:15:00'), '-all ');
  });
});

describe('model colors', () => {
  test('modelIndexMap assigns stable indices in array order', () => {
    const m = modelIndexMap([{ model: 'a' }, { model: 'b' }, { model: 'c' }] as { model: string }[]);
    assert.equal(m.get('a'), 0);
    assert.equal(m.get('b'), 1);
    assert.equal(m.get('c'), 2);
  });

  test('colorFor deterministic: palette index mod length, unknown -> index 0', () => {
    const m = modelIndexMap(Array.from({ length: 13 }, (_, i) => ({ model: `m${i}` })) as { model: string }[]);
    assert.equal(colorFor('m0', m), PALETTE[0]);
    assert.equal(colorFor('m12', m), PALETTE[0]); // wraps
    assert.equal(colorFor('unknown', m), PALETTE[0]); // missing -> 0
    assert.equal(OTHER_COLOR, '#94a3b8');
    assert.equal(PALETTE.length, 12);
  });
});
