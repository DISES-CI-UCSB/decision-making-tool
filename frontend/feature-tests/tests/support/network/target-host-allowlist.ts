import type { Page } from '@playwright/test';
import type { HostRule, NetworkAllowlist } from '../targets/test-target-profile.ts';

/**
 * Sorts every request a page makes against the selected Test Target Profile's network allowlist. Migration Tests
 * (provisional name) use it to prove a site loads data only from hosts its target owns. Only the origin and path
 * are kept, so signatures and tokens in query strings never reach a report.
 */

export type HostClassification =
  | 'target-owned-data'
  | 'approved-third-party'
  | 'forbidden'
  | 'unknown';

export interface ClassifiedRequest {
  /** Origin plus path, query removed. */
  address: string;
  host: string;
  classification: HostClassification;
  /** The matching rule's purpose; null for an unknown host. */
  purpose: string | null;
  /** True for a Google Cloud Storage signed link (X-Goog-Signature present). The signature itself is not kept. */
  signed: boolean;
}

function hostMatches(rule: HostRule, host: string): boolean {
  if (rule.host.startsWith('*.')) {
    const domain = rule.host.slice(2);
    return host === domain || host.endsWith(`.${domain}`);
  }
  return host === rule.host;
}

function ruleMatches(rule: HostRule, url: URL): boolean {
  return hostMatches(rule, url.hostname) && (!rule.pathPrefix || url.pathname.startsWith(rule.pathPrefix));
}

/**
 * Forbidden rules win over every other list, so a forbidden host cannot be excused by a broader rule.
 * Returns null for a non-network address such as data: or blob:.
 */
export function classifyRequest(rawUrl: string, allowlist: NetworkAllowlist): ClassifiedRequest | null {
  let url: URL;
  try {
    url = new URL(rawUrl);
  } catch {
    return null;
  }
  if (!['http:', 'https:', 'ws:', 'wss:'].includes(url.protocol)) return null;

  const lists: Array<[HostClassification, HostRule[]]> = [
    ['forbidden', allowlist.forbiddenHosts],
    ['target-owned-data', allowlist.dataHosts],
    ['approved-third-party', allowlist.approvedThirdPartyHosts],
  ];
  const signed = url.searchParams.has('X-Goog-Signature');
  const address = `${url.origin}${url.pathname}`;
  for (const [classification, rules] of lists) {
    const rule = rules.find((candidate) => ruleMatches(candidate, url));
    if (rule) return { address, host: url.hostname, classification, purpose: rule.purpose, signed };
  }
  return { address, host: url.hostname, classification: 'unknown', purpose: null, signed };
}

export interface HostCount {
  host: string;
  classification: HostClassification;
  requests: number;
}

export interface HostAllowlistSummary {
  totalRequests: number;
  byClassification: Record<HostClassification, number>;
  /** One row per host and classification, most requests first. */
  hosts: HostCount[];
  forbiddenAddresses: string[];
  unknownAddresses: string[];
}

export function summarizeRequests(requests: readonly ClassifiedRequest[]): HostAllowlistSummary {
  const byClassification: Record<HostClassification, number> = {
    'target-owned-data': 0,
    'approved-third-party': 0,
    forbidden: 0,
    unknown: 0,
  };
  const counts = new Map<string, HostCount>();
  for (const request of requests) {
    byClassification[request.classification] += 1;
    const key = `${request.classification} ${request.host}`;
    const row = counts.get(key) ?? { host: request.host, classification: request.classification, requests: 0 };
    row.requests += 1;
    counts.set(key, row);
  }
  const addressesFor = (classification: HostClassification) => [
    ...new Set(requests.filter((request) => request.classification === classification).map(({ address }) => address)),
  ];
  return {
    totalRequests: requests.length,
    byClassification,
    hosts: [...counts.values()].sort(
      (left, right) => right.requests - left.requests || left.host.localeCompare(right.host),
    ),
    forbiddenAddresses: addressesFor('forbidden'),
    unknownAddresses: addressesFor('unknown'),
  };
}

const classificationLabels: Record<HostClassification, string> = {
  'target-owned-data': 'target data',
  'approved-third-party': 'approved third party',
  forbidden: 'FORBIDDEN',
  unknown: 'unknown',
};

/** A plain-text table a reviewer can read in a test report. */
export function formatHostSummary(summary: HostAllowlistSummary, targetName: string): string {
  const width = Math.max(4, ...summary.hosts.map(({ host }) => host.length));
  const lines = [
    `Requests by host for test target ${targetName}: ${summary.totalRequests} total, ` +
      `${summary.byClassification['target-owned-data']} target data, ` +
      `${summary.byClassification['approved-third-party']} approved third party, ` +
      `${summary.byClassification.forbidden} forbidden, ${summary.byClassification.unknown} unknown.`,
    ...summary.hosts.map(
      ({ host, classification, requests }) =>
        `  ${host.padEnd(width)}  ${String(requests).padStart(5)}  ${classificationLabels[classification]}`,
    ),
  ];
  if (summary.forbiddenAddresses.length) {
    lines.push('Forbidden addresses:', ...summary.forbiddenAddresses.map((address) => `  ${address}`));
  }
  if (summary.unknownAddresses.length) {
    lines.push('Unknown addresses:', ...summary.unknownAddresses.map((address) => `  ${address}`));
  }
  return lines.join('\n');
}

export interface TargetHostRecorder {
  requests: ClassifiedRequest[];
  summary: () => HostAllowlistSummary;
  stop: () => void;
}

/** Starts recording every request the page makes, including its workers. Call before the page opens. */
export function recordTargetHosts(page: Page, allowlist: NetworkAllowlist): TargetHostRecorder {
  const requests: ClassifiedRequest[] = [];
  const onRequest = (request: { url(): string }) => {
    const classified = classifyRequest(request.url(), allowlist);
    if (classified) requests.push(classified);
  };
  page.on('request', onRequest);
  return {
    requests,
    summary: () => summarizeRequests(requests),
    stop: () => page.off('request', onRequest),
  };
}
