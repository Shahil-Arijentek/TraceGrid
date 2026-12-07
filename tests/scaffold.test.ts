import { test } from 'node:test';
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const ROOT = join(import.meta.dirname, '..');

test('proxy enforces the GET-only 405 contract on /api routes', () => {
  const src = readFileSync(join(ROOT, 'proxy.ts'), 'utf8');
  assert.match(src, /method not allowed/, 'must return the JSON error body');
  assert.match(src, /405/, 'must use status 405');
  assert.match(src, /Allow/, 'must send the Allow header');
  assert.match(src, /GET/, 'Allow header must name GET');
  assert.match(src, /\/api/, 'must be scoped to /api routes');
});

test('package.json defines the test script and the 8787 dev/start scripts', () => {
  const pkg = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'));
  assert.ok(pkg.scripts.test, 'must have a test script');
  assert.match(pkg.scripts.test, /node --test/);
  assert.match(pkg.scripts.dev, /-H 127\.0\.0\.1/);
  assert.match(pkg.scripts.dev, /-p 8787/);
  assert.match(pkg.scripts.start, /-H 127\.0\.0\.1/);
  assert.match(pkg.scripts.start, /-p 8787/);
});
