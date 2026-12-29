import { expect, test, type Page, type Route } from '@playwright/test';
import {
  availableLayerToggle,
  changedPixels,
  displayedLayerControls,
  minimumDrawnPixels,
  openMapWithDefaultScenario,
  screenshotMap,
  settledMap,
} from '../../../../support/browser/displayed-layer-controls.ts';
import { publicFileCorsHeaders } from '../../../../support/browser/public-file-cors.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

test.use({ viewport: { width: 1440, height: 900 } });

/** Holds the first request for a layer file, so the test decides when it arrives or fails. */
async function holdLayerFile(page: Page, address: RegExp): Promise<{ request: Promise<Route> }> {
  let captured: (route: Route) => void;
  const request = new Promise<Route>((resolve) => (captured = resolve));
  await page.route(address, (route) => captured(route), { times: 1 });
  // Wrapped in an object: returning the promise itself would make the caller wait for the request before the click.
  return { request };
}

/** Pictures the map with the loading card hidden: the card sits on the map and would count as something drawn. */
async function screenshotMapWithoutCard(page: Page): Promise<Buffer> {
  const hidden = await page.addStyleTag({
    content: '#map-view-layer-loading-indicator { visibility: hidden; }',
  });
  const picture = await screenshotMap(page);
  await hidden.evaluate((style) => (style as HTMLStyleElement).remove());
  return picture;
}

test.describe('FBT-059', () => {
  test('The map shows a loading card while a layer file is downloading, and removes it once the layer is drawn or fails.', async ({
    page,
    context,
  }) => {
    test.setTimeout(3 * 60_000);
    await narrateCatalogTest('FBT-059');
    await openMapWithDefaultScenario(page, context);
    const loadingCard = page.locator('#map-view-layer-loading-indicator');

    await test.step('the card stays while the file downloads and leaves once the layer is drawn', async () => {
      const name = 'Forest Reserves under Law 2 of 1959';
      const file = await holdLayerFile(page, /reservas_forestales_ley_2_1959[^?]*\.geojson/);
      const before = await settledMap(page);

      await availableLayerToggle(page, name).click();
      const route = await file.request;

      await expect(displayedLayerControls(page, name).eye).toHaveAttribute('aria-pressed', 'true');
      await expect(loadingCard).toContainText('Loading map layer');
      // The download stays held long enough to show that the card does not leave on its own.
      await page.waitForTimeout(3_000);
      await expect(loadingCard).toContainText('Loading map layer');
      expect(
        await changedPixels(page, before, await screenshotMapWithoutCard(page)),
        'nothing is drawn yet',
      ).toBeLessThan(minimumDrawnPixels);

      // A page route that answers a public file request adds the CORS header itself.
      const response = await route.fetch();
      await route.fulfill({
        response,
        headers: { ...response.headers(), ...publicFileCorsHeaders },
      });

      await expect(loadingCard).toHaveCount(0, { timeout: 30_000 });
      await expect
        .poll(async () => changedPixels(page, before, await screenshotMap(page)), {
          message: `${name} is on the map when the card leaves`,
          timeout: 5_000,
        })
        .toBeGreaterThan(minimumDrawnPixels);
    });

    await test.step('the card leaves when the download fails', async () => {
      const file = await holdLayerFile(page, /\/ramsar[^/?]*\.geojson/);

      await availableLayerToggle(page, 'Ramsar Wetlands').click();
      const route = await file.request;
      await expect(loadingCard).toContainText('Loading map layer');

      await route.abort();

      await expect(loadingCard).toHaveCount(0, { timeout: 30_000 });
    });
  });
});
