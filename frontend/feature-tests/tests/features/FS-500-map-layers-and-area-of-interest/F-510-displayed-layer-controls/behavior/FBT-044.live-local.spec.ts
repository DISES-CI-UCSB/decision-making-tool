import { expect, test } from '@playwright/test';
import {
  chooseColor,
  conservationDesignationLayers,
  displayDesignationLayer,
  displayedLayerControls,
  legendEntry,
  magentaLevel,
  magentaPixels,
  minimumDrawnPixels,
  openMapWithDefaultScenario,
  screenshotMap,
  setOpacity,
  settledMap,
} from '../../../../support/browser/displayed-layer-controls.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

const magenta = '#ff00ff';

test.use({ viewport: { width: 1440, height: 900 } });

test.describe('FBT-044', () => {
  test('Changing the color, opacity or visibility of a conservation-designation layer changes how it looks on the map.', async ({
    page,
    context,
  }) => {
    test.setTimeout(3 * 60_000);
    await narrateCatalogTest('FBT-044');
    await openMapWithDefaultScenario(page, context);

    for (const name of conservationDesignationLayers) {
      await test.step(name, async () => {
        const { eye, remove } = displayedLayerControls(page, name);
        const { withLayer: unpainted } = await displayDesignationLayer(page, name);

        await chooseColor(page, name, magenta);
        await expect
          .poll(async () => magentaPixels(page, unpainted, await screenshotMap(page)), {
            message: `${name} turns magenta on the map`,
          })
          .toBeGreaterThan(minimumDrawnPixels);
        await expect(legendEntry(page, name).locator('span').first()).toHaveCSS('background-color', 'rgb(255, 0, 255)');
        const painted = await settledMap(page);
        const level = async () => magentaLevel(page, unpainted, painted, await screenshotMap(page));

        await setOpacity(page, name, 20);
        await expect.poll(level, { message: `${name} looks fainter at lower opacity` }).toBeLessThan(0.6);
        const fadedLevel = await magentaLevel(page, unpainted, painted, await settledMap(page));
        expect(fadedLevel, `${name} is fainter but still on the map`).toBeGreaterThan(0.05);
        expect(fadedLevel).toBeLessThan(0.6);

        await eye.click();
        await expect.poll(level, { message: `the eye takes ${name} off the map` }).toBeLessThan(0.02);
        await expect(eye).toHaveAttribute('aria-pressed', 'false');
        await expect(remove, `${name} stays in the list while hidden`).toBeVisible();

        await eye.click();
        await expect.poll(level, { message: `the eye brings ${name} back` }).toBeGreaterThan(fadedLevel * 0.8);
        await expect(eye).toHaveAttribute('aria-pressed', 'true');

        // Hidden again so the next layer starts from a map without it.
        await eye.click();
        await expect.poll(level).toBeLessThan(0.02);
      });
    }
  });
});
