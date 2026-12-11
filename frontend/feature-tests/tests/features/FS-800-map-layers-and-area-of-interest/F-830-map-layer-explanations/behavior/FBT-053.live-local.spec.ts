import { expect, test } from '@playwright/test';
import { allowPublicFilesFromLocalApp } from '../../../../support/browser/public-file-cors.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

/** The wording approved in UCS-223. It comes from the ticket, not from the app source. */
const approvedDescription =
  'Esta capa es una representación simplificada de los ecosistemas continentales, costeros y marinos (MEC) de Colombia del IDEAM para el año 2024. Si bien el modelo contempla las 429 clases distintas de regiones de biomas del IAvH presentes en el conjunto de datos, esta capa muestra los biomas principales (gran bioma) con un menor nivel de detalle.';

/** The row's help button is named by id because its accessible label is English in every language. */
const ecosystemRow = 'group-ecosystems-layer-ecosistemas';

test.describe('FBT-053', () => {
  test('A Spanish-language user sees the approved description in the ecosystem layer help.', async ({
    page,
    context,
  }) => {
    await narrateCatalogTest('FBT-053');
    await allowPublicFilesFromLocalApp(context);
    const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);

    try {
      await test.step('A visitor opens the app and chooses Spanish', async () => {
        await whenServicesRespond(async () => {
          await page.goto('/');
          const welcome = page.getByRole('dialog');
          await welcome.getByRole('button', { name: 'ES', exact: true }).click();
          await welcome.getByRole('button', { name: 'Cerrar', exact: true }).click();
        });
      });

      await test.step('They load a scenario', async () => {
        await whenServicesRespond(async () => {
          await page.getByRole('button', { name: 'Seleccionar escenario' }).click();
          const viewMap = page.getByRole('button', { name: 'Ver mapa', exact: true });
          // The button stays disabled until the published catalog, about 72 MB, has downloaded.
          await expect(viewMap).toBeEnabled({ timeout: 60_000 });
          await viewMap.click();
          await expect(page.getByRole('button', { name: /^Ecosistemas\s*\d+ capas/ })).toBeVisible({
            timeout: 30_000,
          });
        });
      });

      await test.step('They open the help for "Ecosistemas (Familia de bioma)"', async () => {
        await page.getByRole('button', { name: /^Ecosistemas\s*\d+ capas/ }).click();
        await page.locator(`#map-layers-layer-row-info-button-${ecosystemRow}`).click();
      });

      await test.step('The pop-up is on screen and reads exactly the approved Spanish description', async () => {
        const help = page.locator(`#map-layers-layer-row-info-popover-${ecosystemRow}`);
        await expect(help).toBeInViewport({ ratio: 1 });
        // A trial click fails if anything covers the pop-up. It clicks nothing.
        await help.click({ trial: true });
        await expect(help).toHaveText(approvedDescription, { useInnerText: true });
        await test.info().attach('the help pop-up', {
          body: await page.screenshot(),
          contentType: 'image/png',
        });
      });
    } finally {
      await test.info().attach('live network summary', {
        body: JSON.stringify(networkSummary(), null, 2),
        contentType: 'application/json',
      });
    }
  });
});
