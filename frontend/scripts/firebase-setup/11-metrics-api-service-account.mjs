#!/usr/bin/env node
/**
 * Step 11. Create the Metrics API's own service account with exactly two roles.
 * The Metrics API uses it to check sign-in tokens and read user records.
 */

import { EXPECTED } from './lib/setup-client.mjs';
import { SERVICE_ACCOUNT_OPTIONS, serviceAccountStep } from './lib/service-account-step.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/11-metrics-api-service-account.mjs --project <id> [--key-out <path>] [--dry-run]

Creates ${EXPECTED.metricsApiServiceAccountId}@<id>.iam.gserviceaccount.com with exactly
${EXPECTED.serviceAccountRoles.join(' and ')}.
With --key-out it also creates one key file at <path> (mode 600) if none is there.
Write the key straight to the place the API server mounts it from, never into this repo.
The script never prints the key.
`;

export const step = serviceAccountStep({
  number: 11,
  title: 'Metrics API service account with exactly two roles',
  accountId: EXPECTED.metricsApiServiceAccountId,
  displayName: 'DISES Metrics API (Firebase)',
  description:
    'Verifies Firebase sign-in tokens and reads Firestore user records for the Metrics API.',
});

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, SERVICE_ACCOUNT_OPTIONS);
}
