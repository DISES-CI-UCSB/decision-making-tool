import { expect, test } from '@playwright/test';
import {
  availableLayerToggle,
  conservationDesignationLayers,
  displayDesignationLayer,
  displayedLayerControls,
  legendEntry,
  openMapWithDefaultScenario,
  screenshotMap,
  shareStillChanged,
} from '../../../../support/browser/displayed-layer-controls.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

test.use({ viewport: { width: 1440, height: 900 } });

test.describe('FBT-045', () => {
  test('Clicking X on a conservation-designation layer removes it from the list and the map.', async ({
    page,
    context,
  }) => {
    test.setTimeout(3 * 60_000);
    await narrateCatalogTest('FBT-045');
    await openMapWithDefaultScenario(page, context);
    const otherRows = ['Active Scenario', 'Colombia Outline'].map((name) => displayedLayerControls(page, name).eye);

    for (const name of conservationDesignationLayers) {
      await test.step(name, async () => {
        const { remove, eye } = displayedLayerControls(page, name);
        const { before, withLayer } = await displayDesignationLayer(page, name);
        await expect(legendEntry(page, name)).toHaveCount(1);

        await remove.click();

        await expect(eye, `${name} leaves Displayed Layers`).toHaveCount(0);
        await expect(legendEntry(page, name), `${name} leaves the legend`).toHaveCount(0);
        await expect(availableLayerToggle(page, name)).toHaveText('Display');
        await expect(availableLayerToggle(page, name)).toHaveAttribute('aria-pressed', 'false');
        await expect
          .poll(async () => shareStillChanged(page, before, withLayer, await screenshotMap(page)), {
            message: `the map looks as it did before ${name} was added`,
          })
          .toBeLessThan(0.05);
        for (const otherRow of otherRows) await expect(otherRow, 'other displayed rows stay').toBeVisible();
      });
    }
  });
});
