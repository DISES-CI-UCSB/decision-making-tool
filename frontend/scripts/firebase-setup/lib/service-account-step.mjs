/**
 * Builds a step that creates one service account with exactly the two Firebase roles, and
 * optionally one key file. Steps 11 and 14 use it.
 *
 * The key is written by gcloud straight to the path you give, with file mode 600. Its contents
 * never pass through this script's output.
 */

import { execFileSync } from 'node:child_process';
import { chmodSync, existsSync } from 'node:fs';
import path from 'node:path';
import {
  EXPECTED,
  googleApi,
  googleApiOrNull,
  rolesOfMember,
  serviceAccountEmail,
} from './setup-client.mjs';

async function userManagedKeyCount(projectId, email) {
  const result = await googleApi(
    `https://iam.googleapis.com/v1/projects/${projectId}/serviceAccounts/${email}/keys?keyTypes=USER_MANAGED`,
  );
  return (result.keys ?? []).length;
}

/**
 * @param {{ number: number, title: string, accountId: string, displayName: string, description: string }} spec
 */
export function serviceAccountStep(spec) {
  return {
    number: spec.number,
    title: spec.title,
    where: 'Script',
    async check({ projectId, values = {} }) {
      const email = serviceAccountEmail(spec.accountId, projectId);
      const account = await googleApiOrNull(
        `https://iam.googleapis.com/v1/projects/${projectId}/serviceAccounts/${email}`,
      );
      if (!account) return { ok: false, details: [`${email} does not exist`] };
      const roles = await rolesOfMember(projectId, `serviceAccount:${email}`);
      const expected = [...EXPECTED.serviceAccountRoles].sort();
      const rolesMatch = JSON.stringify(roles) === JSON.stringify(expected);
      const keys = await userManagedKeyCount(projectId, email);
      const wantsKey = Boolean(values['key-out']);
      const details = [
        `${email} exists${account.disabled ? ' but is DISABLED' : ''}`,
        rolesMatch
          ? `Roles are exactly: ${expected.join(', ')}`
          : `Roles are ${roles.join(', ') || '(none)'}; expected exactly ${expected.join(', ')}`,
        `User-managed keys: ${keys}`,
      ];
      const keyDone = !wantsKey || existsSync(path.resolve(values['key-out']));
      if (wantsKey && !keyDone) details.push(`No key file at ${values['key-out']} yet`);
      return { ok: !account.disabled && rolesMatch && keyDone, details, email, roles, keys };
    },
    async apply(context) {
      const { projectId, values } = context;
      const email = serviceAccountEmail(spec.accountId, projectId);
      const state = await this.check(context);
      if (state.details[0].endsWith('does not exist')) {
        execFileSync(
          'gcloud',
          [
            'iam',
            'service-accounts',
            'create',
            spec.accountId,
            `--project=${projectId}`,
            `--display-name=${spec.displayName}`,
            `--description=${spec.description}`,
          ],
          { stdio: ['ignore', 'ignore', 'inherit'] },
        );
      }
      const current = state.roles ?? [];
      for (const role of EXPECTED.serviceAccountRoles) {
        if (current.includes(role)) continue;
        execFileSync(
          'gcloud',
          [
            'projects',
            'add-iam-policy-binding',
            projectId,
            `--member=serviceAccount:${email}`,
            `--role=${role}`,
            '--condition=None',
            '--quiet',
          ],
          { stdio: ['ignore', 'ignore', 'inherit'] },
        );
      }
      const extra = current.filter((role) => !EXPECTED.serviceAccountRoles.includes(role));
      if (extra.length) {
        throw new Error(
          `${email} also has ${extra.join(', ')}. Remove those roles in IAM by hand; this script never removes access.`,
        );
      }
      const keyOut = values['key-out'] ? path.resolve(values['key-out']) : '';
      if (keyOut && !existsSync(keyOut)) {
        execFileSync(
          'gcloud',
          [
            'iam',
            'service-accounts',
            'keys',
            'create',
            keyOut,
            `--iam-account=${email}`,
            `--project=${projectId}`,
          ],
          { stdio: ['ignore', 'ignore', 'inherit'] },
        );
        chmodSync(keyOut, 0o600);
      }
    },
  };
}

export const SERVICE_ACCOUNT_OPTIONS = { 'key-out': { type: 'string' } };
