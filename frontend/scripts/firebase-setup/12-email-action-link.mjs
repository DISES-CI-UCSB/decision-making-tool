#!/usr/bin/env node
/**
 * Step 12. Email action link (notification.sendEmail.callbackUri). Only Google Support can set it.
 *
 * Read-only. Shows the current value, says whether it points at the site's /auth/action page,
 * and prints the Support case text with this project's ID and number filled in.
 */

import { googleApi, readAuthConfig } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/12-email-action-link.mjs --project <id> --site <https://host> [--case-text]

Read-only. Compares the project's email action link with <site>/auth/action.
--case-text prints the Google Support case text ready to paste.
`;

// The Spanish case text is added after the English guide is approved (UCS-233).
function caseText({ projectId, projectNumber, actionUrl }) {
  return `Subject: Please set the email action link (notification.sendEmail.callbackUri) on project ${projectId}

Hello,

We operate Firebase project ${projectId} (project number ${projectNumber}) for
Parques Nacionales Naturales de Colombia. Billing is enabled and
Authentication is upgraded to Identity Platform.

Please set notification.sendEmail.callbackUri on this project to:

  ${actionUrl}

Why: our app uses TOTP multi-factor authentication. Firebase emails each
person a "you added 2-step verification" message with an undo link. Our
organization's email security scanners open that link automatically within
seconds. The default Firebase page applies the undo the moment it loads, so
the person's authenticator is removed before they see the email. Our page
at /auth/action asks for a click on a confirm button, so a scanner cannot
undo anything.

What we tried: setting this value in the Firebase Console and through the
Identity Toolkit API. Both return HTTP 400 EMAIL_TEMPLATE_UPDATE_NOT_ALLOWED.

Please also tell us whether this restriction can be lifted so that we can
change the value ourselves later, for example when the production host is
ready.

Thank you.
<NAME>, project Owner, <GTIC EMAIL>`;
}

function actionUrlFor(site) {
  if (!site)
    throw new Error(
      'Pass --site https://<host> (the site whose /auth/action page handles the emails).',
    );
  const url = new URL(site);
  if (url.protocol !== 'https:' && url.hostname !== 'localhost')
    throw new Error('--site must use https://');
  return `${url.origin}/auth/action`;
}

export const step = {
  number: 12,
  title: 'Email action link points at the site /auth/action page (Google Support sets it)',
  where: 'Google Support',
  readOnly: true,
  async check({ projectId, values = {} }) {
    const config = await readAuthConfig(projectId);
    if (!config) return { ok: false, details: ['Authentication is not set up yet (step 4)'] };
    const current = config.notification?.sendEmail?.callbackUri ?? '(unset)';
    const details = [`Current action link: ${current}`];
    if (!values.site) {
      details.push('Pass --site https://<host> to compare');
      return { ok: false, details };
    }
    const wanted = actionUrlFor(values.site);
    const ok = current === wanted;
    details.push(
      ok
        ? 'Matches the site /auth/action page'
        : `Wanted ${wanted}. File the Google Support case (--case-text).`,
    );
    if (values['case-text']) {
      const project = await googleApi(
        `https://cloudresourcemanager.googleapis.com/v1/projects/${projectId}`,
      );
      console.log(
        `\n----- Support case text -----\n${caseText({
          projectId,
          projectNumber: project.projectNumber,
          actionUrl: wanted,
        })}\n-----------------------------\n`,
      );
    }
    return { ok, details };
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, {
    site: { type: 'string' },
    'case-text': { type: 'boolean', default: false },
  });
}
