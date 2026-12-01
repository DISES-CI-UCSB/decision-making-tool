#!/usr/bin/env node
/**
 * Step 4. Upgrade Firebase Authentication to Identity Platform (needed for the authenticator step).
 * Uses projects.identityPlatform.initializeAuth, which needs billing (step 2).
 */

import { googleApi, readAuthConfig } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/04-upgrade-identity-platform.mjs --project <id> [--dry-run]

Initializes Authentication on <id> with the Identity Platform upgrade. Safe to repeat.
Console equivalent: Authentication > Settings > "Upgrade to Firebase Authentication
with Identity Platform".
`;

export const step = {
  number: 4,
  title: 'Authentication upgraded to Identity Platform',
  where: 'Script or Console',
  async check({ projectId }) {
    const config = await readAuthConfig(projectId);
    if (!config)
      return { ok: false, details: ['Authentication is not set up on this project yet'] };
    if (config.subtype === 'IDENTITY_PLATFORM') {
      return { ok: true, details: ['Authentication subtype is IDENTITY_PLATFORM'] };
    }
    return {
      ok: false,
      details: [`Authentication subtype is ${config.subtype ?? 'unknown'}, not IDENTITY_PLATFORM`],
    };
  },
  async apply({ projectId }) {
    await googleApi(
      `https://identitytoolkit.googleapis.com/v2/projects/${projectId}/identityPlatform:initializeAuth`,
      { method: 'POST', body: {}, quotaProject: projectId },
    );
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE);
}
