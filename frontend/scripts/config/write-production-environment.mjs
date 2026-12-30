import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  RUNTIME_CATALOG_RELEASE_INDEX_BLOB_URL,
} from '../../shared/runtime-manifest.constants.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const frontendRoot = path.resolve(__dirname, '../..');
const productionEnvironmentPath = path.resolve(
  frontendRoot,
  'src/environments/environment.production.ts',
);

const optionalLocalEnvPath = path.resolve(frontendRoot, '.env.production.local');

await loadLocalEnvIfPresent(optionalLocalEnvPath);

const defaultLanguage = resolveDefaultLanguage();

// `--test-site` (build:test only): GTIC's own Firebase project does not exist yet (UCS-233), and the GTIC test
// API verifies sign-ins against dises-decision-making-tool. Firebase web config is public client config, not a secret.
const TEST_SITE_FIREBASE_WEB_CONFIG = {
  apiKey: 'AIzaSyBlZ0fv5aT5ZSB9GVRAfvmV8mi8fxvf45E',
  authDomain: 'dises-decision-making-tool.firebaseapp.com',
  projectId: 'dises-decision-making-tool',
  storageBucket: 'dises-decision-making-tool.firebasestorage.app',
  messagingSenderId: '961351909896',
  appId: '1:961351909896:web:81b07cc64cfe0ad7e4c7bd',
  measurementId: 'G-EGXWGXG26X',
};
const isTestSite = process.argv.includes('--test-site');
const firebaseFallback = isTestSite ? TEST_SITE_FIREBASE_WEB_CONFIG : {};

// The test site uses UCSB's Google sign-in client until Parques creates one. GOOGLE_CLIENT_ID replaces it.
// The API must accept the same ID (DMT_GOOGLE_OAUTH_CLIENT_ID). Client IDs are public, not secrets.
const TEST_SITE_GOOGLE_CLIENT_ID =
  '961351909896-3t59j9n1h5ub60l9uqpq619s5ajehnpr.apps.googleusercontent.com';
const googleClientId =
  readOptionalEnv('GOOGLE_CLIENT_ID') || (isTestSite ? TEST_SITE_GOOGLE_CLIENT_ID : '');

// Sign-in runs through the backend's Postgres + Google OAuth + TOTP auth; Firebase stays off unless FIREBASE_ENABLED=true.
const firebaseEnabled = readBooleanEnv('FIREBASE_ENABLED', false);

// FIREBASE_* values always win. With Firebase enabled and no --test-site, a missing value fails the build
// instead of silently using another project's settings. With Firebase disabled, missing values stay empty.
const readFirebaseEnv = firebaseEnabled
  ? readRequiredEnv
  : (key, fallback = '') => readOptionalEnv(key) || fallback;
const firebaseConfig = {
  apiKey: readFirebaseEnv('FIREBASE_API_KEY', firebaseFallback.apiKey),
  authDomain: readFirebaseEnv('FIREBASE_AUTH_DOMAIN', firebaseFallback.authDomain),
  projectId: readFirebaseEnv('FIREBASE_PROJECT_ID', firebaseFallback.projectId),
  storageBucket:
    readOptionalEnv('FIREBASE_STORAGE_BUCKET') || (firebaseFallback.storageBucket ?? ''),
  messagingSenderId: readFirebaseEnv(
    'FIREBASE_MESSAGING_SENDER_ID',
    firebaseFallback.messagingSenderId,
  ),
  appId: readFirebaseEnv('FIREBASE_APP_ID', firebaseFallback.appId),
  measurementId:
    readOptionalEnv('FIREBASE_MEASUREMENT_ID') || (firebaseFallback.measurementId ?? ''),
};

const environmentFile = `import type { LayerLocale } from '../app/core/models';

const defaultLanguage: LayerLocale = ${toTsString(defaultLanguage)};

export const environment = {
  production: true,
  defaultLanguage,
  firebase: {
    enabled: ${firebaseEnabled},
    config: ${toTsObjectLiteral(firebaseConfig, 4)},
  },
  googleClientId: ${toTsString(googleClientId)},
  catalogReleaseIndexBlobUrl: ${toTsString(
    readOptionalEnv('CATALOG_RELEASE_INDEX_BLOB_URL') || RUNTIME_CATALOG_RELEASE_INDEX_BLOB_URL,
  )},
  publicFileHostUrl: ${toTsString(readOptionalEnv('PUBLIC_FILE_HOST_URL'))},
  solutionCapabilityOverrides: {},
  metricsApiBaseUrl: ${toTsString(readOptionalEnv('METRICS_API_BASE_URL') || '/metrics-api')},
  privateLayerBucketUrl: ${toTsString(
    readOptionalEnv('PRIVATE_LAYER_BUCKET_URL') ||
      'https://storage.googleapis.com/pnn-priorizando-la-naturaleza/',
  )},
  // Same-origin path to the Private Layer Bucket. Empty reads signed links directly, which needs a bucket CORS rule.
  privateFileProxyPath: ${toTsString(process.env.PRIVATE_FILE_PROXY_PATH?.trim() ?? '/private-files/')},
  bypassLoginForDevelopment: false,
} as const;

export type AppEnvironment = typeof environment;
`;

await writeFile(productionEnvironmentPath, environmentFile, 'utf-8');
console.log(
  `[write-production-environment] wrote the Angular production environment (Firebase ${firebaseEnabled ? `enabled, project ${firebaseConfig.projectId}` : 'disabled'})`,
);

async function loadLocalEnvIfPresent(envPath) {
  let rawEnv;
  try {
    rawEnv = await readFile(envPath, 'utf-8');
  } catch {
    return;
  }

  for (const line of rawEnv.split('\n')) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith('#') || !trimmed.includes('=')) {
      continue;
    }
    const [rawKey, ...rawValueParts] = trimmed.split('=');
    const key = rawKey.trim();
    const value = unquoteEnvValue(rawValueParts.join('=').trim());
    if (process.env[key] === undefined) {
      process.env[key] = value;
    }
  }
}

function readRequiredEnv(key, fallback = '') {
  const value = readOptionalEnv(key) || fallback;
  if (!value) {
    throw new Error(
      `${key} is required to build the production Angular environment. There is no default Firebase project; see the Firebase project setup guide.`,
    );
  }
  return value;
}

function readOptionalEnv(key) {
  return process.env[key]?.trim() ?? '';
}

function readBooleanEnv(key, fallback) {
  const value = readOptionalEnv(key).toLowerCase();
  if (!value) {
    return fallback;
  }
  return ['1', 'true', 'yes'].includes(value);
}

function resolveDefaultLanguage() {
  const vercelEnv = readOptionalEnv('VERCEL_ENV');
  const vercelGitRef = readOptionalEnv('VERCEL_GIT_COMMIT_REF');

  if (vercelEnv || vercelGitRef) {
    return vercelEnv === 'production' || vercelGitRef === 'main' ? 'es' : 'en';
  }

  return 'es';
}

function unquoteEnvValue(value) {
  if (
    (value.startsWith('"') && value.endsWith('"')) ||
    (value.startsWith("'") && value.endsWith("'"))
  ) {
    return value.slice(1, -1);
  }
  return value;
}

function toTsObjectLiteral(value, indentSpaces) {
  const indent = ' '.repeat(indentSpaces);
  const innerIndent = ' '.repeat(indentSpaces + 2);
  const entries = Object.entries(value)
    .map(([key, entryValue]) => `${innerIndent}${key}: ${toTsString(entryValue)},`)
    .join('\n');
  return `{\n${entries}\n${indent}}`;
}

function toTsString(value) {
  return JSON.stringify(value ?? '');
}
