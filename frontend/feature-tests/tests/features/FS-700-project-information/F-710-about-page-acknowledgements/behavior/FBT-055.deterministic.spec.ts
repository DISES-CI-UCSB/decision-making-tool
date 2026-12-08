import { expect, test } from '../../../../support/browser/deterministic-network';

// The expected wording is written out here, from UCS-255, so a changed translation file cannot change it.
const ENGLISH =
  'We acknowledge support for the development of the species distribution models from the National Geographic Society through the “AI for Earth Innovation Grant” program (Grant NGS-86896T-21) and NASA (Grants 80NSSC18K0406 and 80NSSC21K1351).';
const SPANISH =
  'Agradecimientos por el apoyo para el desarrollo de los modelos de distribución de especies a National Geographic Society a través de la convocatoria «AI for Earth Innovation Grant» (Grant NGS-86896T-21) y NASA (Grants 80NSSC18K0406 y 80NSSC21K1351).';

// Outside addresses the app contacts while the About page opens. None of them supplies the wording under test,
// so each gets an empty reply. Any other outside request still fails the test.
const STOOD_IN = [
  'https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/',
  'https://js.arcgis.com/',
  'https://fonts.googleapis.com/',
  'https://cdnjs.cloudflare.com/',
];

test('A visitor to the About page sees the species-model funding acknowledgement in their chosen language.', async ({
  page,
}) => {
  await page.route(
    (url) => STOOD_IN.some((prefix) => url.href.startsWith(prefix)),
    (route) =>
      route.fulfill({ status: 200, headers: { 'access-control-allow-origin': '*' }, body: '' }),
  );
  await page.goto('/about');
  const acknowledgements = page.locator('#about-page-acknowledgements');

  // The section is at the bottom of the page. Scrolling to it lets a person watching the run see it.
  await acknowledgements.scrollIntoViewIfNeeded();
  await expect(acknowledgements.getByText(ENGLISH, { exact: true })).toBeVisible();
  await expect(acknowledgements).not.toContainText(SPANISH);

  await page.getByRole('banner').getByText('ES', { exact: true }).click();

  await expect(acknowledgements.getByText(SPANISH, { exact: true })).toBeVisible();
  await expect(acknowledgements).not.toContainText(ENGLISH);
});
