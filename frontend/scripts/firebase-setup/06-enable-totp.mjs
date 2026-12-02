#!/usr/bin/env node
/**
 * Step 6. Turn on the authenticator-app second step (TOTP) with 5 adjacent intervals.
 * Leaves SMS second factors off: this script replaces the whole mfa block, so any SMS
 * provider is removed.
 */

import { EXPECTED, patchAuthConfig, readAuthConfig } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/06-enable-totp.mjs --project <id> [--dry-run]

Enables TOTP multi-factor authentication with ${EXPECTED.totpAdjacentIntervals} adjacent intervals and no SMS factor.
Needs Identity Platform (step 4).
`;

function readTotp(config) {
  const totp = config?.mfa?.providerConfigs?.find((provider) => provider.totpProviderConfig);
  return {
    enabled: totp?.state === 'ENABLED',
    adjacentIntervals: totp?.totpProviderConfig?.adjacentIntervals,
    smsEnabled: (config?.mfa?.enabledProviders ?? []).includes('PHONE_SMS'),
  };
}

export const step = {
  number: 6,
  title: `Authenticator (TOTP) on, ${EXPECTED.totpAdjacentIntervals} adjacent intervals, SMS off`,
  where: 'Script',
  async check({ projectId }) {
    const config = await readAuthConfig(projectId);
    if (config?.subtype !== 'IDENTITY_PLATFORM') {
      return {
        ok: false,
        blocked: true,
        details: ['Identity Platform upgrade not done yet (step 4)'],
      };
    }
    const totp = readTotp(config);
    const ok =
      totp.enabled && totp.adjacentIntervals === EXPECTED.totpAdjacentIntervals && !totp.smsEnabled;
    return {
      ok,
      details: [
        `TOTP ${totp.enabled ? 'enabled' : 'not enabled'}, adjacent intervals ${totp.adjacentIntervals ?? 'unset'}`,
        `SMS second factor ${totp.smsEnabled ? 'ON (should be off)' : 'off'}`,
      ],
    };
  },
  async apply({ projectId }) {
    await patchAuthConfig(projectId, 'mfa', {
      mfa: {
        providerConfigs: [
          {
            state: 'ENABLED',
            totpProviderConfig: { adjacentIntervals: EXPECTED.totpAdjacentIntervals },
          },
        ],
      },
    });
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE);
}
