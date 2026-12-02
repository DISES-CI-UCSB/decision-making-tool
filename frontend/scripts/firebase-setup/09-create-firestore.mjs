#!/usr/bin/env node
/**
 * Step 9. Create the (default) Cloud Firestore database in Native mode.
 * The location cannot change after creation, so --location has no default.
 */

import { googleApi, googleApiOrNull, waitForOperation } from './lib/setup-client.mjs';
import { isRunDirectly, runStepFromCommandLine } from './lib/step-runner.mjs';

const USAGE = `
Usage: node scripts/firebase-setup/09-create-firestore.mjs --project <id> --location <location> [--dry-run]

Creates the (default) database in Native mode with delete protection on.
GTIC chooses the location, for example southamerica-east1 or nam5. It cannot change later.
List: https://firebase.google.com/docs/firestore/locations
`;

const databaseUrl = (projectId) =>
  `https://firestore.googleapis.com/v1/projects/${projectId}/databases/(default)`;

export const step = {
  number: 9,
  title: 'Firestore (default) database in Native mode',
  where: 'Script or Console',
  async check({ projectId }) {
    const database = await googleApiOrNull(databaseUrl(projectId), { quotaProject: projectId });
    if (!database) return { ok: false, details: ['No (default) database yet'] };
    const native = database.type === 'FIRESTORE_NATIVE';
    return {
      ok: native,
      details: [
        `(default) database: ${database.type}, location ${database.locationId}`,
        `Delete protection: ${database.deleteProtectionState === 'DELETE_PROTECTION_ENABLED' ? 'on' : 'off'}`,
        ...(native
          ? []
          : ['Wrong mode. Datastore mode cannot hold the app data; use a new project.']),
      ],
    };
  },
  async apply({ projectId, values }) {
    const location = values.location?.trim();
    if (!location) throw new Error('Pass --location <location>. It cannot change after creation.');
    const operation = await googleApi(
      `https://firestore.googleapis.com/v1/projects/${projectId}/databases?databaseId=(default)`,
      {
        method: 'POST',
        quotaProject: projectId,
        body: {
          type: 'FIRESTORE_NATIVE',
          locationId: location,
          deleteProtectionState: 'DELETE_PROTECTION_ENABLED',
        },
      },
    );
    await waitForOperation(`https://firestore.googleapis.com/v1/${operation.name}`, {
      quotaProject: projectId,
    });
  },
};

if (isRunDirectly(import.meta.url)) {
  runStepFromCommandLine(step, USAGE, { location: { type: 'string' } });
}
