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

interface Place {
  lon: number;
  lat: number;
}

/** Open savanna in the department of Meta, away from every National Natural Park. */
const metaAwayFromParks: Place = { lon: -72.6, lat: 4.1 };
/** Inside Chiribiquete National Natural Park. Proves the park layer is drawn; it is never clicked. */
const insideAPark: Place = { lon: -72.7, lat: 0.9 };

const departmentsLayerId = 'aoi-departments-colombia';
const parksLayerId = 'map-view-runap-national-parks-vector-layer';

const departmentsToggle = '#map-layers-boundary-selected-button-boundary-admin_departments';
const parksToggle = '#map-layers-overlay-selected-button-overlay-runap-national-parks';

/**
 * Where a place is on screen and what the map has drawn there. The map is a canvas, so this asks the app's own
 * map view, reached through Angular's development hook (present in the build these tests serve). It only reads.
 * Returns null while the map is not ready.
 */
function lookAtMap(page: Page, place: Place) {
  return page.evaluate(async ({ lon, lat }) => {
    const angular = (window as unknown as { ng?: { getComponent(element: Element | null): any } }).ng;
    const view = angular?.getComponent(document.querySelector('app-map-view'))?.view;
    if (!view?.ready) return null;
    const onMap = view.toScreen({ type: 'point', x: lon, y: lat, spatialReference: { wkid: 4326 } });
    const hit = await view.hitTest(onMap);
    const box = view.container.getBoundingClientRect();
    const x = box.left + onMap.x;
    const y = box.top + onMap.y;
    return {
      x,
      y,
      clickReachesMap: document.elementFromPoint(x, y)?.tagName === 'CANVAS',
      drawnLayerIds: hit.results.map((result: any) => result.graphic?.layer?.id as string),
      popupOpen: view.popup?.visible === true,
    };
  }, place);
}

const isDrawnAt = async (page: Page, place: Place, layerId: string) =>
  (await lookAtMap(page, place))?.drawnLayerIds.includes(layerId) ?? false;

test.describe('FBT-046', () => {
  test(
    'Clicking a department outside every conservation area selects it, even while a conservation layer is displayed.',
    async ({ page }) => {
      test.setTimeout(120_000);
      await narrateCatalogTest('FBT-046');
      await allowPublicFilesFromLocalApp(page.context());
      const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);

      try {
        await test.step('A signed-out visitor opens the default scenario', async () => {
          await openSiteSignedOutInEnglish(page, whenServicesRespond);
          await openScenarioFinder(page);
          // The scenario catalog is a large file, so View map can take most of a minute to turn on.
          await whenServicesRespond(async () => {
            await expect(
              scenarioFinder(page).getByRole('button', { name: 'View map', exact: true }),
            ).toBeEnabled({ timeout: 60_000 });
          });
          await viewMap(page, whenServicesRespond);
        });

        await test.step('The visitor displays Departments and National Natural Parks, and both are drawn', async () => {
          for (const toggle of [departmentsToggle, parksToggle]) {
            await page.locator(toggle).click();
            await expect(page.locator(toggle)).toHaveAttribute('aria-pressed', 'true');
          }
          await whenServicesRespond(async () => {
            await expect
              .poll(() => isDrawnAt(page, insideAPark, parksLayerId), {
                message: 'a National Natural Park is drawn on the map',
                timeout: 30_000,
              })
              .toBe(true);
            await expect
              .poll(() => isDrawnAt(page, metaAwayFromParks, departmentsLayerId), {
                message: 'the department is drawn on the map',
                timeout: 30_000,
              })
              .toBe(true);
          });
        });

        await test.step('The visitor clicks once in Meta, where no park is drawn', async () => {
          const target = await lookAtMap(page, metaAwayFromParks);
          expect(target, 'the map is ready').not.toBeNull();
          expect(target!.drawnLayerIds, 'no park is under the click').not.toContain(parksLayerId);
          expect(target!.clickReachesMap, 'nothing on screen covers the click point').toBe(true);
          await page.mouse.click(target!.x, target!.y);
        });

        await test.step('Meta opens as the area of interest, and no park is selected', async () => {
          await expect(
            page
              .getByRole('tablist', { name: 'Right sidebar view tabs' })
              .getByRole('tab', { name: 'Area of Interest', exact: true }),
          ).toHaveAttribute('aria-selected', 'true');
          await expect(page.locator('#aoi-dashboard-region-kicker')).toHaveText('Department');
          await expect(page.locator('#aoi-dashboard-region-name')).toHaveText('Meta');
          // Selecting a park always opens a popup on the map.
          expect((await lookAtMap(page, metaAwayFromParks))?.popupOpen, 'no park popup is open').toBe(false);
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
