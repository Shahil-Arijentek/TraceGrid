// Junk-title fallback tests for sessionLabel (lib/session-label.ts).
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { sessionLabel, JUNK_TITLE_RE } from '../lib/session-label.ts';

describe('sessionLabel', () => {
  test('junk "." title falls through to model', () => {
    assert.equal(
      sessionLabel({
        title: '.',
        display_name: null,
        model: 'glm-5.4',
        id: 'local-abc123',
        source: 'cli',
      }),
      'glm-5.4'
    );
  });

  test('real title is returned as-is', () => {
    assert.equal(
      sessionLabel({
        title: 'Fix qwen4 tool-call parsing in Hermes runtime',
        display_name: null,
        model: null,
        id: 'local-xyz',
        source: 'cli',
      }),
      'Fix qwen4 tool-call parsing in Hermes runtime'
    );
  });

  test('whitespace-only title falls through to display_name', () => {
    assert.equal(
      sessionLabel({
        title: '  ',
        display_name: 'My Session',
        model: 'glm-5.4',
        id: 'local-abc123',
        source: 'cli',
      }),
      'My Session'
    );
  });

  test('all null falls back to source + id slice(0,18)', () => {
    const label = sessionLabel({
      title: null,
      display_name: null,
      model: null,
      id: 'local-677f0331fe2ed0dbead8354eaed0',
      source: 'cli',
    });
    assert.equal(label, 'cli local-677f0331fe2e'); // id sliced to 18 chars
  });

  test('long title is truncated to maxLen with ellipsis', () => {
    const label = sessionLabel({
      title: 'a'.repeat(100),
      display_name: null,
      model: null,
      id: 'local-abc123',
      source: 'cli',
    });
    assert.equal(label.length, 60);
    assert.equal(label.endsWith('…'), true);
  });

  test("'hy #6' is NOT junk (has letters) and returns as-is", () => {
    assert.equal(JUNK_TITLE_RE.test('hy #6'), false);
    assert.equal(
      sessionLabel({
        title: 'hy #6',
        display_name: null,
        model: 'glm-5.4',
        id: 'local-abc123',
        source: 'cli',
      }),
      'hy #6'
    );
  });
});