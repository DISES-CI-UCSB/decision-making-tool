import { expect, test, type Page } from '@playwright/test';
import { allowPublicFilesFromLocalApp } from '../../../../support/browser/public-file-cors.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

const spanishGroupNames = ['Anfibios', 'Aves', 'Mamíferos', 'Plantas', 'Reptiles'];

/** Clicks a small triangle in the middle of the map. The double-click finishes the shape. */
async function drawTriangle(page: Page): Promise<void> {
  const box = await page.locator('#map-view-container').boundingBox();
  if (!box) throw new Error('The map is not on screen.');
  const centerX = box.x + box.width / 2;
  const centerY = box.y + box.height / 2;
  await page.mouse.click(centerX - 40, centerY + 30);
  await page.mouse.click(centerX + 40, centerY + 30);
  await page.mouse.dblclick(centerX, centerY - 40);
}

/** The group name printed under every species in the list, read in one pass. */
const rowGroupNames = (page: Page) =>
  page
    .locator('[id^="custom-aoi-species-inventory-group-value-"]')
    .evaluateAll((labels) => labels.map((label) => label.textContent?.trim() ?? ''));

test('A Spanish-language user sees taxon groups in Spanish when filtering species in a drawn area.', async ({
  context,
  page,
}) => {
  await narrateCatalogTest('FBT-054');
  await allowPublicFilesFromLocalApp(context);
  const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);
  const groupMenu = page.locator('#custom-aoi-species-inventory-group');
  const speciesRows = page.locator('[id^="custom-aoi-species-inventory-row-"]');

  try {
    await test.step('Open the app signed out and switch to Spanish', async () => {
      await whenServicesRespond(async () => {
        await page.goto('/');
        await page
          .getByRole('dialog', { name: /Vea el recorrido|Watch the walkthrough/ })
          .getByRole('button', { name: /^(Cerrar|Close)$/ })
          .click({ timeout: 30_000 });
      });
      const switchToSpanish = page.locator('#foundation-header-language-toggle-link-es');
      if (await switchToSpanish.isVisible()) await switchToSpanish.click();
    });

    await test.step('Choose a scenario', async () => {
      await page.getByRole('button', { name: 'Seleccionar escenario' }).click();
      const footprint = page.locator('#solution-finder-modal-step2b-human-footprint-year-2022');
      if ((await footprint.getAttribute('aria-pressed')) !== 'true') await footprint.click();
      const viewMap = page.locator('#solution-finder-modal-apply-button');
      await whenServicesRespond(async () => {
        await expect(viewMap).toBeEnabled({ timeout: 60_000 });
      });
      await viewMap.click();
    });

    await test.step('Draw an area on the map and open its species list', async () => {
      await page.getByRole('tab', { name: 'Área de interés', exact: true }).click();
      const draw = page.locator('#aoi-dashboard-selection-control-draw-button');
      await expect(draw).toBeEnabled();
      await draw.click();
      await expect(page.locator('#aoi-dashboard-selection-control-cancel-button')).toBeVisible();
      await drawTriangle(page);
      await whenServicesRespond(async () => {
        await page
          .locator('#aoi-biodiversity-open-species-inventory-button')
          .click({ timeout: 30_000 });
        await expect(speciesRows.first()).toBeVisible({ timeout: 30_000 });
      });
    });

    await test.step('The group menu lists the groups in Spanish', async () => {
      await expect(groupMenu).toBeVisible();
      await expect(groupMenu.locator('option')).toHaveText([
        'Todos los grupos',
        ...spanishGroupNames,
      ]);
    });

    let unfilteredCount = 0;
    await test.step('Every species row shows its group in Spanish', async () => {
      const names = await rowGroupNames(page);
      unfilteredCount = await speciesRows.count();
      expect(unfilteredCount, 'species rows').toBeGreaterThan(0);
      expect(names.length, 'every species row has a group name').toBe(unfilteredCount);
      expect(
        [...new Set(names)].filter((name) => !spanishGroupNames.includes(name)),
        'group names that are not Spanish',
      ).toEqual([]);
    });

    await test.step('Choosing Aves leaves a shorter list that is all Aves', async () => {
      await groupMenu.selectOption({ label: 'Aves' });
      await expect
        .poll(() => speciesRows.count(), { message: 'rows after filtering' })
        .toBeLessThan(unfilteredCount);
      await expect(speciesRows.first()).toBeVisible();
      expect([...new Set(await rowGroupNames(page))]).toEqual(['Aves']);
    });

    // Closing the list cancels the coverage calculation that opening it started on the live service.
    await page
      .locator('#custom-aoi-species-inventory-modal')
      .getByRole('button', { name: /Cerrar|Close/ })
      .first()
      .click();
  } finally {
    await test.info().attach('live network summary', {
      body: JSON.stringify(networkSummary(), null, 2),
      contentType: 'application/json',
    });
  }
});
