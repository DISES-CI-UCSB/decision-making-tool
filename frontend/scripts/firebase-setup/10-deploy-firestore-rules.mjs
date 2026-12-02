#!/usr/bin/env node
/**
 * Step 10. Publish frontend/firestore.rules to the project's Firestore.
 *
 * Uses the Firebase Rules API directly so it always names its project. (`firebase deploy`
 * falls back to the default in .firebaserc, which is GTIC's hosting project.) The check
 * compares the published rules with the repo file, ignoring line endings and comment lines.
 */

import { googleApi, googleApiOrNull, readFirestoreRules } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/10-deploy-firestore-rules.mjs --project <id> [--dry-run]

Publishes frontend/firestore.rules when the live rules differ. Run
\`yarn test:firestore-rules\` first to test the file locally.
`;

const rulesApi = (projectId, suffix, options = {}) =>
  googleApi(`https://firebaserules.googleapis.com/v1/projects/${projectId}${suffix}`, {
    quotaProject: projectId,
    ...options,
  });

async function publishedRules(projectId) {
  const release = await googleApiOrNull(
    `https://firebaserules.googleapis.com/v1/projects/${projectId}/releases/cloud.firestore`,
    { quotaProject: projectId },
  );
  if (!release) return null;
  const ruleset = await googleApi(
    `https://firebaserules.googleapis.com/v1/${release.rulesetName}`,
    {
      quotaProject: projectId,
    },
  );
  return {
    content: ruleset.source?.files?.[0]?.content ?? '',
    updateTime: release.updateTime,
  };
}

const normalizeLineEndings = (text) => text.replace(/\r\n/g, '\n').trimEnd();
const withoutCommentLines = (text) =>
  normalizeLineEndings(text)
    .split('\n')
    .filter((line) => !line.trim().startsWith('//'))
    .join('\n');

export const step = {
  number: 10,
  title: 'Firestore rules match frontend/firestore.rules',
  where: 'Script',
  async check({ projectId }) {
    const [repoRules, live] = await Promise.all([readFirestoreRules(), publishedRules(projectId)]);
    if (!live) return { ok: false, details: ['No rules published yet'] };
    const identical = normalizeLineEndings(live.content) === normalizeLineEndings(repoRules);
    const sameLogic = withoutCommentLines(live.content) === withoutCommentLines(repoRules);
    let summary = 'Published rules differ from the repo file';
    if (identical) summary = 'Published rules equal the repo file';
    else if (sameLogic) summary = 'Published rules equal the repo file except for comment lines';
    return { ok: sameLogic, details: [summary, `Last published ${live.updateTime}`] };
  },
  async apply({ projectId }) {
    const content = await readFirestoreRules();
    const ruleset = await rulesApi(projectId, '/rulesets', {
      method: 'POST',
      body: { source: { files: [{ name: 'firestore.rules', content }] } },
    });
    const releaseName = `projects/${projectId}/releases/cloud.firestore`;
    const exists = await googleApiOrNull(`https://firebaserules.googleapis.com/v1/${releaseName}`, {
      quotaProject: projectId,
    });
    if (exists) {
      await rulesApi(projectId, '/releases/cloud.firestore', {
        method: 'PATCH',
        body: { release: { name: releaseName, rulesetName: ruleset.name } },
      });
    } else {
      await rulesApi(projectId, '/releases', {
        method: 'POST',
        body: { name: releaseName, rulesetName: ruleset.name },
      });
    }
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE);
}
