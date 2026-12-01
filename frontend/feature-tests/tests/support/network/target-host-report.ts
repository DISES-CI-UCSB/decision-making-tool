import type { BrowserContext, Request } from '@playwright/test';
import type { NetworkAllowlist } from '../targets/test-target-profile.ts';
import { classifyRequest, type ClassifiedRequest, type HostClassification } from './target-host-allowlist.ts';

/**
 * Records every request a browser context makes, sorted by the selected Test Target Profile's allowlist, together
 * with the status it got. Migration Tests (provisional name) use it to show which hosts served the page. Every
 * request is kept whatever its status: a 404 from a forbidden host still proves the site is wired to that host.
 * Only the origin and path are stored, so signatures and tokens in query strings never reach a report.
 */

export interface RecordedTargetRequest extends ClassifiedRequest {
  method: string;
  /** HTTP status, or null when the request failed or had not finished when the summary was taken. */
  status: number | null;
  /** The browser's error text when the request failed, for example net::ERR_FAILED for a CORS refusal. */
  failure: string | null;
}

export interface TargetRequestRecorder {
  requests: RecordedTargetRequest[];
  stop: () => void;
}

/** Starts recording. Call before the page opens. Covers every page and worker in the context. */
export function recordTargetRequests(context: BrowserContext, allowlist: NetworkAllowlist): TargetRequestRecorder {
  const requests: RecordedTargetRequest[] = [];
  const byRequest = new Map<Request, RecordedTargetRequest>();
  const onRequest = (request: Request) => {
    const classified = classifyRequest(request.url(), allowlist);
    if (!classified) return;
    const record: RecordedTargetRequest = { ...classified, method: request.method(), status: null, failure: null };
    requests.push(record);
    byRequest.set(request, record);
  };
  const onFinished = async (request: Request) => {
    const record = byRequest.get(request);
    if (record) record.status = (await request.response().catch(() => null))?.status() ?? null;
  };
  const onFailed = (request: Request) => {
    const record = byRequest.get(request);
    if (record) record.failure = request.failure()?.errorText ?? 'failed';
  };
  context.on('request', onRequest);
  context.on('requestfinished', onFinished);
  context.on('requestfailed', onFailed);
  return {
    requests,
    stop: () => {
      context.off('request', onRequest);
      context.off('requestfinished', onFinished);
      context.off('requestfailed', onFailed);
    },
  };
}

export const isSuccessfulFileStatus = (status: number | null) => status === 200 || status === 206;

/** A request's outcome as one short label: its status, the browser's error, or that it never finished. */
function outcomeLabel({ status, failure }: RecordedTargetRequest): string {
  if (failure !== null) return `failed (${failure})`;
  return status === null ? 'no response yet' : String(status);
}

const classificationLabels: Record<HostClassification, string> = {
  'target-owned-data': 'target data',
  'approved-third-party': 'approved third party',
  forbidden: 'FORBIDDEN',
  unknown: 'UNKNOWN',
};

interface HostOutcomeRow {
  host: string;
  classification: HostClassification;
  outcome: string;
  requests: number;
}

function countRows(requests: readonly RecordedTargetRequest[], outcome: (request: RecordedTargetRequest) => string) {
  const rows = new Map<string, HostOutcomeRow>();
  for (const request of requests) {
    const label = outcome(request);
    const key = `${request.classification} ${request.host} ${label}`;
    const row = rows.get(key) ?? { host: request.host, classification: request.classification, outcome: label, requests: 0 };
    row.requests += 1;
    rows.set(key, row);
  }
  return [...rows.values()].sort(
    (left, right) =>
      right.requests - left.requests || left.host.localeCompare(right.host) || left.outcome.localeCompare(right.outcome),
  );
}

export interface TargetHostReport {
  targetName: string;
  totalRequests: number;
  /** 200 and 206 responses per host, most first. */
  successfulByHost: Array<{ host: string; classification: HostClassification; requests: number }>;
  /** Every other outcome per host: other statuses, browser errors, and unfinished requests. */
  otherOutcomesByHost: HostOutcomeRow[];
  forbiddenAddresses: string[];
  unknownAddresses: string[];
}

export function targetHostReport(requests: readonly RecordedTargetRequest[], targetName: string): TargetHostReport {
  const successful = requests.filter(({ status, failure }) => failure === null && isSuccessfulFileStatus(status));
  const others = requests.filter((request) => !successful.includes(request));
  const addressesFor = (classification: HostClassification) => [
    ...new Set(requests.filter((request) => request.classification === classification).map(({ address }) => address)),
  ];
  return {
    targetName,
    totalRequests: requests.length,
    successfulByHost: countRows(successful, () => '200/206').map(({ host, classification, requests: count }) => ({
      host,
      classification,
      requests: count,
    })),
    otherOutcomesByHost: countRows(others, outcomeLabel),
    forbiddenAddresses: addressesFor('forbidden'),
    unknownAddresses: addressesFor('unknown'),
  };
}

/** A plain-text table a reviewer can scan: hosts that returned 200 or 206 first, then every other outcome. */
export function formatTargetHostReport(report: TargetHostReport): string {
  const width = Math.max(4, ...[...report.successfulByHost, ...report.otherOutcomesByHost].map(({ host }) => host.length));
  const lines = [
    `Requests for test target ${report.targetName}: ${report.totalRequests} total.`,
    '',
    '200 and 206 responses per host:',
    ...(report.successfulByHost.length
      ? report.successfulByHost.map(
          ({ host, classification, requests }) =>
            `  ${host.padEnd(width)}  ${String(requests).padStart(5)}  ${classificationLabels[classification]}`,
        )
      : ['  (none)']),
    '',
    'Every other outcome per host:',
    ...(report.otherOutcomesByHost.length
      ? report.otherOutcomesByHost.map(
          ({ host, classification, outcome, requests }) =>
            `  ${host.padEnd(width)}  ${String(requests).padStart(5)}  ${outcome.padEnd(16)}  ${classificationLabels[classification]}`,
        )
      : ['  (none)']),
  ];
  if (report.forbiddenAddresses.length) {
    lines.push('', 'Forbidden addresses:', ...report.forbiddenAddresses.map((address) => `  ${address}`));
  }
  if (report.unknownAddresses.length) {
    lines.push('', 'Unknown addresses:', ...report.unknownAddresses.map((address) => `  ${address}`));
  }
  return lines.join('\n');
}

/** Each forbidden or unknown request as `classification status address`, for an assertion message. */
export function disallowedRequests(requests: readonly RecordedTargetRequest[]): { forbidden: string[]; unknown: string[] } {
  const describe = (classification: HostClassification) => [
    ...new Set(
      requests
        .filter((request) => request.classification === classification)
        .map((request) => `${request.method} ${outcomeLabel(request)} ${request.address}`),
    ),
  ];
  return { forbidden: describe('forbidden'), unknown: describe('unknown') };
}
