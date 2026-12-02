#!/usr/bin/env node
/**
 * Step 13. Make one person the first super-admin.
 *
 * The person must have signed in once with Google and set up an authenticator, which creates
 * their users/{uid} record. This script then sets role super-admin, tier 3, status active,
 * using the Firestore REST API as the gcloud account (an Owner). Firestore rules do not apply
 * to that account, which is why only an Owner can do this.
 */

import { googleApi, googleApiOrNull, readAuthConfig } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/13-bootstrap-super-admin.mjs --project <id> --email <person@domain> [--dry-run]

Refuses when the person has not signed in yet or has no authenticator. Afterward the
person signs out and back in with a code; the Admin console then opens.
`;

const SUPER_ADMIN_FIELDS = { role: 'super-admin', tier: 3, status: 'active' };

async function findAuthUser(projectId, email) {
  const result = await googleApi(
    `https://identitytoolkit.googleapis.com/v1/projects/${projectId}/accounts:lookup`,
    { method: 'POST', body: { email: [email] }, quotaProject: projectId },
  );
  return result.users?.[0] ?? null;
}

const userDocUrl = (projectId, uid) =>
  `https://firestore.googleapis.com/v1/projects/${projectId}/databases/(default)/documents/users/${uid}`;

function readField(doc, name) {
  const value = doc?.fields?.[name];
  if (!value) return undefined;
  return (
    value.stringValue ?? (value.integerValue !== undefined ? Number(value.integerValue) : undefined)
  );
}

function readEmail(values) {
  const email = values.email?.trim().toLowerCase();
  if (!email || !email.includes('@')) throw new Error('Pass --email <person@domain>.');
  return email;
}

export const step = {
  number: 13,
  title: 'First super-admin bootstrapped',
  where: 'Script (after the person signs in once)',
  async check({ projectId, values = {} }) {
    const email = readEmail(values);
    if (!(await readAuthConfig(projectId))) {
      return { ok: false, blocked: true, details: ['Authentication is not set up yet (step 4)'] };
    }
    const user = await findAuthUser(projectId, email);
    if (!user)
      return {
        ok: false,
        blocked: true,
        details: [`${email} has never signed in. Ask them to sign in once first.`],
      };
    const factors = user.mfaInfo?.length ?? 0;
    const doc = await googleApiOrNull(userDocUrl(projectId, user.localId), {
      quotaProject: projectId,
    });
    if (!doc)
      return {
        ok: false,
        blocked: true,
        details: [`${email} has no users/{uid} record yet. They must finish signing in.`],
      };
    const current = Object.fromEntries(
      Object.keys(SUPER_ADMIN_FIELDS).map((name) => [name, readField(doc, name)]),
    );
    const ok = Object.entries(SUPER_ADMIN_FIELDS).every(([name, value]) => current[name] === value);
    const details = [
      `${email}: role ${current.role}, tier ${current.tier}, status ${current.status}`,
      `Authenticators set up: ${factors}`,
    ];
    if (factors === 0)
      details.push(
        'No authenticator yet. The Admin console needs a code sign-in; ask them to set one up.',
      );
    return { ok: ok && factors > 0, details, uid: user.localId, factors };
  },
  async apply(context) {
    const state = await step.check(context);
    if (state.blocked) throw new Error(state.details.join(' '));
    if (state.factors === 0) throw new Error(state.details.at(-1));
    const { projectId } = context;
    const mask = ['role', 'tier', 'status', 'updatedAt', 'updatedBy']
      .map((field) => `updateMask.fieldPaths=${field}`)
      .join('&');
    await googleApi(`${userDocUrl(projectId, state.uid)}?${mask}&currentDocument.exists=true`, {
      method: 'PATCH',
      quotaProject: projectId,
      body: {
        fields: {
          role: { stringValue: SUPER_ADMIN_FIELDS.role },
          tier: { integerValue: String(SUPER_ADMIN_FIELDS.tier) },
          status: { stringValue: SUPER_ADMIN_FIELDS.status },
          updatedAt: { timestampValue: new Date().toISOString() },
          updatedBy: { stringValue: 'bootstrap-super-admin script' },
        },
      },
    });
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, { email: { type: 'string' } });
}
