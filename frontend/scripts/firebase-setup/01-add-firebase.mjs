#!/usr/bin/env node
/**
 * Step 1. Make sure the Google Cloud project exists and has Firebase added.
 * GTIC creates the project itself (name, ID, folder, Owners). This script only adds Firebase
 * when the project was created in Google Cloud instead of the Firebase Console.
 */

import { execFileSync } from 'node:child_process';
import { googleApi, googleApiOrNull, waitForOperation } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/01-add-firebase.mjs --project <id> [--dry-run]

Checks that <id> exists and adds Firebase to it if needed. Never creates the
Google Cloud project; GTIC creates that in its own organization first.
`;

export const step = {
  number: 1,
  title: 'Project exists with Firebase added',
  where: 'Console (create project); Script (add Firebase)',
  async check({ projectId }) {
    const cloudProject = await googleApiOrNull(
      `https://cloudresourcemanager.googleapis.com/v1/projects/${projectId}`,
    );
    if (!cloudProject) {
      return {
        ok: false,
        details: [`Project ${projectId} not found. Create it first (Console).`],
        blocked: true,
      };
    }
    if (cloudProject.lifecycleState !== 'ACTIVE') {
      return {
        ok: false,
        details: [`Project state is ${cloudProject.lifecycleState}`],
        blocked: true,
      };
    }
    const details = [`Project ${projectId} exists (number ${cloudProject.projectNumber})`];
    let firebaseProject = null;
    try {
      firebaseProject = await googleApiOrNull(
        `https://firebase.googleapis.com/v1beta1/projects/${projectId}`,
        { quotaProject: projectId },
      );
    } catch {
      // Firebase Management API not enabled yet: Firebase has not been added.
    }
    if (firebaseProject?.state === 'ACTIVE') {
      details.push('Firebase is added');
      return { ok: true, details };
    }
    details.push('Firebase is not added yet');
    return { ok: false, details };
  },
  async apply({ projectId }) {
    execFileSync(
      'gcloud',
      ['services', 'enable', 'firebase.googleapis.com', '--project', projectId],
      {
        stdio: ['ignore', 'ignore', 'inherit'],
      },
    );
    const operation = await googleApi(
      `https://firebase.googleapis.com/v1beta1/projects/${projectId}:addFirebase`,
      { method: 'POST', body: {}, quotaProject: projectId },
    );
    await waitForOperation(`https://firebase.googleapis.com/v1beta1/${operation.name}`, {
      quotaProject: projectId,
    });
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE);
}
