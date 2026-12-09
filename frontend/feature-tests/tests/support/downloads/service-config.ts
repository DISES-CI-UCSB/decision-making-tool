import path from 'node:path';
import { resolveTestTarget } from '../targets/test-target-profile.ts';

/**
 * The selected Test Target Profile (test-targets.json, chosen with DMT_TEST_TARGET). Each DMT_TEST_* variable
 * below still overrides the profile value.
 */
const target = resolveTestTarget();

/** The backend checkout. Defaults to backend/ next to frontend/ (DMT_TEST_BACKEND_DIR). */
const backendDirectory = target.backendDirectory;

/**
 * Where the Blob URL Signing Service tests point. Every value has an environment
 * override, so the same tests can target a local server or the deployed VM.
 */
export const serviceConfig = {
  /** Base URL of the deployed Metrics API that hosts the Blob URL Signing Service (DMT_TEST_SERVICE_URL). */
  serviceUrl: target.apiUrl,
  /** Test-only Firebase Admin key (DMT_TEST_FIREBASE_ADMIN_KEY_FILE). It stays on the machine running the tests. Never read or logged. */
  adminKeyFile: target.firebaseAdminKeyFile,
  /** Public web configuration of the Firebase project the site signs in with today. Not secret. */
  firebaseWebConfig: target.firebaseWebConfig,
  /**
   * Bucket project's signing key, used only by a Metrics API that a test starts on this machine.
   * Handed to that server by path. Never read or logged by the tests.
   */
  gcsSignerKeyFile:
    process.env.DMT_TEST_GCS_SIGNER_KEY_FILE ??
    path.join(
      backendDirectory,
      'secrets',
      'pnn-priorizando-la-naturaleza_service_account_key.json',
    ),
  /** Python that runs a local Metrics API. Defaults to the backend's own virtual environment. */
  backendPython:
    process.env.DMT_TEST_BACKEND_PYTHON ??
    (process.platform === 'win32'
      ? path.join(backendDirectory, '.venv', 'Scripts', 'python.exe')
      : path.join(backendDirectory, '.venv', 'bin', 'python')),
  /** Backend checkout a test starts a local Metrics API from (DMT_TEST_BACKEND_DIR). */
  backendDirectory,
  /** Port for a Metrics API that a test starts on this machine. */
  localServicePort: Number(process.env.DMT_TEST_LOCAL_SERVICE_PORT ?? 8838),
  /** Private Layer Bucket name (DMT_TEST_GCS_BUCKET). */
  bucket: target.privateBucket,
  /**
   * Public file bucket prefix (DMT_TEST_PUBLIC_BLOB_HOST). A file's address is this prefix plus its object key.
   * The bucket name is part of the path, so this is not a URL origin.
   */
  publicBlobHost: target.publicBlobHost,
  /** The catalog release index the web app loads; it lists every published manifest (DMT_TEST_CATALOG_RELEASE_INDEX_URL). */
  catalogReleaseIndexUrl: target.catalogReleaseIndexUrl,
  /** Most requests one bulk check keeps in flight at once against a single host. */
  bulkCheckConcurrency: Number(process.env.DMT_TEST_BULK_CHECK_CONCURRENCY ?? 16),
  /**
   * Object keys that the deployed download catalog must contain (national, Orinoquia, Eje Cafetero)
   * and one real bucket object that the catalog must leave out (DMT_TEST_*_OBJECT). Verified 2026-10-16 against
   * bucket pnn-priorizando-la-naturaleza and the VM catalog built from the national 3.7.1 and
   * sirap-2026-09-09-v7-endemic manifests. Catalog 3.8.0 (national catalog-v3-8-0, regional
   * sirap-2026-12-08-v8) did not change these: the three listed keys come from the layer manifest
   * (manifest/manifest.json), which 3.8.0 left alone, and the unlisted object stays the 3.7.1 release
   * manifest, which no download catalog lists.
   */
  objects: target.testObjects,
} as const;
