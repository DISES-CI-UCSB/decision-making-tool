import { expect, type Locator, type Page } from '@playwright/test';
import type { RecordedTargetRequest } from '../network/target-host-report.ts';
import { isSuccessfulFileStatus } from '../network/target-host-report.ts';
import { layerDisplayToggle, mapLayersPanel } from './regional-files-in-app.ts';

/**
 * Steps Migration Tests (provisional name) take through a deployed site: open it signed out in English, look at the
 * scenario overview, and draw an area of interest. Layer display and the scenario finder come from
 * regional-files-in-app.ts. Every wait is for something the page shows or a request it made.
 */

type WhenServicesRespond = (action: () => Promise<void>) => Promise<void>;

/** Opens the site with no saved sign-in, closes the welcome video, and switches the (Spanish by default) app to English. */
export async function openSiteSignedOutInEnglish(page: Page, whenServicesRespond: WhenServicesRespond): Promise<void> {
  await whenServicesRespond(async () => {
    await page.goto('/');
    await page
      .getByRole('dialog', { name: /Vea el recorrido|Watch the walkthrough/ })
      .getByRole('button', { name: /^(Cerrar|Close)$/ })
      .click();
    const switchToEnglish = page.locator('#foundation-header-language-toggle-link-en');
    if (await switchToEnglish.isVisible()) await switchToEnglish.click();
    await expect(page.getByRole('button', { name: 'Login / Register' })).toBeVisible();
  });
}

/**
 * A national layer's card in the available-layer list. Its name is a plain label, not a button, so the card is
 * found by its `Download <name>` button.
 */
function nationalLayerCard(page: Page, name: string): Locator {
  return mapLayersPanel(page)
    .getByRole('article')
    .filter({ has: page.getByRole('button', { name: `Download ${name}`, exact: true }) })
    .filter({ hasNot: page.getByRole('article') });
}

/** Turns on a national layer's display and waits until its file has loaded and the layer reads as displayed. */
export async function displayNationalLayer(
  page: Page,
  name: string,
  fileName: string,
  whenServicesRespond: WhenServicesRespond,
): Promise<void> {
  const fileLoaded = page.waitForResponse(
    (response) => decodeURIComponent(new URL(response.url()).pathname).endsWith(`/${fileName}`) && response.ok(),
    { timeout: 30_000 },
  );
  await nationalLayerCard(page, name).getByRole('button', { name: 'Display', exact: true }).click();
  await whenServicesRespond(async () => {
    await fileLoaded;
  });
  await expect(layerDisplayToggle(page, name)).toHaveAttribute('aria-pressed', 'true');
}

const analysisTab = (page: Page, name: 'Overview' | 'Area of Interest') =>
  page.getByRole('tablist', { name: 'Right sidebar view tabs' }).getByRole('tab', { name, exact: true });

/** True for a scenario metrics file (an object key with `.metrics`) that loaded with 200 or 206. */
const loadedMetricsFile = ({ address, status, failure }: RecordedTargetRequest) =>
  address.includes('.metrics') && failure === null && isSuccessfulFileStatus(status);

/** Selects the Overview tab and waits until a scenario metrics file has loaded. */
export async function openScenarioOverview(
  page: Page,
  requests: readonly RecordedTargetRequest[],
  whenServicesRespond: WhenServicesRespond,
): Promise<void> {
  await analysisTab(page, 'Overview').click();
  await expect(analysisTab(page, 'Overview')).toHaveAttribute('aria-selected', 'true');
  await whenServicesRespond(async () => {
    await expect
      .poll(() => requests.some(loadedMetricsFile), {
        message: 'a scenario metrics file loaded with 200 or 206',
        timeout: 30_000,
      })
      .toBe(true);
  });
}

/**
 * Opens the Area of Interest tab, presses Draw area, and draws a small triangle in the middle of the map with three
 * clicks, the last one a double-click that finishes the shape. Waits until the panel names the custom area and the
 * Metrics API at `apiUrl` has answered one of the page's area requests with 200.
 */
export async function drawAreaOfInterest(
  page: Page,
  apiUrl: string,
  requests: readonly RecordedTargetRequest[],
  whenServicesRespond: WhenServicesRespond,
): Promise<void> {
  await analysisTab(page, 'Area of Interest').click();
  await expect(analysisTab(page, 'Area of Interest')).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('button', { name: 'Draw an area of interest on the map' }).click();
  await expect(page.getByRole('button', { name: 'Cancel drawing the custom area' })).toBeVisible();

  const map = page.locator('#map-view-container');
  const box = await map.boundingBox();
  if (!box) throw new Error('The map is not on screen.');
  const centerX = box.x + box.width / 2;
  const centerY = box.y + box.height / 2;
  await page.mouse.click(centerX - 40, centerY + 30);
  await page.mouse.click(centerX + 40, centerY + 30);
  await page.mouse.dblclick(centerX, centerY - 40);

  await whenServicesRespond(async () => {
    await expect(page.getByRole('heading', { name: 'Custom drawn AOI', exact: true })).toBeVisible({ timeout: 20_000 });
    await expect
      .poll(
        () =>
          requests.some(
            ({ address, method, status }) => method === 'POST' && address.startsWith(`${apiUrl}/`) && status === 200,
          ),
        { message: `an area request to ${apiUrl} answered with 200`, timeout: 45_000 },
      )
      .toBe(true);
  });
}
