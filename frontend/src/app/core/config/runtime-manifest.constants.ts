import {
  PUBLIC_BLOB_HOST as DEFAULT_PUBLIC_FILE_HOST,
  RUNTIME_MANIFEST_BLOB_PATHNAME,
} from '../../../../shared/runtime-manifest.constants.mjs';
import { environment } from '../../../environments/environment';

export {
  LOCAL_RUNTIME_MANIFEST_PUBLIC_PATH,
  RUNTIME_CATALOG_RELEASE_INDEX_BLOB_URL,
  RUNTIME_CATALOG_RELEASE_INDEX_PATHNAME,
  RUNTIME_MANIFEST_BLOB_PATHNAME,
} from '../../../../shared/runtime-manifest.constants.mjs';

/**
 * The host of every public file the app addresses itself, such as boundaries and user guides. Files the
 * Runtime Catalog lists keep the address the selected release gives them.
 */
export const PUBLIC_BLOB_HOST = resolvePublicFileHost(environment.publicFileHostUrl);

export const RUNTIME_MANIFEST_BLOB_URL = `${PUBLIC_BLOB_HOST}/${RUNTIME_MANIFEST_BLOB_PATHNAME}`;

export function resolvePublicFileHost(configuredHost: string): string {
  return configuredHost.trim().replace(/\/+$/, '') || DEFAULT_PUBLIC_FILE_HOST;
}
