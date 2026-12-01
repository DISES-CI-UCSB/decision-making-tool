#!/usr/bin/env node
/**
 * Step 7. Add the hosts that open the Google sign-in popup to Authorized domains.
 * Only adds; never removes a domain someone else added.
 */

import { googleApiOrNull, patchAuthConfig, readAuthConfig } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/07-authorized-domains.mjs --project <id> --domain <host> [--domain <host> ...] [--dry-run]

Example for the GTIC test project:
  --domain test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost
Hosts only: no https://, no path. Add the production host when it exists.
Leave localhost off a production project. The default Hosting site's
<site>.firebaseapp.com and <site>.web.app are always added (sign-in helper pages).
`;

function normalizeDomains(rawDomains = []) {
  return rawDomains.map((domain) => {
    const host = domain.trim().toLowerCase();
    if (!/^[a-z0-9.-]+$/.test(host)) {
      throw new Error(`"${domain}" is not a bare host name. Drop https:// and any path.`);
    }
    return host;
  });
}

/**
 * The default Hosting site's two hosts. <site>.firebaseapp.com is the web app's authDomain,
 * which serves the Google sign-in helper pages, so it must be authorized too. Enabling the
 * Identity Toolkit API (step 3) creates the default site.
 */
async function signInHelperHosts(projectId) {
  const result = await googleApiOrNull(
    `https://firebasehosting.googleapis.com/v1beta1/projects/${projectId}/sites`,
    { quotaProject: projectId },
  );
  const site = (result?.sites ?? []).find((candidate) => candidate.type === 'DEFAULT_SITE');
  if (!site) return [];
  const siteId = site.name.split('/').pop();
  return [`${siteId}.firebaseapp.com`, `${siteId}.web.app`];
}

export const step = {
  number: 7,
  title: 'Authorized domains include every host that opens the sign-in popup',
  where: 'Script or Console',
  async check({ projectId, values = {} }) {
    const config = await readAuthConfig(projectId);
    if (!config) {
      return { ok: false, blocked: true, details: ['Authentication is not set up yet (step 4)'] };
    }
    const listed = new Set(config.authorizedDomains ?? []);
    const named = normalizeDomains(values.domain);
    const wanted = [...new Set([...named, ...(await signInHelperHosts(projectId))])];
    const missing = wanted.filter((domain) => !listed.has(domain));
    const details = [`Listed: ${[...listed].join(', ') || '(none)'}`];
    if (wanted.length === named.length) {
      details.push('No default Hosting site yet. After step 8 creates it, run this step again.');
    }
    if (named.length === 0)
      details.push('Pass --domain <host> to name the hosts that must be listed');
    if (missing.length) details.push(`Missing: ${missing.join(', ')}`);
    return { ok: named.length > 0 && missing.length === 0, details, listed: [...listed], wanted };
  },
  async apply(context) {
    const { listed, wanted } = await step.check(context);
    if (normalizeDomains(context.values.domain).length === 0) {
      throw new Error('Pass at least one --domain <host>.');
    }
    const merged = [...new Set([...(listed ?? []), ...wanted])];
    await patchAuthConfig(context.projectId, 'authorizedDomains', { authorizedDomains: merged });
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, { domain: { type: 'string', multiple: true } });
}
