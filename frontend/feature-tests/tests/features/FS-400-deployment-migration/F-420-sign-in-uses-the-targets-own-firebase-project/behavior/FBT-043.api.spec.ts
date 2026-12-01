import { expect, test } from '@playwright/test';
import { serviceConfig } from '../../../../support/downloads/service-config.ts';
import { readDeployedFirebaseSettings } from '../../../../support/network/deployed-firebase-settings.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';
import { resolveTestTarget } from '../../../../support/targets/test-target-profile.ts';

const target = resolveTestTarget();

test.describe('FBT-043', () => {
  test("The site signs people in with the target's own Firebase project.", async ({ request }) => {
    test.setTimeout(30_000);
    await narrateCatalogTest('FBT-043');

    const shipped = await test.step(`Read the Firebase settings that ${target.siteUrl} ships`, async () => {
      const settings = await readDeployedFirebaseSettings(request, target.siteUrl, serviceConfig.bulkCheckConcurrency);
      await test.info().attach('Firebase settings the site ships', {
        body: JSON.stringify(
          {
            target: target.name,
            site: target.siteUrl,
            expectedFirebaseProjectId: target.expectedFirebaseProjectId,
            ...settings,
          },
          null,
          2,
        ),
        contentType: 'application/json',
      });
      return settings;
    });

    await test.step(`The site's Firebase project is the one the ${target.name} profile expects`, async () => {
      expect(
        target.expectedFirebaseProjectId,
        `GTIC Firebase project not set yet (UCS-233); the site signs in with ${shipped.projectId}`,
      ).not.toBeNull();
      expect(shipped.projectId, 'Firebase projectId the site ships').toBe(target.expectedFirebaseProjectId);
      // A Firebase-hosted sign-in domain names its project; a custom sign-in domain cannot be compared this way.
      const hostedAuthProject = /^([a-z0-9-]+)\.(?:firebaseapp\.com|web\.app)$/.exec(shipped.authDomain)?.[1];
      if (hostedAuthProject !== undefined) {
        expect(hostedAuthProject, `project named by the Firebase authDomain ${shipped.authDomain}`).toBe(
          target.expectedFirebaseProjectId,
        );
      }
    });
  });
});
