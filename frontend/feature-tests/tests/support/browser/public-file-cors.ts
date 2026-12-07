import type { BrowserContext, Route } from '@playwright/test';
import { publicFilePrefixes } from '../downloads/regional-files.ts';

/**
 * Live-local tests serve this checkout's app on a random http://127.0.0.1:<port> origin, but the public file bucket's
 * CORS rule allows only the deployed site's origin (and http://localhost:4200). Without help, the browser blocks the
 * Runtime Catalog release index and every other public file, so the scenario finder never gets scenarios.
 * The page's public file requests are therefore fetched for real and handed back with `access-control-allow-origin: *`.
 * The bucket's real CORS rule stays covered by the deployed-site tests FBT-033, FBT-040, FBT-041, and FBT-042.
 * Private Layer Bucket addresses are never matched: a refused private file must not look readable.
 */

export const publicFileCorsHeaders: Record<string, string> = { 'access-control-allow-origin': '*' };

function isPublicFileAddress(url: URL): boolean {
  const address = `${url.origin}${url.pathname}`;
  return publicFilePrefixes().some((prefix) => address.startsWith(prefix));
}

async function answerPublicFileRequest(route: Route): Promise<void> {
  const request = route.request();
  if (request.method() === 'OPTIONS') {
    await route.fulfill({
      status: 204,
      headers: {
        ...publicFileCorsHeaders,
        'access-control-allow-methods': 'GET,HEAD,OPTIONS',
        'access-control-allow-headers':
          request.headers()['access-control-request-headers'] ?? 'range',
        'access-control-max-age': '600',
      },
    });
    return;
  }
  // Media elements (the welcome video) load without CORS; leave those large range requests to the browser.
  if (request.resourceType() === 'media') {
    await route.fallback();
    return;
  }
  try {
    const response = await route.fetch();
    await route.fulfill({
      response,
      headers: {
        ...response.headers(),
        ...publicFileCorsHeaders,
        'access-control-expose-headers': '*',
      },
    });
  } catch (error) {
    // A request still in flight when the page or test ends cannot be answered; that is not a test failure.
    const message = error instanceof Error ? error.message : String(error);
    if (!/closed|disposed|Test ended|Target page/i.test(message)) throw error;
  }
}

const contextsWithPublicFileCors = new WeakSet<BrowserContext>();

/**
 * Adds the CORS headers to public file responses for every page of the context. It is a context route, so a
 * page route the test installs (the catalog rewrite, signing-service stand-ins, file stand-ins) always runs first.
 * A page route that fulfills a public file itself, as the catalog rewrite does, adds `publicFileCorsHeaders` itself.
 */
export async function allowPublicFilesFromLocalApp(context: BrowserContext): Promise<void> {
  if (contextsWithPublicFileCors.has(context)) return;
  contextsWithPublicFileCors.add(context);
  await context.route(isPublicFileAddress, answerPublicFileRequest);
}
