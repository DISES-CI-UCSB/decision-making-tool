#!/usr/bin/env node
/**
 * Fails when the built site contains a Firebase project ID it must not use.
 * Usage: node scripts/config/check-build-project.mjs --forbid <project-id> [--dir dist/eco-plan/browser]
 * Prints file names only, never file contents.
 */

import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const { values } = parseArgs({
  options: { forbid: { type: 'string', multiple: true }, dir: { type: 'string' } },
  strict: true,
});
const forbidden = (values.forbid ?? []).map((id) => id.trim()).filter(Boolean);
if (forbidden.length === 0) {
  console.error('Pass --forbid <project-id>.');
  process.exit(1);
}
const buildDir = path.resolve(frontendRoot, values.dir ?? 'dist/eco-plan/browser');

async function* files(directory) {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) yield* files(full);
    else yield full;
  }
}

const hits = [];
let scanned = 0;
try {
  for await (const file of files(buildDir)) {
    if (!/\.(js|mjs|html|json|css|txt|map)$/.test(file)) continue;
    scanned += 1;
    const text = await readFile(file, 'utf-8');
    for (const id of forbidden)
      if (text.includes(id)) hits.push(`${path.relative(buildDir, file)} (${id})`);
  }
} catch (error) {
  console.error(`Cannot read ${buildDir}: ${error.code ?? error.message}`);
  process.exit(1);
}
if (scanned === 0) {
  console.error(`No built files found in ${buildDir}.`);
  process.exit(1);
}
if (hits.length > 0) {
  console.error(`The build contains a forbidden Firebase project:\n  ${hits.join('\n  ')}`);
  process.exit(1);
}
console.log(
  `Build check passed: none of ${forbidden.join(', ')} appears in ${scanned} built files.`,
);
