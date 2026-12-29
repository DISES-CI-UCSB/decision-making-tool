import { expect, test, type Page } from '@playwright/test';
import { openSiteSignedOutInEnglish } from '../../../../support/browser/migration-site-tour.ts';
import { allowPublicFilesFromLocalApp } from '../../../../support/browser/public-file-cors.ts';
import {
  openScenarioFinder,
  scenarioFinder,
  viewMap,
} from '../../../../support/browser/regional-files-in-app.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';
import {
  polygonShp,
  squareRing,
  storedZip,
  wgs84Prj,
} from '../../../../support/shapefiles/shapefile-bytes.ts';

const uploadInput = '#aoi-dashboard-selection-control-upload-input';

/** Southeast Colombia, inside the country: a 0.2 degree square (about 22 km on a side) near Chiribiquete. */
const looseSquare = polygonShp([[squareRing(-72.5, 1.0, 0.2)]]);
const zippedSquare = polygonShp([[squareRing(-72.9, 0.8, 0.2)]]);

/** Chooses files in the page's hidden upload input, then waits for the Metrics API to answer for the new area. */
async function upload(page: Page, files: { name: string; mimeType: string; buffer: Buffer }[]) {
  const answered = page.waitForResponse(
    (response) => response.url().includes('/metrics/custom-polygon') && response.request().method() === 'POST',
    { timeout: 90_000 },
  );
  await page.locator(uploadInput).setInputFiles(files);
  expect((await answered).status(), 'the Metrics API accepts the uploaded polygon').toBe(200);
}

async function openAreaOfInterestTab(page: Page) {
  await page
    .getByRole('tablist', { name: 'Right sidebar view tabs' })
    .getByRole('tab', { name: 'Area of Interest', exact: true })
    .click();
  await expect(page.locator(uploadInput)).toBeAttached();
}

// In the default small window the map legend and sidebar crowd each other.
test.use({ viewport: { width: 1440, height: 860 } });

test.describe('FBT-057', () => {
  test(
    'Uploading a shapefile, as loose files or a zip, selects it as the area of interest and shows its results.',
    async ({ page }) => {
      test.setTimeout(300_000);
      await narrateCatalogTest('FBT-057');
      await allowPublicFilesFromLocalApp(page.context());
      const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);

      try {
        await test.step('A signed-out visitor opens the default scenario and the Area of Interest tab', async () => {
          await openSiteSignedOutInEnglish(page, whenServicesRespond);
          await openScenarioFinder(page);
          // The scenario catalog is a large file, so View map can take a few minutes to turn on.
          await whenServicesRespond(async () => {
            await expect(
              scenarioFinder(page).getByRole('button', { name: 'View map', exact: true }),
            ).toBeEnabled({ timeout: 180_000 });
          });
          await viewMap(page, whenServicesRespond);
          await openAreaOfInterestTab(page);
        });

        await test.step('Choosing a loose .shp and .prj selects that area and shows its results', async () => {
          await upload(page, [
            { name: 'zona_suelta.shp', mimeType: 'application/octet-stream', buffer: looseSquare },
            { name: 'zona_suelta.prj', mimeType: 'text/plain', buffer: Buffer.from(wgs84Prj) },
          ]);
          await expect(page.locator('#aoi-dashboard-region-kicker')).toHaveText('Uploaded shapefile');
          await expect(page.locator('#aoi-dashboard-region-name')).toHaveText('zona_suelta');
          await expect(page.locator('#aoi-dashboard-download-metrics-csv-btn')).toBeVisible({ timeout: 60_000 });
        });

        await test.step('After clearing the area, choosing a zip of a shapefile selects that area and shows its results', async () => {
          // While an uploaded or drawn area is selected the panel offers Clear instead of the upload control,
          // and clearing returns the sidebar to the Overview tab.
          await page.locator('#aoi-dashboard-selection-control-clear-button').click();
          await openAreaOfInterestTab(page);
          await upload(page, [
            {
              name: 'zona_zip.zip',
              mimeType: 'application/zip',
              buffer: storedZip([
                { name: 'zona_zip.shp', data: zippedSquare },
                { name: 'zona_zip.prj', data: Buffer.from(wgs84Prj) },
              ]),
            },
          ]);
          await expect(page.locator('#aoi-dashboard-region-kicker')).toHaveText('Uploaded shapefile');
          await expect(page.locator('#aoi-dashboard-region-name')).toHaveText('zona_zip');
          await expect(page.locator('#aoi-dashboard-download-metrics-csv-btn')).toBeVisible({ timeout: 60_000 });
        });
      } finally {
        await test.info().attach('map at the end of the test', {
          body: await page.screenshot(),
          contentType: 'image/png',
        });
        await test.info().attach('live network summary', {
          body: JSON.stringify(networkSummary(), null, 2),
          contentType: 'application/json',
        });
      }
    },
  );
});
