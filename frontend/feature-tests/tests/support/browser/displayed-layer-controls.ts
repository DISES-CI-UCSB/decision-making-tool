import { expect, type BrowserContext, type Locator, type Page } from '@playwright/test';
import { observeLiveReadiness } from '../network/live-readiness.ts';
import { allowPublicFilesFromLocalApp } from './public-file-cors.ts';
import { mapLayersPanel, scenarioFinder } from './regional-files-in-app.ts';
import { openAppSignedOut } from './test-sign-in.ts';

/**
 * Helpers for the Displayed Layers controls. What the map shows is judged from screenshots of the part of the map
 * that the legend and the map buttons do not cover.
 */

export const conservationDesignationLayers = [
  'Ramsar Wetlands',
  'Biosphere Reserves',
  'Forest Reserves under Law 2 of 1959',
];

/** A pixel counts as changed when its red, green, and blue values together move by more than this. */
const changedPixelThreshold = 30;
/** A pixel counts as newly magenta when its magenta strength rises by more than this. */
const magentaPixelThreshold = 25;
/** Fewer pixels than this is too little to say that something was drawn. */
export const minimumDrawnPixels = 500;

export const availableLayerToggle = (page: Page, name: string): Locator =>
  mapLayersPanel(page)
    .getByRole('article')
    .filter({ hasText: name })
    .filter({ hasNot: page.getByRole('article') })
    .getByRole('button', { name: /^Display(ed)?$/ });

export const displayedLayerControls = (page: Page, name: string) => {
  const panel = mapLayersPanel(page);
  return {
    remove: panel.getByRole('button', { name: `Remove ${name} from displayed layers`, exact: true }),
    eye: panel.getByRole('button', { name: `Toggle display for ${name}`, exact: true }),
    color: panel.getByRole('button', { name: `Choose color for ${name}`, exact: true }),
    /** Layers with fill and border controls open an Appearance popover, which holds the fill color. */
    fillChip: panel.getByRole('button', { name: `Open appearance controls for ${name} fill`, exact: true }),
    fillColor: page.getByRole('button', { name: `Choose fill color for ${name}`, exact: true }),
    closeAppearance: page.getByRole('button', { name: 'Close appearance controls', exact: true }),
  };
};

export const legendEntry = (page: Page, name: string): Locator =>
  page.locator('#master-legend-panel li').filter({ hasText: name });

export async function setOpacity(page: Page, name: string, percent: number): Promise<void> {
  const layerId = await displayedLayerControls(page, name).eye.getAttribute('data-layer-id');
  await mapLayersPanel(page)
    .locator(`[data-ui="selected-layer-opacity-control"][data-layer-id="${layerId}"] input[type="range"]`)
    .fill(String(percent));
}

/**
 * Types a hex color into the layer's color picker, then closes the picker (and the Appearance popover, when the layer
 * has one) so nothing covers the map.
 */
export async function chooseColor(page: Page, name: string, hex: string): Promise<void> {
  const { color, fillChip, fillColor, closeAppearance } = displayedLayerControls(page, name);
  const inAppearancePopover = (await fillChip.count()) > 0;
  if (inAppearancePopover) {
    await fillChip.click();
    await fillColor.click();
  } else {
    await color.click();
  }
  const hexField = page.locator('.color-picker.open input:not([type="number"])').filter({ visible: true }).last();
  await hexField.click();
  await hexField.press('Control+a');
  await hexField.pressSequentially(hex);
  await hexField.press('Enter');
  await mapLayersPanel(page).getByRole('heading', { name: 'Map Layers' }).click();
  await expect(page.locator('.color-picker.open')).toHaveCount(0);
  if (inAppearancePopover) {
    if (await closeAppearance.isVisible()) await closeAppearance.click();
    await expect(page.locator('[data-ui="selected-layer-appearance-popover"]')).toHaveCount(0);
  }
}

/**
 * Opens the app signed out with the default scenario, then switches the scenario's own colors off so that only the
 * layer under test changes the map.
 */
export async function openMapWithDefaultScenario(page: Page, context: BrowserContext): Promise<void> {
  const { whenServicesRespond } = observeLiveReadiness(page);
  await allowPublicFilesFromLocalApp(context);
  await whenServicesRespond(async () => {
    await openAppSignedOut(page);
    await page.getByRole('button', { name: 'Select scenario' }).click();
    const viewMapButton = scenarioFinder(page).getByRole('button', { name: 'View map', exact: true });
    // The published Runtime Catalog is large and can take most of a minute to arrive.
    await expect(viewMapButton).toBeEnabled({ timeout: 60_000 });
    await viewMapButton.click();
    await expect(availableLayerToggle(page, conservationDesignationLayers[0])).toBeVisible({ timeout: 30_000 });
    // Wait for the scenario to finish loading: hiding it any earlier has no effect, and it appears on the map later.
    await expect(page.locator('#map-view-layer-loading-indicator')).toHaveCount(0, { timeout: 60_000 });
  });
  const scenarioEye = displayedLayerControls(page, 'Active Scenario').eye;
  await scenarioEye.click();
  await expect(scenarioEye).toHaveAttribute('aria-pressed', 'false');
}

export async function screenshotMap(page: Page): Promise<Buffer> {
  const map = await page.locator('#map-view-container').boundingBox();
  if (!map) throw new Error('The map is not on the page.');
  // The right edge holds the map buttons and the bottom holds the legend.
  const clip = { x: map.x + 10, y: map.y + 10, width: map.width - 90, height: map.height * 0.6 };
  const legend = await page.locator('#master-legend-panel').boundingBox();
  if (legend) expect(legend.y, 'the legend stays below the compared part of the map').toBeGreaterThan(clip.y + clip.height);
  return page.screenshot({ clip });
}

/** Waits until the map stops changing, then returns that picture. */
export async function settledMap(page: Page): Promise<Buffer> {
  let previous = await screenshotMap(page);
  let quietChecks = 0;
  await expect
    .poll(
      async () => {
        const next = await screenshotMap(page);
        quietChecks = (await changedPixels(page, previous, next)) < 50 ? quietChecks + 1 : 0;
        previous = next;
        return quietChecks;
      },
      { message: 'the map stops changing', timeout: 30_000, intervals: [700] },
    )
    .toBeGreaterThanOrEqual(2);
  return previous;
}

interface Comparison {
  /** Pixels that differ between the first and second pictures. */
  changedPixels: number;
  /** Of those, the share that still differs from the first picture in the third. */
  shareStillChanged: number;
  /** Pixels that turned magenta between the first and second pictures. */
  magentaPixels: number;
  /** How magenta those pixels are in the third picture: 0 as in the first, 1 as in the second. */
  magentaLevel: number;
}

/** Compares pictures in the browser, which can decode PNG files without another library. */
async function compare(page: Page, first: Buffer, second: Buffer, third: Buffer): Promise<Comparison> {
  return page.evaluate(
    async ({ images, changedThreshold, magentaThreshold }) => {
      const [first, second, third] = await Promise.all(
        images.map(async (base64) => {
          const bytes = Uint8Array.from(atob(base64), (character) => character.charCodeAt(0));
          const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
          const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
          const drawing = canvas.getContext('2d')!;
          drawing.drawImage(bitmap, 0, 0);
          return drawing.getImageData(0, 0, bitmap.width, bitmap.height).data;
        }),
      );
      const differs = (a: Uint8ClampedArray, b: Uint8ClampedArray, at: number) =>
        Math.abs(a[at] - b[at]) + Math.abs(a[at + 1] - b[at + 1]) + Math.abs(a[at + 2] - b[at + 2]) > changedThreshold;
      // Magenta is high red and blue with low green.
      const magenta = (image: Uint8ClampedArray, at: number) =>
        Math.max(0, Math.min(image[at], image[at + 2]) - image[at + 1]);

      let changed = 0;
      let stillChanged = 0;
      let magentaPixels = 0;
      let firstStrength = 0;
      let secondStrength = 0;
      let thirdStrength = 0;
      for (let at = 0; at < first.length; at += 4) {
        if (differs(first, second, at)) {
          changed += 1;
          if (differs(first, third, at)) stillChanged += 1;
        }
        if (magenta(second, at) - magenta(first, at) > magentaThreshold) {
          magentaPixels += 1;
          firstStrength += magenta(first, at);
          secondStrength += magenta(second, at);
          thirdStrength += magenta(third, at);
        }
      }
      return {
        changedPixels: changed,
        shareStillChanged: changed ? stillChanged / changed : 0,
        magentaPixels,
        magentaLevel: magentaPixels ? (thirdStrength - firstStrength) / (secondStrength - firstStrength) : 0,
      };
    },
    {
      images: [first, second, third].map((image) => image.toString('base64')),
      changedThreshold: changedPixelThreshold,
      magentaThreshold: magentaPixelThreshold,
    },
  );
}

export async function changedPixels(page: Page, before: Buffer, after: Buffer): Promise<number> {
  return (await compare(page, before, after, after)).changedPixels;
}

export async function magentaPixels(page: Page, before: Buffer, after: Buffer): Promise<number> {
  return (await compare(page, before, after, after)).magentaPixels;
}

/** How magenta the painted pixels are now: 0 as before painting, 1 as just painted. */
export async function magentaLevel(page: Page, before: Buffer, painted: Buffer, now: Buffer): Promise<number> {
  return (await compare(page, before, painted, now)).magentaLevel;
}

/** The share of the pixels the layer changed that still look changed now. */
export async function shareStillChanged(page: Page, before: Buffer, withLayer: Buffer, now: Buffer): Promise<number> {
  return (await compare(page, before, withLayer, now)).shareStillChanged;
}

/** Clicks Display in Available Layers and waits until the layer is drawn on the map. */
export async function displayDesignationLayer(page: Page, name: string): Promise<{ before: Buffer; withLayer: Buffer }> {
  const { whenServicesRespond } = observeLiveReadiness(page);
  const before = await settledMap(page);
  await availableLayerToggle(page, name).click();
  await expect(displayedLayerControls(page, name).eye).toHaveAttribute('aria-pressed', 'true');
  await whenServicesRespond(async () => {
    await expect
      .poll(async () => changedPixels(page, before, await screenshotMap(page)), {
        message: `${name} is drawn on the map`,
        timeout: 30_000,
      })
      .toBeGreaterThan(minimumDrawnPixels);
  });
  return { before, withLayer: await settledMap(page) };
}
