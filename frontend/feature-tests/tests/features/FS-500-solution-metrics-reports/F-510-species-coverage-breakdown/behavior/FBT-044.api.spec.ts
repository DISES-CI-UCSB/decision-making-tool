import { expect, test, type APIRequestContext } from '@playwright/test';
import { mapWithConcurrency } from '../../../../support/downloads/bounded-concurrency.ts';
import { requestSignedUrl } from '../../../../support/downloads/service-client.ts';
import { serviceConfig } from '../../../../support/downloads/service-config.ts';
import {
  createTestAccountFactory,
  type TestAccount,
  type TestAccountFactory,
} from '../../../../support/downloads/test-accounts.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';
import { resolveTestTarget } from '../../../../support/targets/test-target-profile.ts';

const target = resolveTestTarget();
const sampleIdsShown = 5;
/** Regional compact metrics files run to hundreds of megabytes, so each request gets a long allowance. */
const requestTimeoutMs = 240_000;

type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };
type JsonObject = { [key: string]: JsonValue };

interface SolutionRecord {
  id: string;
  /** The SIRAP region of a regional solution; empty for a national one. */
  sirapId: string;
  metadataUrl: string | null;
  compactUrl: string | null;
  goalsUrl: string | null;
}

/** One species total the app can show, compared with the summary CSV count it must not exceed. */
interface ReportedTotal {
  field: string;
  reported: number;
  csv: number;
}

interface SolutionOutcome {
  id: string;
  verdict: 'passed' | 'failed' | 'inconclusive';
  detail?: string;
  summaryCsvUrl?: string;
  /** Ecosystem-only solutions list no species, so their post-hoc species outcomes use the species universe. */
  comparedAgainst?: 'summary CSV' | 'species universe';
  csvCounts?: Record<string, number>;
  overReported?: ReportedTotal[];
  underReported?: ReportedTotal[];
}

/** What one solution's files say, before the release-wide species universe is known. */
interface SolutionReading {
  id: string;
  unreadable?: Pick<SolutionOutcome, 'verdict' | 'detail'>;
  summaryCsvUrl?: string;
  species?: SummarySpecies;
  reported?: Array<[string, number]>;
}

/** Thrown for 429, 5xx, or no reply: the data could not be read, which is not a failure of the behavior. */
class UnavailableError extends Error {}

/** Addresses in the Private Layer Bucket, which the app reads only through signed links (PrivateLayerFileService). */
const privateBucketPrefix = `https://storage.googleapis.com/${serviceConfig.bucket}/`;
const isPrivateAddress = (url: string) => url.startsWith(privateBucketPrefix);

/** The object key the signing service expects, decoded the way the app's objectKeyFromBucketUrl decodes it. */
function privateObjectKey(url: string): string {
  return url.slice(privateBucketPrefix.length).split(/[?#]/, 1)[0].split('/').map(decodeURIComponent).join('/');
}

/** Turns a published address into one an anonymous fetch can read. Never logs or returns a signed link in a message. */
type ReadableAddress = (url: string) => Promise<string>;

/**
 * Swaps a Private Layer Bucket address for a signed link from the backend's Blob URL Signing Service, as the app does
 * for a signed-in user granted the file's region. Public addresses pass through unchanged.
 */
function signedLinkReader(request: APIRequestContext, account: () => Promise<TestAccount>): ReadableAddress {
  return async (url) => {
    if (!isPrivateAddress(url)) return url;
    const objectKey = privateObjectKey(url);
    let reply: Awaited<ReturnType<typeof requestSignedUrl>>;
    try {
      reply = await requestSignedUrl(request, objectKey, (await account()).idToken);
    } catch (error) {
      throw new UnavailableError(`no signed link for ${objectKey} (${(error as Error).message.split('\n')[0]})`);
    }
    if (reply.status === 429 || reply.status >= 500) {
      throw new UnavailableError(`the signing service returned ${reply.status} for ${objectKey}`);
    }
    const link = reply.body?.url;
    if (reply.status !== 200 || typeof link !== 'string') {
      throw new Error(
        `the signing service refused ${objectKey}: ${reply.status} ${reply.body?.detail?.status ?? 'no reason'}`,
      );
    }
    return link;
  };
}

/** Mirrors backend species_taxonomy.class_bucket: batching suffixes like `_1` are not taxonomy. */
const CLASS_TO_GROUP: Record<string, string> = {
  mammalia: 'mammals',
  aves: 'birds',
  amphibia: 'amphibians',
  squamata: 'reptiles',
  crocodylia: 'reptiles',
  magnoliopsida: 'plants',
  magnoliospida: 'plants',
};

function taxonGroup(className: string | undefined): string | null {
  const normalized = (className ?? '').trim().replace(/_\d+$/, '').toLowerCase();
  return CLASS_TO_GROUP[normalized] ?? null;
}

const isObject = (value: unknown): value is JsonObject =>
  typeof value === 'object' && value !== null && !Array.isArray(value);
const httpUrl = (value: unknown): string | null =>
  typeof value === 'string' && /^https?:\/\//i.test(value.trim()) ? value.trim() : null;

/** First line of an error, with any address removed so a signed link never reaches a report. */
const errorLine = (error: unknown) => (error as Error).message.split('\n')[0].replace(/https:\/\/\S+/g, '[link]');

/** Reads a published file. Messages name the published address, never the signed link it was read through. */
async function fetchText(url: string, readable: ReadableAddress = async (address) => address): Promise<string> {
  const address = await readable(url);
  const via = address === url ? '' : ' through a signed link';
  let response: Response;
  try {
    response = await fetch(address, { signal: AbortSignal.timeout(requestTimeoutMs) });
  } catch (error) {
    throw new UnavailableError(`no reply from ${url}${via} (${errorLine(error)})`);
  }
  if (response.status === 429 || response.status >= 500) {
    throw new UnavailableError(`${url}${via} returned ${response.status}`);
  }
  if (!response.ok) throw new Error(`${url}${via} returned ${response.status}`);
  try {
    return await response.text();
  } catch (error) {
    throw new UnavailableError(`reading ${url}${via} stopped (${errorLine(error)})`);
  }
}

async function fetchJsonObject(url: string, readable?: ReadableAddress): Promise<JsonObject> {
  const document = JSON.parse(await fetchText(url, readable)) as JsonValue;
  if (!isObject(document)) throw new Error(`${url} is not a JSON object`);
  return document;
}

/** RFC 4180 rows: quoted fields may hold commas, doubled quotes, and line breaks. */
function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = '';
  let quoted = false;
  const source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
  for (let index = 0; index < source.length; index += 1) {
    const char = source[index];
    if (quoted) {
      if (char === '"' && source[index + 1] === '"') {
        field += '"';
        index += 1;
      } else if (char === '"') {
        quoted = false;
      } else {
        field += char;
      }
    } else if (char === '"') {
      quoted = true;
    } else if (char === ',') {
      row.push(field);
      field = '';
    } else if (char === '\n' || char === '\r') {
      if (char === '\r' && source[index + 1] === '\n') index += 1;
      row.push(field);
      rows.push(row);
      row = [];
      field = '';
    } else {
      field += char;
    }
  }
  if (field !== '' || row.length > 0) {
    row.push(field);
    rows.push(row);
  }
  return rows.filter((cells) => cells.some((cell) => cell !== ''));
}

const parseNumber = (value: string | undefined): number | null => {
  const text = (value ?? '').trim();
  if (!text) return null;
  const number = Number(text);
  return Number.isFinite(number) ? number : null;
};

const speciesKey = (name: string) => name.replace(/_/g, ' ').trim().toLowerCase().replace(/\s+/g, ' ');

interface SummarySpecies {
  /** Valid species rows per taxon group: a row claiming met with no area held is a data error (UCS-205). */
  valid: Record<string, number>;
  /** Every species the CSV lists per group, valid or not, for the release-wide species universe. */
  listed: Record<string, Set<string>>;
}

function readSummarySpecies(csvText: string): SummarySpecies {
  const [header, ...rows] = parseCsv(csvText);
  if (!header) throw new Error('the summary CSV is empty');
  const column = (name: string) => header.findIndex((cell) => cell.trim() === name);
  const typeColumn = column('feature_type') >= 0 ? column('feature_type') : column('type');
  const [featureColumn, classColumn, metColumn] = [column('feature'), column('class'), column('met')];
  const [heldKm2Column, relativeHeldColumn] = [column('absolute_held_km2'), column('relative_held')];
  if (typeColumn < 0 || featureColumn < 0 || classColumn < 0 || metColumn < 0) {
    throw new Error(`the summary CSV lacks feature, met, class, or feature_type columns (header: ${header.join(',')})`);
  }
  const valid: Record<string, number> = {};
  const listed: Record<string, Set<string>> = {};
  for (const cells of rows) {
    if ((cells[typeColumn] ?? '').trim().toLowerCase() !== 'species') continue;
    const group = taxonGroup(cells[classColumn]);
    const name = (cells[featureColumn] ?? '').trim();
    if (group === null || !name) continue;
    (listed[group] ??= new Set()).add(speciesKey(name));
    const met = ['true', '1', 'yes', 'y'].includes((cells[metColumn] ?? '').trim().toLowerCase());
    const heldKm2 = heldKm2Column >= 0 ? parseNumber(cells[heldKm2Column]) : null;
    const held = heldKm2 ?? (relativeHeldColumn >= 0 ? parseNumber(cells[relativeHeldColumn]) : null);
    if (met && held !== null && held <= 0) continue;
    valid[group] = (valid[group] ?? 0) + 1;
  }
  return { valid, listed };
}

/** Species totals a summary/groups block reports, as [field suffix, total] pairs. */
function blockTotals(block: unknown): Array<[string, number]> {
  if (!isObject(block)) return [];
  const totals: Array<[string, number]> = [];
  const summary = block.summary;
  if (isObject(summary) && typeof summary.totalSpeciesCount === 'number') {
    totals.push(['all', summary.totalSpeciesCount]);
  }
  const groups = block.groups ?? block.byTaxa;
  if (isObject(groups)) {
    for (const [group, value] of Object.entries(groups)) {
      if (isObject(value) && typeof value.totalSpeciesCount === 'number') totals.push([group, value.totalSpeciesCount]);
    }
  }
  return totals;
}

/** The species_groups_protected totals for the scope the app shows first, read as the frontend's nationalMetrics does. */
function metricsFileTotals(compact: JsonObject): Array<[string, number]> {
  const catalog = Array.isArray(compact.metricCatalog) ? compact.metricCatalog : [];
  const metricIndex = catalog.findIndex((entry) => Array.isArray(entry) && entry[0] === 'species_groups_protected');
  if (metricIndex < 0) throw new Error('the metrics file has no species_groups_protected metric');
  const geographies = isObject(compact.geographies) ? compact.geographies : {};
  const primary = isObject(compact.primaryGeography) ? compact.primaryGeography : null;
  const level = primary ? geographies[String(primary.level)] : geographies.national;
  const scope = isObject(level) ? level[primary ? String(primary.scopeId) : 'colombia'] : undefined;
  const rows = isObject(scope) && Array.isArray(scope.metrics) ? scope.metrics : [];
  const row = rows.find((candidate) => Array.isArray(candidate) && candidate[0] === metricIndex);
  const details = Array.isArray(row) ? row[5] : undefined;
  if (!isObject(details)) return [];
  const totals = blockTotals(details).map(([key, total]): [string, number] => [`metrics.${key}`, total]);
  for (const outcome of Array.isArray(details.thresholdOutcomes) ? details.thresholdOutcomes : []) {
    if (!isObject(outcome)) continue;
    for (const [key, total] of blockTotals(outcome.details)) {
      totals.push([`metrics.${outcome.targetPercent}%.${key}`, total]);
    }
  }
  return totals;
}

function goalsFileTotals(goals: JsonObject): Array<[string, number]> {
  const totals: Array<[string, number]> = [];
  const byType = isObject(goals.summary) && isObject(goals.summary.byType) ? goals.summary.byType : {};
  if (isObject(byType.species) && typeof byType.species.totalSpeciesCount === 'number') {
    totals.push(['goals.summary.all', byType.species.totalSpeciesCount]);
  }
  const speciesRollups = isObject(goals.rollups) && isObject(goals.rollups.species) ? goals.rollups.species : {};
  for (const [key, total] of blockTotals({ byTaxa: speciesRollups.byTaxa })) {
    totals.push([`goals.byTaxa.${key}`, total]);
  }
  return totals;
}

async function readSolution(solution: SolutionRecord, readable: ReadableAddress): Promise<SolutionReading> {
  const { id } = solution;
  const unreadable = (detail: string): SolutionReading => ({ id, unreadable: { verdict: 'failed', detail } });
  try {
    if (!solution.compactUrl || !solution.goalsUrl) {
      return unreadable('the manifest lists no compact metrics file or no goals file');
    }
    const goals = await fetchJsonObject(solution.goalsUrl, readable);
    const source = isObject(goals.source) ? goals.source : {};
    /** National goals files carry the path of the CSV on the machine that built them, so the manifest address wins. */
    const summaryCsvUrl =
      solution.metadataUrl && /\.csv([?#]|$)/i.test(solution.metadataUrl)
        ? solution.metadataUrl
        : httpUrl(source.summaryCsvUrl);
    if (!summaryCsvUrl) {
      return unreadable('no summary CSV address in the manifest metadataUrl or goals source.summaryCsvUrl');
    }
    const [csvText, compact] = await Promise.all([
      fetchText(summaryCsvUrl, readable),
      fetchJsonObject(solution.compactUrl, readable),
    ]);
    const reported = [...metricsFileTotals(compact), ...goalsFileTotals(goals)];
    if (reported.length === 0) {
      return unreadable('neither the metrics file nor the goals file reports a species total');
    }
    return { id, summaryCsvUrl, species: readSummarySpecies(csvText), reported };
  } catch (error) {
    const detail = errorLine(error);
    return { id, unreadable: { verdict: error instanceof UnavailableError ? 'inconclusive' : 'failed', detail } };
  }
}

/** Species per group that any species-bearing summary CSV lists: the release's species universe. */
function speciesUniverse(readings: SolutionReading[]): Record<string, number> {
  const union: Record<string, Set<string>> = {};
  for (const { species } of readings) {
    for (const [group, names] of Object.entries(species?.listed ?? {})) {
      for (const name of names) (union[group] ??= new Set()).add(name);
    }
  }
  return Object.fromEntries(Object.entries(union).map(([group, names]) => [group, names.size]));
}

function evaluate(reading: SolutionReading, universe: Record<string, number>): SolutionOutcome {
  const { id, unreadable, summaryCsvUrl, species, reported = [] } = reading;
  if (unreadable || !species) return { id, ...(unreadable ?? { verdict: 'failed', detail: 'not read' }) };
  const listsSpecies = Object.keys(species.listed).length > 0;
  const baseline = listsSpecies ? species.valid : universe;
  if (!listsSpecies && Object.keys(universe).length === 0) {
    return { id, verdict: 'failed', detail: 'its summary CSV lists no species and no other summary CSV does either' };
  }
  const baselineTotal = Object.values(baseline).reduce((sum, count) => sum + count, 0);
  const compared = reported.map(([field, value]): ReportedTotal => {
    const key = field.split('.').at(-1) ?? '';
    return { field, reported: value, csv: key === 'all' ? baselineTotal : (baseline[key] ?? 0) };
  });
  const overReported = compared.filter(({ reported: value, csv }) => value > csv);
  return {
    id,
    verdict: overReported.length ? 'failed' : 'passed',
    summaryCsvUrl,
    comparedAgainst: listsSpecies ? 'summary CSV' : 'species universe',
    csvCounts: baseline,
    overReported,
    underReported: compared.filter(({ reported: value, csv }) => value < csv),
  };
}

test.describe('FBT-044', () => {
  let solutions: SolutionRecord[] = [];
  let manifestUrls: string[] = [];
  let factory: TestAccountFactory | undefined;
  let regionalReader: Promise<TestAccount> | undefined;
  /** Regions whose land solutions name a Private Layer Bucket file; the reading account is granted exactly these. */
  let privateRegions: string[] = [];

  /** One throwaway regional user, created only when a file is private, as the app needs one to read such files. */
  const regionalAccount = (): Promise<TestAccount> => {
    regionalReader ??= (async () => {
      factory = createTestAccountFactory();
      return factory.create({
        status: 'active',
        role: 'sirap-user',
        allowedSirapIds: privateRegions,
        authenticator: true,
      });
    })();
    return regionalReader;
  };

  test.beforeAll(async () => {
    test.setTimeout(180_000);
    try {
      const index = await fetchJsonObject(target.catalogReleaseIndexUrl);
      const batches = Array.isArray(index.batches) ? index.batches : [];
      manifestUrls = batches.flatMap((batch) =>
        isObject(batch) && typeof batch.manifestUrl === 'string' ? [batch.manifestUrl] : [],
      );
      for (const manifestUrl of manifestUrls) {
        const manifest = await fetchJsonObject(manifestUrl);
        for (const record of Array.isArray(manifest.solutions) ? manifest.solutions : []) {
          if (!isObject(record) || record.domain !== 'land') continue;
          const urls = isObject(record.precomputedMetricUrls) ? record.precomputedMetricUrls : {};
          solutions.push({
            id: String(record.id),
            sirapId: typeof record.sirapId === 'string' ? record.sirapId.trim() : '',
            metadataUrl: httpUrl(record.metadataUrl),
            compactUrl: httpUrl(urls.compactCache) ?? httpUrl(urls.compact),
            goalsUrl: httpUrl(urls.goals),
          });
        }
      }
    } catch (error) {
      if (error instanceof UnavailableError) {
        throw new Error(`INCONCLUSIVE: the published manifests could not be read. ${error.message}`);
      }
      throw error;
    }
    privateRegions = [
      ...new Set(
        solutions
          .filter(({ sirapId, metadataUrl, compactUrl, goalsUrl }) =>
            sirapId && [metadataUrl, compactUrl, goalsUrl].some((url) => url !== null && isPrivateAddress(url)),
          )
          .map(({ sirapId }) => sirapId),
      ),
    ].sort();
    if (privateRegions.length > 0) await regionalAccount();
  });

  test.afterAll(async () => {
    test.setTimeout(60_000);
    await factory?.cleanUp();
  });

  test(
    "A solution's Species Coverage Breakdown never reports more species than the solution's summary CSV lists.",
    async ({ request }) => {
      test.setTimeout(300_000);
      await narrateCatalogTest('FBT-044');
      const readable = signedLinkReader(request, regionalAccount);

      await test.step(`The Runtime Catalog at ${target.catalogReleaseIndexUrl} lists land solutions`, async () => {
        test.info().annotations.push({
          type: 'Solutions checked',
          description:
            `${solutions.length} land solutions from ${manifestUrls.length} manifests; ` +
            (privateRegions.length > 0
              ? `files of ${privateRegions.join(', ')} are in the Private Layer Bucket and are read through ` +
                'signed links issued to a throwaway user granted those regions.'
              : 'every file is public.'),
        });
        expect(solutions.length, 'land solutions listed in the published manifests').toBeGreaterThan(0);
      });

      let readings: SolutionReading[] = [];
      await test.step('Each solution’s metrics file, goals file, and summary CSV are read', async () => {
        readings = await mapWithConcurrency(solutions, serviceConfig.bulkCheckConcurrency, (solution) =>
          readSolution(solution, readable),
        );
      });
      const universe = speciesUniverse(readings);
      const outcomes = readings.map((reading) => evaluate(reading, universe));
      test.info().annotations.push({
        type: 'Species universe',
        description:
          `${Object.values(universe).reduce((sum, count) => sum + count, 0)} species across the species-bearing ` +
          `summary CSVs (${JSON.stringify(universe)}); ` +
          `${outcomes.filter(({ comparedAgainst }) => comparedAgainst === 'species universe').length} ` +
          'ecosystem-only solutions are checked against it.',
      });

      const failed = outcomes.filter(({ verdict }) => verdict === 'failed');
      const inconclusive = outcomes.filter(({ verdict }) => verdict === 'inconclusive');
      await test.step('No species total exceeds the summary CSV’s valid species rows', async () => {
        const examples = failed
          .slice(0, sampleIdsShown)
          .map(({ id, detail, overReported }) =>
            detail
              ? `${id} (${detail})`
              : `${id} (${(overReported ?? [])
                  .map(({ field, reported, csv }) => `${field} ${reported} > ${csv}`)
                  .join(', ')})`,
          );
        expect
          .soft(
            failed.length,
            `${failed.length} of ${outcomes.length} solutions report more species than their summary CSV lists. ` +
              `First: ${examples.join('; ')}`,
          )
          .toBe(0);
      });

      await test.info().attach('FBT-044 findings (species totals per solution)', {
        body: JSON.stringify(
          {
            target: target.name,
            manifests: manifestUrls,
            privateRegionsReadThroughSignedLinks: privateRegions,
            checked: outcomes.length,
            speciesUniverse: universe,
            failed,
            inconclusive,
            belowSummaryCsv: outcomes
              .filter(({ underReported }) => underReported?.length)
              .map(({ id, underReported }) => ({ id, underReported })),
          },
          null,
          2,
        ),
        contentType: 'application/json',
      });

      if (failed.length === 0 && inconclusive.length > 0) {
        throw new Error(
          `INCONCLUSIVE: ${inconclusive.length} solutions could not be read. ` +
            inconclusive
              .slice(0, sampleIdsShown)
              .map(({ id, detail }) => `${id}: ${detail}`)
              .join('; '),
        );
      }
    },
  );
});
