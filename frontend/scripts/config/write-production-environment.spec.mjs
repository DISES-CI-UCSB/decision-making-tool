import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('./write-production-environment.mjs', import.meta.url));
const output = fileURLToPath(
  new URL('../../src/environments/environment.production.ts', import.meta.url),
);
const committedOutput = readFileSync(output, 'utf-8');

after(() => writeFileSync(output, committedOutput));

function build(args = [], env = {}) {
  // Empty values also keep a developer's .env.production.local out of the result.
  const blank = { FIREBASE_ENABLED: '', GOOGLE_CLIENT_ID: '' };
  execFileSync(process.execPath, [script, ...args], {
    env: { PATH: process.env.PATH, ...blank, ...env },
    stdio: 'pipe',
  });
  return readFileSync(output, 'utf-8');
}

test('the test-site build has a Google client ID and leaves Firebase off', () => {
  const environment = build(['--test-site']);
  assert.match(environment, /googleClientId: "[\w-]+\.apps\.googleusercontent\.com"/);
  assert.match(environment, /enabled: false/);
});

test('GOOGLE_CLIENT_ID replaces the test-site client ID', () => {
  const environment = build(['--test-site'], { GOOGLE_CLIENT_ID: 'parques-client' });
  assert.match(environment, /googleClientId: "parques-client"/);
});

test("the production build never uses the test site's client ID", () => {
  assert.match(build(), /googleClientId: ""/);
});

test('turning Firebase on without its settings fails the build', () => {
  assert.throws(() => build([], { FIREBASE_ENABLED: 'true' }));
});
