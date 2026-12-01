#!/usr/bin/env node
/**
 * Read-only report of every setting in the Firebase setup guide. Changes nothing.
 * Exit code 0 when every checked step passes, 1 otherwise.
 */

import { readCommandLine, report, runScript } from './lib/setup-client.mjs';
import { printCheck } from './lib/step-runner.mjs';
import { step as prerequisites } from './00-check-prerequisites.mjs';
import { step as addFirebase } from './01-add-firebase.mjs';
import { step as billing } from './02-link-billing.mjs';
import { step as apis } from './03-enable-apis.mjs';
import { step as identityPlatform } from './04-upgrade-identity-platform.mjs';
import { step as signIn } from './05-google-sign-in.mjs';
import { step as totp } from './06-enable-totp.mjs';
import { step as domains } from './07-authorized-domains.mjs';
import { step as webApp } from './08-register-web-app.mjs';
import { step as firestore } from './09-create-firestore.mjs';
import { step as rules } from './10-deploy-firestore-rules.mjs';
import { step as metricsAccount } from './11-metrics-api-service-account.mjs';
import { step as actionLink } from './12-email-action-link.mjs';
import { step as superAdmin } from './13-bootstrap-super-admin.mjs';
import { step as testAccount } from './14-release-tests-service-account.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/verify-firebase-config.mjs --project <id> --kind <test|production>
         --site <https://host> [--domain <host> ...] [--super-admin <email>]

Read-only. Checks steps 0 to 14 and prints pass or fail for each.
  --kind test         expects Email/Password on and the release-tests service account
  --kind production   expects Email/Password off; skips the release-tests service account
  --site              the site whose /auth/action page the email link must use
  --domain            hosts that must be authorized (the --site host is always included)
  --super-admin       checks that this person is bootstrapped (step 13)
`;

runScript(async () => {
  const { projectId, values } = readCommandLine({
    usage: USAGE,
    options: {
      kind: { type: 'string' },
      site: { type: 'string' },
      domain: { type: 'string', multiple: true },
      'super-admin': { type: 'string' },
    },
  });
  const kind = values.kind;
  if (kind !== 'test' && kind !== 'production') {
    throw new Error('Pass --kind test or --kind production.');
  }
  if (!values.site) throw new Error('Pass --site https://<host>.');
  const siteHost = new URL(values.site).hostname;
  const domainList = [...new Set([siteHost, ...(values.domain ?? [])])];

  const checks = [
    [prerequisites, {}],
    [addFirebase, {}],
    [billing, {}],
    [apis, {}],
    [identityPlatform, {}],
    [signIn, { 'password-sign-in': kind === 'test' ? 'on' : 'off' }],
    [totp, {}],
    [domains, { domain: domainList }],
    [webApp, { 'dry-run': true }],
    [firestore, {}],
    [rules, {}],
    [metricsAccount, {}],
    [actionLink, { site: values.site }],
  ];
  if (values['super-admin']) checks.push([superAdmin, { email: values['super-admin'] }]);
  if (kind === 'test') checks.push([testAccount, {}]);

  let failures = 0;
  for (const [step, stepValues] of checks) {
    let result;
    try {
      result = await step.check({ projectId, dryRun: true, values: stepValues });
    } catch (error) {
      result = {
        ok: false,
        details: [`Check failed: ${error instanceof Error ? error.message : error}`],
      };
    }
    printCheck(step, result);
    if (!result.ok) failures += 1;
  }
  if (!values['super-admin']) report.todo('Step 13 not checked: pass --super-admin <email>.');

  console.log('');
  if (failures === 0) report.ok(`${projectId}: every checked setting matches the guide.`);
  else report.bad(`${projectId}: ${failures} step(s) need attention.`);
  process.exit(failures === 0 ? 0 : 1);
});
