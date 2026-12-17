import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { consumeSessionParam } from '../lib/deep-link.ts';

describe('deep-link', () => {
  it('returns the plain session value', () => {
    assert.equal(consumeSessionParam('?session=abc'), 'abc');
  });

  it('decodes percent-encoded session values', () => {
    assert.equal(consumeSessionParam('?x=1&session=a%2Fb'), 'a/b');
  });

  it('returns null for an empty session value', () => {
    assert.equal(consumeSessionParam('?session='), null);
  });

  it('returns null when no session param is present', () => {
    assert.equal(consumeSessionParam('?foo=1'), null);
  });

  it('returns null for an empty search string', () => {
    assert.equal(consumeSessionParam(''), null);
  });
});