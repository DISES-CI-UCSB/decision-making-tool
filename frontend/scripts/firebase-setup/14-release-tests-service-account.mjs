#!/usr/bin/env node
/**
 * Step 14. Create the test-only service account the release tests use on a tester's computer.
 * Same two roles as step 11: the tests create and delete throwaway users (Authentication) and
 * their Firestore records. This key never goes on a server.
 */

import { EXPECTED } from './lib/setup-client.mjs';
import { SERVICE_ACCOUNT_OPTIONS, serviceAccountStep } from './lib/service-account-step.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/14-release-tests-service-account.mjs --project <id> [--key-out <path>] [--dry-run]

Creates ${EXPECTED.testAdminServiceAccountId}@<id>.iam.gserviceaccount.com with exactly
${EXPECTED.serviceAccountRoles.join(' and ')}.
With --key-out it creates one key file at <path> (mode 600) on the tester's computer.
Point DMT_TEST_FIREBASE_ADMIN_KEY_FILE at that path. Never copy it to a server or the repo.
Only for a test project: skip this step on production.
`;

export const step = serviceAccountStep({
  number: 14,
  title: 'Release-tests service account with exactly two roles (test projects only)',
  accountId: EXPECTED.testAdminServiceAccountId,
  displayName: 'DISES release tests (test project only)',
  description:
    'Creates and deletes throwaway @dmt-test.invalid users for the release tests. Tester computer only.',
});

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, SERVICE_ACCOUNT_OPTIONS);
}
