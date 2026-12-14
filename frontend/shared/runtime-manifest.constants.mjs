/**
 * Default public file host (the public GCS bucket; the bucket name is part of the path). A build changes the host
 * with `PUBLIC_FILE_HOST_URL`.
 */
export const PUBLIC_BLOB_HOST =
  'https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public';

export const RUNTIME_MANIFEST_BLOB_PATHNAME = 'manifest/manifest.json';
export const RUNTIME_MANIFEST_BLOB_URL = `${PUBLIC_BLOB_HOST}/${RUNTIME_MANIFEST_BLOB_PATHNAME}`;

/**
 * Default Runtime Catalog release. A build selects another with `CATALOG_RELEASE_INDEX_BLOB_URL`. The app loads
 * each catalog file from the address the release lists, so this release must list the hosts the app should use.
 */
export const RUNTIME_CATALOG_RELEASE_INDEX_PATHNAME =
  'catalog-releases/3.8.0-test-site-stage-b/catalog-release-index.json';
export const RUNTIME_CATALOG_RELEASE_INDEX_BLOB_URL = `${PUBLIC_BLOB_HOST}/${RUNTIME_CATALOG_RELEASE_INDEX_PATHNAME}`;

export const LOCAL_RUNTIME_MANIFEST_PUBLIC_PATH = '/data/layer-manifest/manifest.json';
export const LOCAL_RUNTIME_MANIFEST_RELATIVE_PATH = 'public/data/layer-manifest/manifest.json';
