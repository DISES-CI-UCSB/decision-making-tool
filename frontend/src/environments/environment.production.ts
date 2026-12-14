import type { LayerLocale } from '../app/core/models';

const defaultLanguage: LayerLocale = 'es';

export const environment = {
  production: true,
  defaultLanguage,
  firebase: {
    enabled: true,
    config: {
      apiKey: '',
      authDomain: '',
      projectId: '',
      storageBucket: '',
      messagingSenderId: '',
      appId: '',
      measurementId: '',
    },
  },
  googleClientId: '',
  manifestBlobUrl: '',
  catalogReleaseIndexBlobUrl: '',
  publicFileHostUrl: '',
  sirapManifestBlobUrl: '',
  blobAssetProxyPath: '',
  solutionCapabilityOverrides: {},
  metricsApiBaseUrl: '/metrics-api',
  privateLayerBucketUrl: 'https://storage.googleapis.com/pnn-priorizando-la-naturaleza/',
  // Same-origin path to the Private Layer Bucket. Empty reads signed links directly, which needs a bucket CORS rule.
  privateFileProxyPath: '/private-files/',
  // Retired: the manifest style editor is archived; layer appearance in the map layers panel is the supported styling path.
  ENABLE_MANIFEST_EDITOR: false,
  bypassLoginForDevelopment: false,
} as const;

export type AppEnvironment = typeof environment;
