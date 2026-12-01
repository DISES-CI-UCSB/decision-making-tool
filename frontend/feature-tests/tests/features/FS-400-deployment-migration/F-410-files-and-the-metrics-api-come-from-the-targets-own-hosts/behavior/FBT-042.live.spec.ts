import { expect, test } from '@playwright/test';
import { signInDeployedSite } from '../../../../support/browser/deployed-site-sign-in.ts';
import {
  chooseSirapRegion,
  displayLayer,
  openScenarioFinder,
  privateFileProxyPath,
  viewMap,
} from '../../../../support/browser/regional-files-in-app.ts';
import {
  createTestAccountFactory,
  type TestAccount,
  type TestAccountFactory,
} from '../../../../support/downloads/test-accounts.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import {
  disallowedRequests,
  formatTargetHostReport,
  isSuccessfulFileStatus,
  recordTargetRequests,
  targetHostReport,
  type RecordedTargetRequest,
} from '../../../../support/network/target-host-report.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';
import { resolveTestTarget } from '../../../../support/targets/test-target-profile.ts';

const target = resolveTestTarget();
const privateBucketPrefix = `https://storage.googleapis.com/${target.privateBucket}/`;
/** A site that cannot reach the bucket directly reads signed links through its own same-origin proxy. */
const siteProxyPrefix = `${target.siteUrl}${privateFileProxyPath}`;

/** An Orinoquía file is a stored file whose path names Orinoquía. Catalog manifests are not files here. */
function decodedAddress(address: string): string {
  try {
    return decodeURIComponent(address);
  } catch {
    return address;
  }
}
const isOrinoquiaFile = ({ address }: RecordedTargetRequest) =>
  /orinoqu/i.test(decodedAddress(address)) && !address.endsWith('/manifest.json');
const isSignedPrivateBucketRead = ({ address, signed }: RecordedTargetRequest) =>
  signed && (address.startsWith(privateBucketPrefix) || address.startsWith(siteProxyPrefix));
const isSigningRequest = ({ method, address }: RecordedTargetRequest) =>
  method === 'POST' && address.endsWith('/downloads/signed-url');

test.describe('FBT-042', () => {
  let factory: TestAccountFactory;
  let orinoquiaUser: TestAccount;

  test.beforeAll(async () => {
    test.setTimeout(60_000);
    factory = createTestAccountFactory();
    orinoquiaUser = await factory.create({
      status: 'active',
      role: 'sirap-user',
      allowedSirapIds: ['orinoquia'],
      authenticator: true,
      signInWithAuthenticator: false,
    });
  });

  test.afterAll(async () => {
    test.setTimeout(60_000);
    await factory?.cleanUp();
  });

  test(
    "A signed-in regional user's map loads public files from the target's public bucket, regional files through signed links from its private bucket, and metrics from its own API.",
    async ({ page, baseURL }) => {
      test.setTimeout(120_000);
      await narrateCatalogTest('FBT-042');
      const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);
      const recorder = recordTargetRequests(page.context(), target.networkAllowlist);
      const orinoquiaFiles = () => recorder.requests.filter(isOrinoquiaFile);
      const signingRequests = () => recorder.requests.filter(isSigningRequest);

      try {
        await test.step('An Orinoquia user, signed in outside the browser, opens the site and the app shows them signed in', async () => {
          await signInDeployedSite(page, baseURL!, orinoquiaUser);
        });

        await test.step('The user opens an Orinoquia scenario and displays Orinoquía Savannas', async () => {
          await openScenarioFinder(page);
          await chooseSirapRegion(page, 'SIRAP Orinoquía');
          await viewMap(page, whenServicesRespond);
          await displayLayer(page, 'Orinoquía Savannas', 'orinoquia_savannas.geojson', whenServicesRespond);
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
        await test.info().attach('Orinoquia file and signing requests (no query strings)', {
          body: JSON.stringify({ orinoquiaFiles: orinoquiaFiles(), signingRequests: signingRequests() }, null, 2),
          contentType: 'application/json',
        });
        await test.info().attach('live network summary', {
          body: JSON.stringify(networkSummary(), null, 2),
          contentType: 'application/json',
        });
      }

      const { forbidden, unknown } = disallowedRequests(recorder.requests);
      await test.step(`No request went to a host the ${target.name} profile forbids or does not list`, async () => {
        expect.soft(forbidden, 'requests to forbidden hosts (method, outcome, address)').toEqual([]);
        expect.soft(unknown, 'requests to unknown hosts (method, outcome, address)').toEqual([]);
      });

      await test.step(`Orinoquia files came from ${privateBucketPrefix} with a signature`, async () => {
        const loaded = orinoquiaFiles().filter(
          (request) => isSignedPrivateBucketRead(request) && request.failure === null && isSuccessfulFileStatus(request.status),
        );
        expect.soft(loaded.length, 'Orinoquia files loaded with 200 or 206 through a signed private-bucket link').toBeGreaterThan(0);
        expect
          .soft(
            orinoquiaFiles()
              .filter((request) => !isSignedPrivateBucketRead(request))
              .map(({ address, signed }) => `${signed ? 'signed' : 'unsigned'} ${address}`),
            'Orinoquia file requests that were not a signed private-bucket read',
          )
          .toEqual([]);
      });

      await test.step(`Every signing request went to the target's own API, ${target.apiUrl}`, async () => {
        expect.soft(signingRequests().length, 'POST requests to /downloads/signed-url').toBeGreaterThan(0);
        expect
          .soft(
            signingRequests()
              .filter(({ address }) => !address.startsWith(`${target.apiUrl}/`))
              .map(({ address }) => address),
            `signing requests sent somewhere other than ${target.apiUrl}`,
          )
          .toEqual([]);
      });
    },
  );
});
