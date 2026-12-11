import { expect, test, type Locator } from '@playwright/test';
import { allowPublicFilesFromLocalApp } from '../../../../support/browser/public-file-cors.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

const explanation =
  'Usa una capa de biomasa aérea y subterránea. Fórmula: suma del valor de biomasa × área del píxel en el escenario seleccionado.';
const sourceLabel = 'Fuente: Spawn et al. 2020';
const sourceAddress = 'https://www.nature.com/articles/s41597-020-0444-4';

test.use({ viewport: { width: 1280, height: 800 } });

/**
 * Share of points across the box where the box itself is what a person sees. A point that a parent cuts off,
 * that something else covers, or that falls outside the window counts as hidden.
 */
function shareOfBoxShowing(box: Locator): Promise<number> {
  return box.evaluate((element: HTMLElement) => {
    // elementFromPoint skips anything the pointer passes through, even when it is fully visible. Whether the
    // pointer can reach the box is checked separately, so let the box take the pointer while it is measured.
    const pointerEvents = element.style.pointerEvents;
    element.style.pointerEvents = 'auto';
    const { left, top, right, bottom } = element.getBoundingClientRect();
    const steps = (from: number, to: number) =>
      Array.from({ length: 41 }, (_, index) => from + ((to - from) * index) / 40);
    const points = steps(left + 3, right - 3).flatMap((x) =>
      steps(top + 3, bottom - 3).map((y) => [x, y] as const),
    );
    const showing = points.filter(([x, y]) => element.contains(document.elementFromPoint(x, y)));
    element.style.pointerEvents = pointerEvents;
    return showing.length / points.length;
  });
}

test.describe('FBT-052', () => {
  test('Opening the Total Carbon help in Spanish shows the whole explanation and its source link.', async ({
    page,
  }) => {
    // The public catalog download alone can take 40 seconds on a slow connection.
    test.setTimeout(150_000);
    await narrateCatalogTest('FBT-052');
    const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);
    await allowPublicFilesFromLocalApp(page.context());

    const carbonName = page.locator('p').filter({ hasText: /^\s*Carbono total/ });
    const helpIcon = carbonName.getByRole('button');
    const helpBox = carbonName.getByRole('tooltip');
    const sourceLink = helpBox.getByRole('link', { name: sourceLabel });

    try {
      await test.step('A Spanish reader opens a scenario', async () => {
        await whenServicesRespond(async () => {
          await page.goto('/');
          const welcome = page.getByRole('dialog', {
            name: /Vea el recorrido|Watch the walkthrough/,
          });
          await welcome.getByRole('button', { name: 'ES', exact: true }).click();
          await welcome.getByRole('button', { name: 'Cerrar', exact: true }).click();
          await page.getByRole('button', { name: 'Seleccionar escenario' }).click();
          await page.getByRole('button', { name: 'Ver mapa' }).click({ timeout: 90_000 });
          await expect(helpIcon).toBeVisible({ timeout: 30_000 });
        });
      });

      await test.step('Pointing at the icon beside "Carbono total" shows the full explanation', async () => {
        await helpIcon.hover();
        await expect(helpBox).toBeVisible();
        await expect(helpBox).toContainText(explanation);
        await expect(sourceLink).toBeVisible();
      });

      await test.step('No part of the help box is cut off or covered', async () => {
        await expect
          .poll(() => shareOfBoxShowing(helpBox), { message: 'share of the help box showing' })
          .toBe(1);
      });
      await test.info().attach('help box as shown', {
        body: await page.screenshot(),
        contentType: 'image/png',
      });

      await test.step('Moving down and across to the source link keeps the help open', async () => {
        const icon = (await helpIcon.boundingBox())!;
        const link = (await sourceLink.boundingBox())!;
        const iconX = icon.x + icon.width / 2;
        const linkX = link.x + link.width / 2;
        const linkY = link.y + link.height / 2;
        // Small steps, as a hand moves: a jump straight to the link would skip the gap under the icon.
        await page.mouse.move(iconX, linkY, { steps: Math.ceil(linkY - icon.y) });
        await page.mouse.move(linkX, linkY, { steps: Math.ceil(Math.abs(linkX - iconX)) || 1 });
        // The help closes as soon as the pointer leaves it; give that time to happen.
        await page.waitForTimeout(500);
        await expect(helpBox).toBeVisible();
        expect(
          await sourceLink.evaluate((element) => {
            const { left, top, width, height } = element.getBoundingClientRect();
            return element.contains(
              document.elementFromPoint(left + width / 2, top + height / 2),
            );
          }),
          'the source link is what the pointer is on',
        ).toBe(true);
        await expect(sourceLink).toHaveAttribute('href', sourceAddress);
      });
    } finally {
      await test.info().attach('live network summary', {
        body: JSON.stringify(networkSummary(), null, 2),
        contentType: 'application/json',
      });
    }
  });
});
