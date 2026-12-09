import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  PUBLIC_BLOB_HOST,
  RUNTIME_CATALOG_RELEASE_INDEX_BLOB_URL,
} from '../../../shared/runtime-manifest.constants.mjs';
import {
  loadTestTargetProfiles,
  resolveTestTarget,
  validateTestTargetProfiles,
  type TestTargetProfilesFile,
} from '../support/targets/test-target-profile';

const repositoryRoot = path.resolve(import.meta.dirname, '../../../..');
const profiles = loadTestTargetProfiles();
const resolve = (environment: Record<string, string>) =>
  resolveTestTarget({ environment, profiles, localSiteUrl: 'http://127.0.0.1:4177' });

describe('SST-003', () => {
  it('Choosing a test target by name loads that deployment\'s addresses, lets each environment variable override them, and stops with the valid names when the name is unknown or a profile is incomplete.', () => {
    expect(validateTestTargetProfiles(profiles)).toEqual([]);
    expect(Object.keys(profiles.profiles)).toEqual(['vercel-staging', 'gtic-test', 'local']);

    // No target: the values the tests used before profiles existed.
    const staging = resolve({});
    expect(staging).toMatchObject({
      name: 'vercel-staging',
      siteUrl: 'https://decision-making-tool-tau.vercel.app',
      apiUrl: 'https://api.decision-making-support-tool.xyz',
      privateBucket: 'pnn-priorizando-la-naturaleza',
      publicBlobHost: PUBLIC_BLOB_HOST,
      // Stays on catalog 3.7.1 while the live Vercel site (built from main) loads 3.7.1, even though this
      // checkout's app already loads 3.8.0. Switch it when main moves to 3.8.0.
      catalogReleaseIndexUrl:
        'https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/catalog-releases/3.7.1/catalog-release-index.json',
      firebaseWebConfig: { projectId: 'dises-decision-making-tool' },
      firebaseAdminKeyFile: path.join(
        repositoryRoot,
        'backend/secrets/dises-decision-making-tool-firebase-adminsdk-fbsvc-e3654dc485.json',
      ),
      testObjects: {
        national: 'inputs/reference/ramsar/v0.1.0/ramsar.geojson',
        unlisted: 'releases/catalog-v3-7-1/manifest.json',
      },
    });

    const gtic = resolve({ DMT_TEST_TARGET: 'gtic-test' });
    expect(gtic).toMatchObject({
      name: 'gtic-test',
      siteUrl: 'https://test-priorizandolanaturaleza.parquesnacionales.gov.co',
      apiUrl: 'https://test-priorizandolanaturaleza-api.parquesnacionales.gov.co',
      publicBlobHost: 'https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public',
      catalogReleaseIndexUrl:
        'https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/catalog-releases/3.8.0-test-site-stage-b/catalog-release-index.json',
      firebaseWebConfig: { projectId: 'dises-decision-making-tool' },
      expectedFirebaseProjectId: null,
    });

    const local = resolve({ DMT_TEST_TARGET: 'local' });
    // The local page server serves this checkout's app, so its index is the one the app loads.
    expect(local).toMatchObject({
      siteUrl: 'http://127.0.0.1:4177',
      usesLocalSite: true,
      catalogReleaseIndexUrl: RUNTIME_CATALOG_RELEASE_INDEX_BLOB_URL,
    });

    // Every DMT_TEST_* variable wins over the chosen profile; untouched values stay the profile's.
    const overridden = resolve({
      DMT_TEST_TARGET: 'gtic-test',
      DMT_TEST_SERVICE_URL: 'http://127.0.0.1:8838/',
      DMT_TEST_APP_URL: 'https://preview.example.test/',
      DMT_TEST_NATIONAL_OBJECT: 'inputs/override.geojson',
      DMT_TEST_FIREBASE_ADMIN_KEY_FILE: '/keys/override.json',
      DMT_TEST_GCS_BUCKET: 'override-bucket',
      DMT_TEST_CATALOG_RELEASE_INDEX_URL: 'https://example.test/index.json',
    });
    expect(overridden).toMatchObject({
      apiUrl: 'http://127.0.0.1:8838',
      siteUrl: 'https://preview.example.test',
      usesLocalSite: false,
      privateBucket: 'override-bucket',
      catalogReleaseIndexUrl: 'https://example.test/index.json',
      firebaseAdminKeyFile: '/keys/override.json',
      testObjects: { national: 'inputs/override.geojson', orinoquia: gtic.testObjects.orinoquia },
    });
    expect(resolve({ DMT_TEST_BACKEND_DIR: '/elsewhere/backend' }).firebaseAdminKeyFile).toBe(
      '/elsewhere/backend/secrets/dises-decision-making-tool-firebase-adminsdk-fbsvc-e3654dc485.json',
    );

    expect(() => resolve({ DMT_TEST_TARGET: 'gtic-prod' })).toThrow(
      'Unknown test target "gtic-prod". Valid targets: vercel-staging, gtic-test, local.',
    );

    const incomplete = structuredClone(profiles) as TestTargetProfilesFile;
    const broken = incomplete.profiles['gtic-test'] as unknown as Record<string, unknown>;
    delete broken.apiUrl;
    delete (broken.testObjects as Record<string, unknown>).unlisted;
    broken.networkAllowlist = { dataHosts: [], approvedThirdPartyHosts: [] };
    incomplete.defaultProfile = 'missing';
    expect(validateTestTargetProfiles(incomplete)).toEqual([
      'Profile gtic-test apiUrl must be an http(s) address.',
      'Profile gtic-test is missing testObjects.unlisted.',
      'Profile gtic-test networkAllowlist.forbiddenHosts must be a list.',
      'defaultProfile must name one of the profiles: vercel-staging, gtic-test, local.',
    ]);
  });
});
