#!/usr/bin/env node
/**
 * Step 5. Google sign-in on; Email/Password only on test projects.
 *
 * Turning on the Google provider needs an OAuth web client, which only the Firebase Console
 * creates for you ("Web client (auto created by Google Service)"). So this script checks the
 * Google provider and only changes the Email/Password provider.
 */

import { patchAuthConfig, readAuthConfig, googleApiOrNull } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/05-google-sign-in.mjs --project <id> --password-sign-in <on|off> [--dry-run]

Checks that Google sign-in is enabled (turn it on in the Console first:
Authentication > Sign-in method > Google). Sets the Email/Password provider:
  on   for a test project (the release tests sign throwaway users in with a password)
  off  for a production project
`;

async function googleProviderEnabled(projectId) {
  const google = await googleApiOrNull(
    `https://identitytoolkit.googleapis.com/admin/v2/projects/${projectId}/defaultSupportedIdpConfigs/google.com`,
    { quotaProject: projectId },
  );
  return Boolean(google?.enabled && google?.clientId);
}

function wantedPasswordSignIn(values) {
  const value = values['password-sign-in']?.trim().toLowerCase();
  if (value === 'on') return true;
  if (value === 'off') return false;
  return undefined;
}

export const step = {
  number: 5,
  title: 'Google sign-in on; Email/Password matches the project type',
  where: 'Console (Google); Script (Email/Password)',
  async check({ projectId, values = {} }) {
    const config = await readAuthConfig(projectId);
    if (!config) {
      return { ok: false, blocked: true, details: ['Authentication is not set up yet (step 4)'] };
    }
    const details = [];
    let ok = true;

    if (await googleProviderEnabled(projectId)) details.push('Google provider is enabled');
    else {
      ok = false;
      details.push(
        'Google provider is off. Console: Authentication > Sign-in method > Add new provider > Google > Enable, pick a support email, Save.',
      );
    }

    const passwordOn =
      config.signIn?.email?.enabled === true && config.signIn?.email?.passwordRequired !== false;
    const wanted = wantedPasswordSignIn(values);
    if (wanted === undefined) {
      details.push(
        `Email/Password provider is ${passwordOn ? 'on' : 'off'} (pass --password-sign-in on|off to set it)`,
      );
    } else if (wanted === passwordOn) {
      details.push(
        `Email/Password provider is ${passwordOn ? 'on (test project)' : 'off (production project)'}`,
      );
    } else {
      ok = false;
      details.push(
        `Email/Password provider is ${passwordOn ? 'on' : 'off'}; wanted ${wanted ? 'on' : 'off'}`,
      );
    }
    return { ok, details, googleOn: details[0].startsWith('Google provider is enabled') };
  },
  async apply(context) {
    const wanted = wantedPasswordSignIn(context.values);
    if (wanted === undefined) {
      throw new Error('Pass --password-sign-in on (test project) or off (production project).');
    }
    await patchAuthConfig(context.projectId, 'signIn.email', {
      signIn: { email: { enabled: wanted, passwordRequired: true } },
    });
    const { googleOn } = await step.check(context);
    if (!googleOn) {
      throw new Error(
        'Email/Password is set, but Google sign-in is still off. Turn it on in the Console, then run this again.',
      );
    }
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, { 'password-sign-in': { type: 'string' } });
}
