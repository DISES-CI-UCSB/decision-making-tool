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

/** Inside Chiribiquete National Natural Park, which lies inside the department of Caquetá. */
const insideAPark: Place = { lon: -72.7, lat: 0.9 };

const departmentsLayerId = 'aoi-departments-colombia';
const parksLayerId = 'map-view-runap-national-parks-vector-layer';

const departmentsToggle = '#map-layers-boundary-selected-button-boundary-admin_departments';
const parksToggle = '#map-layers-overlay-selected-button-overlay-runap-national-parks';

const parksRowName = 'Drag to reorder National Natural Parks';
const departmentsRowName = 'Drag to reorder Departments';

/**
 * Where a place is on screen and what the map has drawn there, topmost first. The map is a canvas, so this asks
 * the app's own map view, reached through Angular's development hook (present in the build these tests serve).
 * It only reads. Returns null while the map is not ready.
 */
function lookAtMap(page: Page, place: Place) {
  return page.evaluate(async ({ lon, lat }) => {
    const angular = (window as unknown as { ng?: { getComponent(element: Element | null): any } }).ng;
    const view = angular?.getComponent(document.querySelector('app-map-view'))?.view;
    if (!view?.ready) return null;
    const onMap = view.toScreen({ type: 'point', x: lon, y: lat, spatialReference: { wkid: 4326 } });
    const hit = await view.hitTest(onMap);
    const box = view.container.getBoundingClientRect();
    return {
      x: box.left + onMap.x,
      y: box.top + onMap.y,
      clickReachesMap: document.elementFromPoint(box.left + onMap.x, box.top + onMap.y)?.tagName === 'CANVAS',
      drawnLayerIds: hit.results.map((result: any) => result.graphic?.layer?.id as string),
      popupOpen: view.popup?.visible === true,
    };
  }, place);
}

/** Of the park and department layers drawn at the place, the one drawn on top. Null until both are drawn. */
async function topOfParkAndDepartment(page: Page, place: Place) {
  const ids: string[] = (await lookAtMap(page, place))?.drawnLayerIds ?? [];
  const both = ids.filter((id) => id === parksLayerId || id === departmentsLayerId);
  return both.length === 2 ? both[0] : null;
}

/** The displayed-layers list, top row first, by the names of its reorder handles. */
const displayedListTopToBottom = (page: Page) =>
  page.getByRole('button', { name: /^Drag to reorder / }).evaluateAll((handles) => handles.map((h) => h.getAttribute('aria-label')));

async function display(page: Page, toggles: string[]) {
  for (const toggle of toggles) {
    await page.locator(toggle).click();
    await expect(page.locator(toggle)).toHaveAttribute('aria-pressed', 'true');
  }
}

async function stopDisplaying(page: Page, toggles: string[]) {
  for (const toggle of toggles) {
    await page.locator(toggle).click();
    await expect(page.locator(toggle)).toHaveAttribute('aria-pressed', 'false');
  }
}

// In the default small window the map legend covers the park, so the click would not reach the map.
test.use({ viewport: { width: 1440, height: 860 } });

test.describe('FBT-047', () => {
  test(
    'Clicking where a boundary and conservation area overlap selects whichever layer is higher in the list.',
    async ({ page }) => {
      test.setTimeout(150_000);
      await narrateCatalogTest('FBT-047');
      await allowPublicFilesFromLocalApp(page.context());
      const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);

      /** Clicks the spot inside the park, after checking the map really draws what the list says. */
      async function clickInsideThePark(higherInList: 'parks' | 'departments') {
        const higher = higherInList === 'parks' ? parksRowName : departmentsRowName;
        const lower = higherInList === 'parks' ? departmentsRowName : parksRowName;
        const list = await displayedListTopToBottom(page);
        expect(list.indexOf(higher), `${higher} is above ${lower} in the list`).toBeGreaterThanOrEqual(0);
        expect(list.indexOf(higher)).toBeLessThan(list.indexOf(lower));

        await whenServicesRespond(async () => {
          await expect
            .poll(() => topOfParkAndDepartment(page, insideAPark), {
              message: 'both the park and the department are drawn at the click, and the higher layer is on top',
              timeout: 30_000,
            })
            .toBe(higherInList === 'parks' ? parksLayerId : departmentsLayerId);
        });
        const target = await lookAtMap(page, insideAPark);
        expect(target!.clickReachesMap, 'nothing on screen covers the click point').toBe(true);
        await page.mouse.click(target!.x, target!.y);
      }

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

        await test.step('National Natural Parks is above Departments, and a click inside a park selects the park', async () => {
          await display(page, [parksToggle, departmentsToggle]);
          await clickInsideThePark('parks');
          await expect(page.locator('#aoi-dashboard-region-name')).toHaveText('La Serranía de Chiribiquete');
          await expect(page.locator('#aoi-dashboard-region-kicker')).not.toHaveText('Department');
          // Selecting a park always opens a popup on the map.
          expect((await lookAtMap(page, insideAPark))?.popupOpen, 'the park popup is open').toBe(true);
        });

        await test.step('Departments is above National Natural Parks, and the same click selects the department', async () => {
          await stopDisplaying(page, [parksToggle, departmentsToggle]);
          await display(page, [departmentsToggle, parksToggle]);
          await clickInsideThePark('departments');
          await expect(page.locator('#aoi-dashboard-region-kicker')).toHaveText('Department');
          await expect(page.locator('#aoi-dashboard-region-name')).toHaveText('Caquetá');
          expect((await lookAtMap(page, insideAPark))?.popupOpen, 'no park popup is open').toBe(false);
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
