#!/usr/bin/env node
/**
 * Step 3. Turn on the Google APIs the app, the Metrics API, and these scripts use.
 */

import { execFileSync } from 'node:child_process';
import { EXPECTED } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/03-enable-apis.mjs --project <id> [--dry-run]

Enables: ${EXPECTED.requiredApis.join(', ')}
Never disables anything.
`;

function enabledApis(projectId) {
  const raw = execFileSync(
    'gcloud',
    ['services', 'list', '--enabled', '--project', projectId, '--format=value(config.name)'],
    { encoding: 'utf-8', stdio: ['ignore', 'pipe', 'pipe'] },
  );
  return new Set(
    raw
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean),
  );
}

export const step = {
  number: 3,
  title: 'Required APIs enabled',
  where: 'Script',
  async check({ projectId }) {
    const enabled = enabledApis(projectId);
    const missing = EXPECTED.requiredApis.filter((api) => !enabled.has(api));
    return missing.length === 0
      ? { ok: true, details: [`All ${EXPECTED.requiredApis.length} required APIs are enabled`] }
      : { ok: false, details: [`Not enabled: ${missing.join(', ')}`], missing };
  },
  async apply(context) {
    const { missing } = await step.check(context);
    execFileSync('gcloud', ['services', 'enable', ...missing, '--project', context.projectId], {
      stdio: ['ignore', 'ignore', 'inherit'],
    });
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE);
}
