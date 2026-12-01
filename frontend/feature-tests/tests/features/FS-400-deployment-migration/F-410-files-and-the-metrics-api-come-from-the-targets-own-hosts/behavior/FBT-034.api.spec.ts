import { expect, test, type APIRequestContext } from '@playwright/test';
import { mapWithConcurrency } from '../../../../support/downloads/bounded-concurrency.ts';
import {
  loadRegionalFileInventory,
  ManifestsUnavailableError,
  type RegionalFileInventory,
} from '../../../../support/downloads/regional-files.ts';
import { serviceConfig } from '../../../../support/downloads/service-config.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';
import { resolveTestTarget } from '../../../../support/targets/test-target-profile.ts';

const target = resolveTestTarget();
const sampleKeysShown = 5;

type Verdict = 'passed' | 'failed' | 'inconclusive';
interface FileOutcome {
  objectName: string;
  verdict: Verdict;
  /** Status code or error text. */
  detail: string;
}

function publicBucketAddress(objectName: string): string {
  return `${target.publicBlobHost}/${objectName.split('/').map(encodeURIComponent).join('/')}`;
}

const isTransientStatus = (status: number) => status === 429 || status >= 500;

/**
 * Status of an anonymous request, or the first line of the error when no reply arrived. A request that got no
 * reply at all is sent once more; any status, including 429 or 5xx, is kept as it came.
 */
async function anonymousStatus(
  request: APIRequestContext,
  url: string,
  method: 'GET' | 'HEAD',
): Promise<number | string> {
  const first = await anonymousStatusOnce(request, url, method);
  return typeof first === 'number' ? first : anonymousStatusOnce(request, url, method);
}

async function anonymousStatusOnce(
  request: APIRequestContext,
  url: string,
  method: 'GET' | 'HEAD',
): Promise<number | string> {
  try {
    const response =
      method === 'GET'
        ? await request.get(url, { headers: { Range: 'bytes=0-1023' }, maxRedirects: 0 })
        : await request.head(url, { maxRedirects: 0 });
    if (method === 'GET') await response.body();
    return response.status();
  } catch (error) {
    return (error as Error).message.split('\n')[0];
  }
}

function classify(objectName: string, status: number | string, expected: number[]): FileOutcome {
  if (typeof status === 'string') return { objectName, verdict: 'inconclusive', detail: `no reply (${status})` };
  if (expected.includes(status)) return { objectName, verdict: 'passed', detail: String(status) };
  if (isTransientStatus(status)) return { objectName, verdict: 'inconclusive', detail: String(status) };
  return { objectName, verdict: 'failed', detail: String(status) };
}

function countBy(values: string[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const value of values) counts[value] = (counts[value] ?? 0) + 1;
  return counts;
}

test.describe('FBT-034', () => {
  let inventory: RegionalFileInventory;

  test.beforeAll(async () => {
    test.setTimeout(120_000);
    try {
      inventory = await loadRegionalFileInventory();
    } catch (error) {
      if (error instanceof ManifestsUnavailableError) {
        throw new Error(`INCONCLUSIVE: the published manifests could not be read. ${error.message}`);
      }
      throw error;
    }
  });

  test(
    "Every public file the app lists opens from the target's public bucket without sign-in, and no regional file is in it.",
    async ({ request }) => {
      test.setTimeout(300_000);
      await narrateCatalogTest('FBT-034');
      /** Colombia-wide files are national data the app loads next to regional solutions, so they are public too. */
      const publicFiles = [...new Set([...inventory.nationalFiles, ...inventory.colombiaWide])].sort();
      const regionalFiles = [
        ...new Set([
          ...inventory.files.map(({ objectName }) => objectName),
          ...inventory.usedByMoreThanOneRegion.map(({ objectName }) => objectName),
        ]),
      ].sort();
      const concurrency = serviceConfig.bulkCheckConcurrency;

      await test.step(`The Runtime Catalog at ${target.catalogReleaseIndexUrl} lists public and regional files`, async () => {
        test.info().annotations.push({
          type: 'Files listed',
          description:
            `${publicFiles.length} public (national and Colombia-wide), ${regionalFiles.length} regional, ` +
            `from ${inventory.manifestUrls.length} manifests. ${inventory.sharedWithNational.length} regional ` +
            `keys also used nationally count as public.`,
        });
        expect(publicFiles.length, 'public files listed in the published manifests').toBeGreaterThan(0);
      });

      let publicOutcomes: FileOutcome[] = [];
      let regionalOutcomes: FileOutcome[] = [];
      await test.step(`Every file is requested anonymously from ${target.publicBlobHost}/`, async () => {
        [publicOutcomes, regionalOutcomes] = await Promise.all([
          mapWithConcurrency(publicFiles, concurrency, async (objectName) =>
            classify(objectName, await anonymousStatus(request, publicBucketAddress(objectName), 'GET'), [200, 206]),
          ),
          mapWithConcurrency(regionalFiles, concurrency, async (objectName) =>
            classify(objectName, await anonymousStatus(request, publicBucketAddress(objectName), 'HEAD'), [403, 404]),
          ),
        ]);
      });

      const checks = [
        { title: 'opens with 200 or 206 without sign-in', key: 'publicFilesOpen', outcomes: publicOutcomes, kind: 'public' },
        { title: 'is absent (404 or 403)', key: 'regionalFilesAbsent', outcomes: regionalOutcomes, kind: 'regional' },
      ];
      const report: Record<string, unknown> = {
        target: target.name,
        publicBucket: target.publicBlobHost,
        manifests: inventory.manifestUrls,
      };
      let definiteFailures = 0;
      const inconclusiveReasons: string[] = [];
      for (const { title, key, outcomes, kind } of checks) {
        const failed = outcomes.filter(({ verdict }) => verdict === 'failed');
        const inconclusive = outcomes.filter(({ verdict }) => verdict === 'inconclusive');
        report[key] = {
          checked: outcomes.length,
          byStatus: countBy(outcomes.map(({ detail }) => detail)),
          failed,
          inconclusive,
        };
        await test.step(`Every ${kind} file in the target's public bucket ${title}`, async () => {
          definiteFailures += failed.length;
          if (inconclusive.length) {
            inconclusiveReasons.push(
              `${kind}: ${inconclusive.length} files (${JSON.stringify(countBy(inconclusive.map(({ detail }) => detail)))})`,
            );
          }
          expect
            .soft(
              failed.length,
              `${failed.length} of ${outcomes.length} ${kind} files fail: ${title}. ` +
                `By status: ${JSON.stringify(countBy(failed.map(({ detail }) => detail)))}. ` +
                `First keys: ${failed
                  .slice(0, sampleKeysShown)
                  .map(({ objectName }) => objectName)
                  .join(', ')}`,
            )
            .toBe(0);
        });
      }

      await test.info().attach('FBT-034 findings (object keys and statuses only)', {
        body: JSON.stringify(report, null, 2),
        contentType: 'application/json',
      });

      if (definiteFailures === 0 && inconclusiveReasons.length > 0) {
        throw new Error(`INCONCLUSIVE: rate limited or unreachable. ${inconclusiveReasons.join('; ')}`);
      }
    },
  );
});
