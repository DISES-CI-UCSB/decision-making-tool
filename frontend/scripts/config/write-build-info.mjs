import { execFileSync } from 'node:child_process';
import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/**
 * Writes /version.json into the built site so a live check can confirm which commit, catalog release
 * and Metrics API a deployed site runs (`curl <site>/version.json`).
 * CI provides GITHUB_SHA (Gitea Actions sets it too); a local build falls back to the checkout's HEAD.
 * The catalog release index and API come from the environment file this build compiled
 * (write-production-environment.mjs writes it just before `ng build`).
 */
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const builtSiteRoot = path.resolve(__dirname, '../../dist/eco-plan/browser');
const productionEnvironmentPath = path.resolve(__dirname, '../../src/environments/environment.production.ts');

function readCommit() {
  const fromCi = process.env.GITHUB_SHA?.trim();
  if (fromCi) return fromCi;
  try {
    return execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf-8' }).trim();
  } catch {
    return 'unknown';
  }
}

async function readCompiledEnvironment() {
  let source = '';
  try {
    source = await readFile(productionEnvironmentPath, 'utf-8');
  } catch {
    return { catalogReleaseIndexUrl: null, catalogRelease: null, metricsApiBaseUrl: null };
  }
  const field = (name) => source.match(new RegExp(`${name}:\\s*(['"])(.*?)\\1`))?.[2] || null;
  const catalogReleaseIndexUrl = field('catalogReleaseIndexBlobUrl');
  // ".../catalog-releases/3.8.0-test-site-stage-b/catalog-release-index.json" -> "3.8.0-test-site-stage-b"
  const catalogRelease = catalogReleaseIndexUrl?.match(/catalog-releases\/([^/]+)\//)?.[1] ?? null;
  return { catalogReleaseIndexUrl, catalogRelease, metricsApiBaseUrl: field('metricsApiBaseUrl') };
}

const buildInfo = { commit: readCommit(), builtAt: new Date().toISOString(), ...(await readCompiledEnvironment()) };
await writeFile(path.join(builtSiteRoot, 'version.json'), `${JSON.stringify(buildInfo, null, 2)}\n`, 'utf-8');
console.log(`[write-build-info] version.json commit ${buildInfo.commit} catalog ${buildInfo.catalogRelease}`);
