import { expect, test } from '../../../../support/browser/vercel-preview-bypass.ts';
import {
  displayNationalLayer,
  drawAreaOfInterest,
  openScenarioOverview,
  openSiteSignedOutInEnglish,
} from '../../../../support/browser/migration-site-tour.ts';
import { openScenarioFinder, viewMap } from '../../../../support/browser/regional-files-in-app.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import {
  disallowedRequests,
  formatTargetHostReport,
  recordTargetRequests,
  targetHostReport,
} from '../../../../support/network/target-host-report.ts';
import { resolveTestTarget } from '../../../../support/targets/test-target-profile.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

const target = resolveTestTarget();

/** National public layers in the default scenario's layer list, each with the file its display loads. */
const nationalLayers = [
  { name: 'Ramsar Wetlands', fileName: 'ramsar.geojson' },
  { name: 'Biosphere Reserves', fileName: 'biosphere_reserves.geojson' },
  { name: 'Forest Reserves under Law 2 of 1959', fileName: 'reservas_forestales_ley_2_1959.geojson' },
];

test.describe('FBT-033', () => {
  test(
    "Browsing the map signed out loads every layer, metadata file, and metric from the target's own hosts, and nothing from Vercel or Spatial Lab's VM.",
    async ({ page }) => {
      test.setTimeout(120_000);
      await narrateCatalogTest('FBT-033');
      const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);
      const recorder = recordTargetRequests(page.context(), target.networkAllowlist);

      try {
        await test.step('A signed-out visitor opens the site in English', async () => {
          await openSiteSignedOutInEnglish(page, whenServicesRespond);
        });

        await test.step('The visitor loads the default national scenario and displays three national public layers', async () => {
          await openScenarioFinder(page);
          await viewMap(page, whenServicesRespond);
          for (const { name, fileName } of nationalLayers) {
            await displayNationalLayer(page, name, fileName, whenServicesRespond);
          }
        });

        await test.step('The visitor opens the scenario overview and its metrics load', async () => {
          await openScenarioOverview(page, recorder.requests, whenServicesRespond);
        });

        await test.step('The visitor draws an area of interest and the Metrics API answers for it', async () => {
          await drawAreaOfInterest(page, target.apiUrl, recorder.requests, whenServicesRespond);
        });
      } finally {
        recorder.stop();
        const report = targetHostReport(recorder.requests, target.name);
        await test.info().attach('requests by host (200 and 206 first)', {
          body: formatTargetHostReport(report),
          contentType: 'text/plain',
        });
        await test.info().attach('requests by host (JSON)', {
          body: JSON.stringify(report, null, 2),
          contentType: 'application/json',
        });
        await test.info().attach('live network summary', {
          body: JSON.stringify(networkSummary(), null, 2),
          contentType: 'application/json',
        });
      }

      const { forbidden, unknown } = disallowedRequests(recorder.requests);
      await test.step(`No request went to a host the ${target.name} profile forbids, whatever its status`, async () => {
        expect(forbidden, 'requests to forbidden hosts (method, outcome, address)').toEqual([]);
      });

      await test.step(`No request went to a host the ${target.name} profile does not list`, async () => {
        expect(unknown, 'requests to unknown hosts (method, outcome, address)').toEqual([]);
      });
    },
  );
});
