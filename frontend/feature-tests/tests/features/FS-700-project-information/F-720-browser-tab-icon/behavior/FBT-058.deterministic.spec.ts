import { createHash } from 'node:crypto';
import { expect, test } from '../../../../support/browser/deterministic-network';

// SHA-256 of the Angular-default favicon.ico this app shipped before UCS-414 (from commit fc3202b5).
const ANGULAR_DEFAULT_ICO_SHA256 =
  'f9102be80297c0529207607be5277b4f90bca89d65988fa1771b91c7894e815f';
// Canopy green, the app's brand color (--color-canopy-500 in styles.scss).
const CANOPY_GREEN = '#2f7d3d';

// Outside addresses the app contacts while the page opens. None supplies the icon, so each gets an empty reply.
const STOOD_IN = [
  'https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/',
  'https://js.arcgis.com/',
  // The map may start loading its basemap before the test ends.
  'https://services.arcgisonline.com/',
  'https://cdn.arcgis.com/',
  'https://basemaps.arcgis.com/',
  'https://basemaps-api.arcgis.com/',
  'https://www.arcgis.com/',
  'https://fonts.googleapis.com/',
  'https://cdnjs.cloudflare.com/',
];

test('The browser tab shows the Prioritizing Nature icon, not the Angular default.', async ({
  page,
}) => {
  await page.route(
    (url) => STOOD_IN.some((prefix) => url.href.startsWith(prefix)),
    (route) =>
      route.fulfill({ status: 200, headers: { 'access-control-allow-origin': '*' }, body: '' }),
  );
  await page.goto('/');

  const icons = await page
    .locator('link[rel="icon"]')
    .evaluateAll((links) =>
      links.map((l) => ({ type: l.getAttribute('type'), href: l.getAttribute('href') })),
    );
  const svgLink = icons.find((i) => i.type === 'image/svg+xml');
  const icoLink = icons.find((i) => i.type === 'image/x-icon');
  expect(svgLink?.href, 'the page declares an SVG icon').toBeTruthy();
  expect(icoLink?.href, 'the page declares an ICO icon').toBeTruthy();

  await test.step('The SVG icon loads and uses the canopy green', async () => {
    const response = await page.request.get(new URL(svgLink!.href!, page.url()).href);
    expect(response.status()).toBe(200);
    expect(response.headers()['content-type']).toContain('image/svg+xml');
    expect((await response.text()).toLowerCase()).toContain(CANOPY_GREEN);
  });

  await test.step('The ICO icon loads, holds 16, 32 and 48 px images, and is not the Angular default', async () => {
    const response = await page.request.get(new URL(icoLink!.href!, page.url()).href);
    expect(response.status()).toBe(200);
    expect(response.headers()['content-type']).toContain('image/');
    const bytes = await response.body();
    expect(bytes.readUInt16LE(0), 'ICO reserved field').toBe(0);
    expect(bytes.readUInt16LE(2), 'ICO type field (1 = icon)').toBe(1);
    const count = bytes.readUInt16LE(4);
    const sizes = Array.from({ length: count }, (_, i) => bytes[6 + i * 16] || 256).sort(
      (a, b) => a - b,
    );
    expect(sizes).toEqual(expect.arrayContaining([16, 32, 48]));
    expect(createHash('sha256').update(bytes).digest('hex')).not.toBe(ANGULAR_DEFAULT_ICO_SHA256);
  });
});
