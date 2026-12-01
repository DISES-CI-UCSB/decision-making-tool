#!/usr/bin/env node
/**
 * Step 0. Check tools, sign-in, permissions, billing, and the service-account key policy.
 * Read-only. Lists what is missing; changes nothing.
 */

import { execFileSync } from 'node:child_process';
import { activeGcloudAccount, googleApi, GoogleApiError } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/00-check-prerequisites.mjs --project <id>

Read-only. Checks Node, gcloud, the signed-in account, the permissions the setup
needs on <id>, billing, and whether the organization blocks service-account keys.
`;

/** Permissions the later steps need. Owner has all of them. */
const NEEDED_PERMISSIONS = [
  'resourcemanager.projects.get',
  'resourcemanager.projects.getIamPolicy',
  'resourcemanager.projects.setIamPolicy',
  'resourcemanager.projects.createBillingAssignment',
  'serviceusage.services.enable',
  'firebase.projects.update',
  'firebaseauth.configs.create',
  'firebaseauth.configs.update',
  'datastore.databases.create',
  'firebaserules.rulesets.create',
  'firebaserules.releases.update',
  'iam.serviceAccounts.create',
  'iam.serviceAccountKeys.create',
];

function commandVersion(command, args) {
  try {
    return execFileSync(command, args, { encoding: 'utf-8', stdio: ['ignore', 'pipe', 'ignore'] })
      .split('\n')[0]
      .trim();
  } catch {
    return '';
  }
}

function billingEnabled(projectId) {
  try {
    const value = execFileSync(
      'gcloud',
      ['billing', 'projects', 'describe', projectId, '--format=value(billingEnabled)'],
      { encoding: 'utf-8', stdio: ['ignore', 'pipe', 'pipe'] },
    ).trim();
    return value.toLowerCase() === 'true' ? 'yes' : 'no';
  } catch {
    return 'unknown';
  }
}

async function keyCreationBlocked(projectId) {
  const constraints = [
    'constraints/iam.disableServiceAccountKeyCreation',
    'constraints/iam.managed.disableServiceAccountKeyCreation',
  ];
  const blocked = [];
  for (const constraint of constraints) {
    try {
      const policy = await googleApi(
        `https://cloudresourcemanager.googleapis.com/v1/projects/${projectId}:getEffectiveOrgPolicy`,
        { method: 'POST', body: { constraint } },
      );
      if (policy.booleanPolicy?.enforced) blocked.push(constraint.replace('constraints/', ''));
    } catch {
      // A constraint unknown to this API version is not enforced through it.
    }
  }
  return blocked;
}

export const step = {
  number: 0,
  title: 'Prerequisites',
  where: 'Script (read-only)',
  readOnly: true,
  async check({ projectId }) {
    const details = [];
    let ok = true;

    const nodeMajor = Number(process.versions.node.split('.')[0]);
    if (nodeMajor >= 22) details.push(`Node ${process.versions.node}`);
    else {
      ok = false;
      details.push(`Node ${process.versions.node}: needs 22 or newer`);
    }

    const gcloud = commandVersion('gcloud', ['--version']);
    if (gcloud) details.push(gcloud);
    else {
      ok = false;
      details.push('gcloud is not installed: https://cloud.google.com/sdk/docs/install');
    }

    const account = activeGcloudAccount();
    if (account) details.push(`Signed in to gcloud as ${account}`);
    else {
      ok = false;
      details.push('Nobody is signed in to gcloud: run `gcloud auth login`');
      return { ok, details };
    }

    let granted = [];
    try {
      const result = await googleApi(
        `https://cloudresourcemanager.googleapis.com/v1/projects/${projectId}:testIamPermissions`,
        { method: 'POST', body: { permissions: NEEDED_PERMISSIONS } },
      );
      granted = result.permissions ?? [];
    } catch (error) {
      ok = false;
      const reason = error instanceof GoogleApiError ? error.message : String(error);
      details.push(
        `Cannot read project ${projectId}: ${reason}. Check the ID and that you are an Owner.`,
      );
      return { ok, details };
    }
    const missing = NEEDED_PERMISSIONS.filter((permission) => !granted.includes(permission));
    if (missing.length === 0)
      details.push(`${account} has every permission the setup needs (Owner covers them)`);
    else {
      ok = false;
      details.push(`Missing permissions on ${projectId} (ask for Owner): ${missing.join(', ')}`);
    }

    // Informational only: step 2 links billing, so a fresh project fails this until then.
    const billing = billingEnabled(projectId);
    if (billing === 'yes') details.push('Billing is linked (Blaze plan)');
    else if (billing === 'no') details.push('Billing is not enabled yet: step 2 links it');
    else details.push('Could not read billing yet: step 2 checks it again');

    const blocked = await keyCreationBlocked(projectId);
    if (blocked.length === 0) details.push('Service-account key creation is allowed');
    else {
      details.push(
        `Organization policy blocks key creation (${blocked.join(', ')}). Step 11 needs an exception for one service account.`,
      );
      ok = false;
    }

    return { ok, details };
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE);
}
