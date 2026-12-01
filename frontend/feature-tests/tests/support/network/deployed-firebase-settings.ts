import type { APIRequestContext } from '@playwright/test';
import { mapWithConcurrency } from '../downloads/bounded-concurrency.ts';

/**
 * Reads the Firebase web settings a deployed Angular build ships. The production build puts the environment object
 * (`firebase:{enabled:...,config:{apiKey,authDomain,projectId,...}}`) either in main-*.js or in one chunk that
 * main-*.js imports, so the reader fetches index.html, then main-*.js, then main's static chunk imports until one
 * holds that object. These are the public web settings every visitor downloads; nothing here is secret.
 */

export interface DeployedFirebaseSettings {
  projectId: string;
  authDomain: string;
  /** The script that held the settings, relative to the site, for the report. */
  sourceScript: string;
  /** How many scripts were fetched to find it. */
  scriptsRead: number;
}

const firebaseConfigBlock = /firebase:\{enabled:[^,]+,config:\{([^}]*)\}/;

function quotedField(block: string, field: string): string | null {
  return new RegExp(`${field}:"([^"]+)"`).exec(block)?.[1] ?? null;
}

/** The settings in one script, or null when it has no environment object. */
export function firebaseSettingsInScript(script: string): Pick<DeployedFirebaseSettings, 'projectId' | 'authDomain'> | null {
  const block = firebaseConfigBlock.exec(script)?.[1];
  if (!block) return null;
  const projectId = quotedField(block, 'projectId');
  const authDomain = quotedField(block, 'authDomain');
  return projectId && authDomain ? { projectId, authDomain } : null;
}

async function fetchText(request: APIRequestContext, url: string): Promise<string> {
  const response = await request.get(url);
  if (!response.ok()) throw new Error(`${url} returned ${response.status()}.`);
  return response.text();
}

export async function readDeployedFirebaseSettings(
  request: APIRequestContext,
  siteUrl: string,
  concurrency: number,
): Promise<DeployedFirebaseSettings> {
  const site = siteUrl.replace(/\/+$/, '');
  const indexHtml = await fetchText(request, `${site}/`);
  const mainScript = /<script[^>]*\ssrc="([^"]*main-[^"]+\.js)"/.exec(indexHtml)?.[1];
  if (!mainScript) throw new Error(`${site}/ names no main-*.js script.`);
  const main = await fetchText(request, new URL(mainScript, `${site}/`).href);
  const inMain = firebaseSettingsInScript(main);
  if (inMain) return { ...inMain, sourceScript: mainScript, scriptsRead: 1 };

  const chunks = [...new Set([...main.matchAll(/from"\.\/(chunk-[A-Za-z0-9_-]+\.js)"/g)].map(([, name]) => name))];
  const search: { found: DeployedFirebaseSettings | null; scriptsRead: number } = { found: null, scriptsRead: 1 };
  await mapWithConcurrency(chunks, concurrency, async (chunk) => {
    if (search.found) return;
    const script = await fetchText(request, `${site}/${chunk}`);
    search.scriptsRead += 1;
    const settings = firebaseSettingsInScript(script);
    if (settings && !search.found) search.found = { ...settings, sourceScript: chunk, scriptsRead: search.scriptsRead };
  });
  if (!search.found) {
    throw new Error(`No Firebase settings in ${mainScript} or the ${chunks.length} chunks it imports.`);
  }
  return search.found;
}
