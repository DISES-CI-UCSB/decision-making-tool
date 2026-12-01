/**
 * Shared helpers for the Firebase setup scripts (UCS-233).
 *
 * Every script:
 * - takes the target project with --project (never a default),
 * - supports --dry-run (reads only, prints what it would change),
 * - is safe to run again,
 * - never prints keys, tokens, or signed links.
 *
 * Credentials come from the gcloud CLI account (`gcloud auth login`). The access token stays in
 * memory and is never logged.
 */

import { execFileSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';

const TOKEN_LIFETIME_MS = 45 * 60 * 1000;
const OPERATION_POLL_MS = 2000;
const OPERATION_TIMEOUT_MS = 5 * 60 * 1000;

export const FRONTEND_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
export const FIRESTORE_RULES_PATH = path.join(FRONTEND_ROOT, 'firestore.rules');

/** Settings every GTIC project must match. Section 3 of the setup guide explains each one. */
export const EXPECTED = {
  totpAdjacentIntervals: 5,
  metricsApiServiceAccountId: 'dmt-metrics-api-firebase',
  testAdminServiceAccountId: 'dmt-release-tests-admin',
  serviceAccountRoles: ['roles/datastore.user', 'roles/firebaseauth.admin'],
  requiredApis: [
    'cloudresourcemanager.googleapis.com',
    'firebase.googleapis.com',
    'firebasehosting.googleapis.com',
    'firebaserules.googleapis.com',
    'firestore.googleapis.com',
    'iam.googleapis.com',
    'identitytoolkit.googleapis.com',
    'securetoken.googleapis.com',
    'serviceusage.googleapis.com',
  ],
  webAppDisplayName: 'dises-web-app',
  webConfigEnvNames: {
    apiKey: 'FIREBASE_API_KEY',
    authDomain: 'FIREBASE_AUTH_DOMAIN',
    projectId: 'FIREBASE_PROJECT_ID',
    storageBucket: 'FIREBASE_STORAGE_BUCKET',
    messagingSenderId: 'FIREBASE_MESSAGING_SENDER_ID',
    appId: 'FIREBASE_APP_ID',
    measurementId: 'FIREBASE_MEASUREMENT_ID',
  },
};

/**
 * Parses --project, --dry-run, --help, plus script-specific options.
 * @param {{ usage: string, options?: Record<string, {type: 'string' | 'boolean', multiple?: boolean}> }} spec
 */
export function readCommandLine({ usage, options = {} }) {
  const { values } = parseArgs({
    options: {
      project: { type: 'string' },
      'dry-run': { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
      ...options,
    },
    strict: true,
  });
  if (values.help) {
    console.log(usage.trim());
    process.exit(0);
  }
  const projectId = values.project?.trim();
  if (!projectId) {
    fail(`--project is required. Nothing defaults to a project.\n\n${usage.trim()}`);
  }
  if (!/^[a-z][a-z0-9-]{4,28}[a-z0-9]$/.test(projectId)) {
    fail(`"${projectId}" is not a valid Google Cloud project ID.`);
  }
  return { projectId, dryRun: values['dry-run'], values };
}

export function fail(message) {
  console.error(`✗ ${message}`);
  process.exit(1);
}

export const report = {
  ok: (message) => console.log(`✓ ${message}`),
  bad: (message) => console.log(`✗ ${message}`),
  todo: (message) => console.log(`• ${message}`),
  info: (message) => console.log(`  ${message}`),
};

let cachedToken = { value: '', fetchedAt: 0 };

function accessToken() {
  if (cachedToken.value && Date.now() - cachedToken.fetchedAt < TOKEN_LIFETIME_MS) {
    return cachedToken.value;
  }
  let value;
  try {
    value = execFileSync('gcloud', ['auth', 'print-access-token'], {
      encoding: 'utf-8',
      stdio: ['ignore', 'pipe', 'pipe'],
    }).trim();
  } catch {
    fail('gcloud could not give an access token. Run `gcloud auth login` and try again.');
  }
  cachedToken = { value, fetchedAt: Date.now() };
  return value;
}

/** The signed-in gcloud account email, or '' when nobody is signed in. */
export function activeGcloudAccount() {
  try {
    return execFileSync('gcloud', ['config', 'get-value', 'account'], {
      encoding: 'utf-8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
  } catch {
    return '';
  }
}

export class GoogleApiError extends Error {
  constructor(status, reason, url) {
    super(`HTTP ${status} ${reason} (${new URL(url).host})`);
    this.status = status;
    this.reason = reason;
  }
}

/**
 * Calls a Google REST API as the gcloud account. `quotaProject` bills the call to the target
 * project, which Identity Toolkit and Service Usage require for user credentials.
 */
export async function googleApi(url, { method = 'GET', body, quotaProject } = {}) {
  const headers = { Authorization: `Bearer ${accessToken()}` };
  if (quotaProject) headers['x-goog-user-project'] = quotaProject;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  const data = text ? safeJson(text) : {};
  if (!response.ok) {
    const reason = data?.error?.message || data?.error?.status || response.statusText;
    throw new GoogleApiError(response.status, reason, url);
  }
  return data;
}

/** Like googleApi, but returns null for 404 instead of throwing. */
export async function googleApiOrNull(url, options) {
  try {
    return await googleApi(url, options);
  } catch (error) {
    if (error instanceof GoogleApiError && error.status === 404) return null;
    throw error;
  }
}

/** Polls a long-running operation until done. `operationUrl` is the full GET URL. */
export async function waitForOperation(operationUrl, options) {
  const startedAt = Date.now();
  for (;;) {
    const operation = await googleApi(operationUrl, options);
    if (operation.done) {
      if (operation.error) {
        throw new Error(`Operation failed: ${operation.error.message ?? 'unknown error'}`);
      }
      return operation.response ?? {};
    }
    if (Date.now() - startedAt > OPERATION_TIMEOUT_MS) {
      throw new Error('Operation did not finish within 5 minutes. Run the script again.');
    }
    await new Promise((resolve) => setTimeout(resolve, OPERATION_POLL_MS));
  }
}

export async function readFirestoreRules() {
  return readFile(FIRESTORE_RULES_PATH, 'utf-8');
}

/** Identity Toolkit project config, or null when Authentication was never initialized. */
export async function readAuthConfig(projectId) {
  try {
    return await googleApi(
      `https://identitytoolkit.googleapis.com/admin/v2/projects/${projectId}/config`,
      { quotaProject: projectId },
    );
  } catch (error) {
    if (error instanceof GoogleApiError && /CONFIGURATION_NOT_FOUND/.test(error.reason)) {
      return null;
    }
    throw error;
  }
}

export async function patchAuthConfig(projectId, updateMask, body) {
  return googleApi(
    `https://identitytoolkit.googleapis.com/admin/v2/projects/${projectId}/config?updateMask=${updateMask}`,
    { method: 'PATCH', body, quotaProject: projectId },
  );
}

export function serviceAccountEmail(accountId, projectId) {
  return `${accountId}@${projectId}.iam.gserviceaccount.com`;
}

/** Roles granted to one member on the project. */
export async function rolesOfMember(projectId, member) {
  const policy = await googleApi(
    `https://cloudresourcemanager.googleapis.com/v1/projects/${projectId}:getIamPolicy`,
    { method: 'POST', body: { options: { requestedPolicyVersion: 3 } } },
  );
  return (policy.bindings ?? [])
    .filter((binding) => !binding.condition && (binding.members ?? []).includes(member))
    .map((binding) => binding.role)
    .sort();
}

/** Runs main and turns thrown errors into one readable line, never a stack with secrets. */
export function runScript(main) {
  main().catch((error) => {
    fail(error instanceof Error ? error.message : String(error));
  });
}

function safeJson(text) {
  try {
    return JSON.parse(text);
  } catch {
    return { raw: text.slice(0, 200) };
  }
}
