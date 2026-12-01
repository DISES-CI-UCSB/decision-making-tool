import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/**
 * Test Target Profiles (provisional name): named deployments the release tests can point at, read from
 * frontend/feature-tests/test-targets.json. Choose one with DMT_TEST_TARGET; every DMT_TEST_* variable still
 * overrides the matching profile value.
 */

export const testTargetsFile = fileURLToPath(new URL('../../../test-targets.json', import.meta.url));
const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../../..');
const bucketOrigin = 'https://storage.googleapis.com';

export interface HostRule {
  /** Exact host name, or `*.example.com` for any subdomain of example.com. */
  host: string;
  /** Only addresses whose path starts with this prefix match, for example a bucket name on storage.googleapis.com. */
  pathPrefix?: string;
  purpose: string;
}

export interface NetworkAllowlist {
  dataHosts: HostRule[];
  approvedThirdPartyHosts: HostRule[];
  forbiddenHosts: HostRule[];
}

export interface TestObjectKeys {
  national: string;
  orinoquia: string;
  ejeCafetero: string;
  unlisted: string;
}

export interface FirebaseWebConfig {
  apiKey: string;
  authDomain: string;
  projectId: string;
}

export interface TestTargetProfile {
  description: string;
  /** null means the test runner's local page server. */
  siteUrl: string | null;
  apiUrl: string;
  publicBucket: string;
  privateBucket: string;
  catalogReleaseIndexUrl: string;
  /** The Firebase project the site signs in with today. Tests create throwaway users there. */
  currentFirebase: FirebaseWebConfig;
  /** The Firebase project the site should eventually use; null while it does not exist yet. */
  expectedFirebaseProjectId: string | null;
  firebaseNote?: string;
  /** Path only. `{backendDir}` is the backend checkout; other relative paths start at the repository root. */
  firebaseAdminKeyFile: string;
  testObjects: TestObjectKeys;
  networkAllowlist: NetworkAllowlist;
}

export interface TestTargetProfilesFile {
  defaultProfile: string;
  profiles: Record<string, TestTargetProfile>;
}

/** One profile with every DMT_TEST_* override applied. */
export interface ResolvedTestTarget {
  name: string;
  description: string;
  siteUrl: string;
  /** True when the site is the test runner's local page server. */
  usesLocalSite: boolean;
  apiUrl: string;
  privateBucket: string;
  /** Public file bucket prefix: origin plus bucket name, no trailing slash. */
  publicBlobHost: string;
  catalogReleaseIndexUrl: string;
  firebaseWebConfig: FirebaseWebConfig;
  expectedFirebaseProjectId: string | null;
  firebaseNote: string | null;
  firebaseAdminKeyFile: string;
  backendDirectory: string;
  testObjects: TestObjectKeys;
  networkAllowlist: NetworkAllowlist;
}

type Environment = Record<string, string | undefined>;

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isText(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isHttpUrl(value: unknown): boolean {
  if (!isText(value)) return false;
  try {
    return ['http:', 'https:'].includes(new URL(value).protocol);
  } catch {
    return false;
  }
}

function hostRuleErrors(rules: unknown, where: string): string[] {
  if (!Array.isArray(rules)) return [`${where} must be a list.`];
  return rules.flatMap((rule, index) => {
    const at = `${where}[${index}]`;
    if (!isObject(rule)) return [`${at} must be an object.`];
    const errors: string[] = [];
    if (!isText(rule.host)) errors.push(`${at}.host is missing.`);
    if (!isText(rule.purpose)) errors.push(`${at}.purpose is missing.`);
    if (rule.pathPrefix !== undefined && !(isText(rule.pathPrefix) && rule.pathPrefix.startsWith('/'))) {
      errors.push(`${at}.pathPrefix must start with /.`);
    }
    return errors;
  });
}

function profileErrors(name: string, profile: unknown): string[] {
  const at = `Profile ${name}`;
  if (!isObject(profile)) return [`${at} must be an object.`];
  const errors: string[] = [];
  for (const field of ['description', 'publicBucket', 'privateBucket', 'firebaseAdminKeyFile']) {
    if (!isText(profile[field])) errors.push(`${at} is missing ${field}.`);
  }
  if (profile.siteUrl !== null && !isHttpUrl(profile.siteUrl)) {
    errors.push(`${at} siteUrl must be an http(s) address, or null for the local page server.`);
  }
  for (const field of ['apiUrl', 'catalogReleaseIndexUrl']) {
    if (!isHttpUrl(profile[field])) errors.push(`${at} ${field} must be an http(s) address.`);
  }
  if (profile.expectedFirebaseProjectId !== null && !isText(profile.expectedFirebaseProjectId)) {
    errors.push(`${at} expectedFirebaseProjectId must be a project id or null.`);
  }
  if (profile.firebaseNote !== undefined && typeof profile.firebaseNote !== 'string') {
    errors.push(`${at} firebaseNote must be text.`);
  }
  const firebase = profile.currentFirebase;
  for (const field of ['projectId', 'authDomain', 'apiKey']) {
    if (!isObject(firebase) || !isText(firebase[field])) errors.push(`${at} is missing currentFirebase.${field}.`);
  }
  const objects = profile.testObjects;
  for (const field of ['national', 'orinoquia', 'ejeCafetero', 'unlisted']) {
    if (!isObject(objects) || !isText(objects[field])) errors.push(`${at} is missing testObjects.${field}.`);
  }
  const allowlist = profile.networkAllowlist;
  if (!isObject(allowlist)) {
    errors.push(`${at} is missing networkAllowlist.`);
  } else {
    for (const field of ['dataHosts', 'approvedThirdPartyHosts', 'forbiddenHosts']) {
      errors.push(...hostRuleErrors(allowlist[field], `${at} networkAllowlist.${field}`));
    }
  }
  return errors;
}

/** Every problem with a profiles file, as readable sentences. An empty list means it is valid. */
export function validateTestTargetProfiles(data: unknown): string[] {
  if (!isObject(data)) return ['The test targets file must hold a JSON object.'];
  if (!isObject(data.profiles) || Object.keys(data.profiles).length === 0) {
    return ['The test targets file has no profiles.'];
  }
  const errors = Object.entries(data.profiles).flatMap(([name, profile]) => profileErrors(name, profile));
  if (!isText(data.defaultProfile) || !(data.defaultProfile in data.profiles)) {
    errors.push(`defaultProfile must name one of the profiles: ${Object.keys(data.profiles).join(', ')}.`);
  }
  return errors;
}

export function loadTestTargetProfiles(file: string = testTargetsFile): TestTargetProfilesFile {
  const data = JSON.parse(readFileSync(file, 'utf8')) as unknown;
  const errors = validateTestTargetProfiles(data);
  if (errors.length) throw new Error(`${file} is not a valid test targets file:\n${errors.join('\n')}`);
  return data as TestTargetProfilesFile;
}

function withoutTrailingSlash(url: string): string {
  return url.replace(/\/+$/, '');
}

function hostOf(url: string): string | null {
  try {
    return new URL(url).hostname;
  } catch {
    return null;
  }
}

/** Adds a data host for an overridden site or API address, so a preview deployment is not reported as unknown. */
function withOverrideHosts(allowlist: NetworkAllowlist, urls: string[]): NetworkAllowlist {
  const extra = urls
    .map(hostOf)
    .filter((host): host is string => host !== null)
    .filter((host) => !allowlist.dataHosts.some((rule) => rule.host === host && !rule.pathPrefix))
    .map((host) => ({ host, purpose: 'Set by an environment override' }));
  return { ...allowlist, dataHosts: [...allowlist.dataHosts, ...extra] };
}

export interface ResolveTestTargetOptions {
  /** Defaults to process.env. DMT_TEST_TARGET picks the profile; other DMT_TEST_* variables override values. */
  environment?: Environment;
  profiles?: TestTargetProfilesFile;
  /** Address of the test runner's local page server, used when a profile's siteUrl is null. */
  localSiteUrl?: string;
}

export function resolveTestTarget(options: ResolveTestTargetOptions = {}): ResolvedTestTarget {
  const env = options.environment ?? process.env;
  const profiles = options.profiles ?? loadTestTargetProfiles();
  const name = env.DMT_TEST_TARGET?.trim() || profiles.defaultProfile;
  const profile = profiles.profiles[name];
  if (!profile) {
    throw new Error(
      `Unknown test target "${name}". Valid targets: ${Object.keys(profiles.profiles).join(', ')}.`,
    );
  }

  const backendDirectory = env.DMT_TEST_BACKEND_DIR ?? path.join(repositoryRoot, 'backend');
  const profileKeyFile = profile.firebaseAdminKeyFile.startsWith('{backendDir}')
    ? path.join(backendDirectory, profile.firebaseAdminKeyFile.slice('{backendDir}'.length))
    : path.resolve(repositoryRoot, profile.firebaseAdminKeyFile);
  const localSiteUrl = options.localSiteUrl ?? `http://127.0.0.1:${env.TNC_TEST_PORT ?? '4177'}`;
  const usesLocalSite = !env.DMT_TEST_APP_URL && profile.siteUrl === null;
  const siteUrl = withoutTrailingSlash(env.DMT_TEST_APP_URL ?? profile.siteUrl ?? localSiteUrl);
  const apiUrl = withoutTrailingSlash(env.DMT_TEST_SERVICE_URL ?? profile.apiUrl);

  return {
    name,
    description: profile.description,
    siteUrl,
    usesLocalSite,
    apiUrl,
    privateBucket: env.DMT_TEST_GCS_BUCKET ?? profile.privateBucket,
    publicBlobHost: withoutTrailingSlash(
      env.DMT_TEST_PUBLIC_BLOB_HOST ?? `${bucketOrigin}/${profile.publicBucket}`,
    ),
    catalogReleaseIndexUrl: env.DMT_TEST_CATALOG_RELEASE_INDEX_URL ?? profile.catalogReleaseIndexUrl,
    // Test-only: these change the Firebase project the tests' own clients use (throwaway users, Firestore
    // records). They never change the web app's build, which keeps its configured Firebase project.
    firebaseWebConfig: {
      apiKey: env.DMT_TEST_FIREBASE_API_KEY ?? profile.currentFirebase.apiKey,
      authDomain: env.DMT_TEST_FIREBASE_AUTH_DOMAIN ?? profile.currentFirebase.authDomain,
      projectId: env.DMT_TEST_FIREBASE_PROJECT_ID ?? profile.currentFirebase.projectId,
    },
    expectedFirebaseProjectId: profile.expectedFirebaseProjectId,
    firebaseNote: profile.firebaseNote ?? null,
    firebaseAdminKeyFile: env.DMT_TEST_FIREBASE_ADMIN_KEY_FILE ?? profileKeyFile,
    backendDirectory,
    testObjects: {
      national: env.DMT_TEST_NATIONAL_OBJECT ?? profile.testObjects.national,
      orinoquia: env.DMT_TEST_ORINOQUIA_OBJECT ?? profile.testObjects.orinoquia,
      ejeCafetero: env.DMT_TEST_EJE_CAFETERO_OBJECT ?? profile.testObjects.ejeCafetero,
      unlisted: env.DMT_TEST_UNLISTED_OBJECT ?? profile.testObjects.unlisted,
    },
    networkAllowlist: withOverrideHosts(
      profile.networkAllowlist,
      [env.DMT_TEST_APP_URL, env.DMT_TEST_SERVICE_URL].filter((url): url is string => Boolean(url)),
    ),
  };
}

/** One line for the start of a run. Holds no secret: names, site, and API only. */
export function testTargetSummaryLine(target: ResolvedTestTarget): string {
  const site = target.usesLocalSite ? `${target.siteUrl} (local page server)` : target.siteUrl;
  return `Test target: ${target.name}. Site: ${site}. API: ${target.apiUrl}.`;
}
