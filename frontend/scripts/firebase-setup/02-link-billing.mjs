#!/usr/bin/env node
/**
 * Step 2. Link a billing account (Blaze plan). Identity Platform's API upgrade needs billing.
 * Without --billing-account this only checks. GTIC chooses the billing account.
 */

import { execFileSync } from 'node:child_process';
import { fail } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/02-link-billing.mjs --project <id> [--billing-account <ACCOUNT_ID>] [--dry-run]

Checks that billing is linked and enabled. With --billing-account (for example
012345-6789AB-CDEF01) it links that account. Needs Billing Account User on the
billing account and Owner on the project. List accounts: gcloud billing accounts list
`;

function describeBilling(projectId) {
  try {
    const raw = execFileSync(
      'gcloud',
      ['billing', 'projects', 'describe', projectId, '--format=json'],
      { encoding: 'utf-8', stdio: ['ignore', 'pipe', 'pipe'] },
    );
    const info = JSON.parse(raw);
    return { enabled: info.billingEnabled === true, linked: Boolean(info.billingAccountName) };
  } catch {
    return { enabled: false, linked: false, unreadable: true };
  }
}

export const step = {
  number: 2,
  title: 'Billing linked (Blaze plan)',
  where: 'Console or Script',
  async check({ projectId }) {
    const billing = describeBilling(projectId);
    if (billing.enabled) return { ok: true, details: ['Billing is enabled'] };
    if (billing.unreadable) {
      return {
        ok: false,
        details: ['Could not read billing. Is the Cloud Billing API reachable and are you Owner?'],
      };
    }
    return {
      ok: false,
      details: [
        billing.linked
          ? 'A billing account is linked but billing is disabled (closed or suspended account)'
          : 'No billing account is linked',
      ],
    };
  },
  async apply({ projectId, values }) {
    const account = values['billing-account']?.trim();
    if (!account) {
      fail(
        'Pass --billing-account <ACCOUNT_ID>, or link billing in the Console (Billing > Link a billing account).',
      );
    }
    execFileSync(
      'gcloud',
      ['billing', 'projects', 'link', projectId, `--billing-account=${account}`],
      {
        stdio: ['ignore', 'ignore', 'inherit'],
      },
    );
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, { 'billing-account': { type: 'string' } });
}
