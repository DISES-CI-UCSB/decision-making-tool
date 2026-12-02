#!/usr/bin/env node
/**
 * Step 8. Register one Firebase web app and write its public config to a local file.
 *
 * Since 15 Oct 2026 Firebase creates the default Hosting site on demand. Its
 * <site>.firebaseapp.com domain becomes the web app's authDomain (the Google sign-in helper
 * pages), so this script makes sure that site exists before it registers the app.
 *
 * The web config is public (it ships in every browser build), but this script still writes it
 * to a gitignored file instead of the console, and shows the apiKey only as present or missing.
 */

import { writeFile } from 'node:fs/promises';
import path from 'node:path';
import {
  EXPECTED,
  FRONTEND_ROOT,
  googleApi,
  googleApiOrNull,
  waitForOperation,
} from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const DEFAULT_OUTPUT = '.env.firebase-web-config.local';

const USAGE = `
Usage: node scripts/firebase-setup/08-register-web-app.mjs --project <id> [--out <file>] [--dry-run]

Makes sure the default Hosting site exists, registers the web app "${EXPECTED.webAppDisplayName}"
if no web app exists, and writes the seven FIREBASE_* build values to
frontend/${DEFAULT_OUTPUT} (gitignored). Send that file's values to Spatial Lab.
`;

const firebaseApi = (projectId, suffix, options = {}) =>
  googleApi(`https://firebase.googleapis.com/v1beta1/projects/${projectId}${suffix}`, {
    quotaProject: projectId,
    ...options,
  });

async function defaultHostingSite(projectId) {
  const result = await googleApiOrNull(
    `https://firebasehosting.googleapis.com/v1beta1/projects/${projectId}/sites`,
    { quotaProject: projectId },
  );
  return (result?.sites ?? []).find((site) => site.type === 'DEFAULT_SITE') ?? null;
}

async function activeWebApps(projectId) {
  const result = await firebaseApi(projectId, '/webApps');
  return (result.apps ?? []).filter((app) => app.state === 'ACTIVE');
}

async function readWebConfig(projectId, appId) {
  return firebaseApi(projectId, `/webApps/${appId}/config`);
}

function toEnvValues(config) {
  const values = {};
  for (const [field, envName] of Object.entries(EXPECTED.webConfigEnvNames)) {
    values[envName] = config[field] ?? '';
  }
  return values;
}

export const step = {
  number: 8,
  title: 'One web app registered; build values written',
  where: 'Script',
  async check({ projectId, values = {} }) {
    const details = [];
    const site = await defaultHostingSite(projectId);
    details.push(
      site
        ? `Default Hosting site: ${new URL(site.defaultUrl).host}`
        : 'No default Hosting site yet',
    );
    const apps = await activeWebApps(projectId);
    if (apps.length === 0)
      return { ok: false, details: [...details, 'No web app registered'], site };
    if (apps.length > 1)
      details.push(
        `${apps.length} web apps exist; using the first (${apps[0].displayName ?? apps[0].appId})`,
      );

    const config = await readWebConfig(projectId, apps[0].appId);
    const env = toEnvValues(config);
    // The app uses neither Analytics nor Cloud Storage for Firebase, so a new project may leave
    // measurementId and storageBucket empty.
    const optional = new Set(['FIREBASE_MEASUREMENT_ID', 'FIREBASE_STORAGE_BUCKET']);
    const required = Object.entries(env).filter(([name]) => !optional.has(name));
    const empty = required.filter(([, value]) => !value).map(([name]) => name);
    details.push(`Web app: ${apps[0].displayName ?? '(no name)'}`);
    details.push(`FIREBASE_API_KEY: ${env.FIREBASE_API_KEY ? 'present' : 'MISSING'}`);
    for (const [name, value] of required) {
      if (name !== 'FIREBASE_API_KEY') details.push(`${name}: ${value || 'MISSING'}`);
    }
    for (const name of optional) details.push(`${name}: ${env[name] || '(none; optional)'}`);

    const outputPath = path.resolve(FRONTEND_ROOT, values.out ?? DEFAULT_OUTPUT);
    if (!values['dry-run']) {
      const lines = [
        `# Public Firebase web config for project ${projectId}. Not secret, but keep it out of git.`,
        ...Object.entries(env).map(([name, value]) => `${name}=${value}`),
        'GOOGLE_CLIENT_ID=',
        '',
      ];
      await writeFile(outputPath, lines.join('\n'), 'utf-8');
      details.push(`Wrote ${path.relative(process.cwd(), outputPath)}`);
    }
    return { ok: empty.length === 0 && Boolean(site), details, site };
  },
  async apply({ projectId }) {
    const site = await defaultHostingSite(projectId);
    if (!site) {
      await googleApi(
        `https://firebasehosting.googleapis.com/v1beta1/projects/${projectId}/sites?siteId=${projectId}`,
        { method: 'POST', body: {}, quotaProject: projectId },
      );
    }
    if ((await activeWebApps(projectId)).length === 0) {
      const operation = await firebaseApi(projectId, '/webApps', {
        method: 'POST',
        body: { displayName: EXPECTED.webAppDisplayName },
      });
      await waitForOperation(`https://firebase.googleapis.com/v1beta1/${operation.name}`, {
        quotaProject: projectId,
      });
    }
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, { out: { type: 'string' } });
}
