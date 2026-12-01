import { describe, expect, it } from 'vitest';
import {
  classifyRequest,
  formatHostSummary,
  summarizeRequests,
  type ClassifiedRequest,
} from '../support/network/target-host-allowlist';
import { loadTestTargetProfiles } from '../support/targets/test-target-profile';

const profiles = loadTestTargetProfiles();
const gticAllowlist = profiles.profiles['gtic-test'].networkAllowlist;
const stagingAllowlist = profiles.profiles['vercel-staging'].networkAllowlist;

// Made-up signature values; the shape matches a Google Cloud Storage signed link.
const signedQuery = 'X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Date=20261201T120000Z&X-Goog-Expires=900&X-Goog-Signature=abc123';
const addresses = {
  vercelBlob: 'https://aagibolq28slyfof.public.blob.vercel-storage.com/inputs/features/ecosystems/ecosistemas.tif',
  vmApi: 'https://api.decision-making-support-tool.xyz/downloads/signed-url',
  gticPublicBucket: 'https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/inputs/reference/ramsar/v0.1.0/ramsar.geojson?download=1',
  privatePlain: 'https://storage.googleapis.com/pnn-priorizando-la-naturaleza/inputs/reference/orinoquia_savannas/v0.1.0/orinoquia_savannas.metadata.json',
  esriBasemap: 'https://basemaps.arcgis.com/arcgis/rest/services/World_Basemap_v2/VectorTileServer/tile/3/4/2.pbf',
  unknown: 'https://tracker.example.com/pixel.gif?visitor=42',
};
const privateSigned = `${addresses.privatePlain}?${signedQuery}`;

describe('SST-004', () => {
  it('The network allowlist sorts each request into target data, approved third party, forbidden, or unknown, and its host summary never keeps a query string.', () => {
    const gtic = (url: string) => classifyRequest(url, gticAllowlist);

    expect(gtic(addresses.vercelBlob)).toMatchObject({ classification: 'forbidden' });
    expect(gtic(addresses.vmApi)).toMatchObject({ classification: 'forbidden' });
    expect(gtic('https://decision-making-tool-tau.vercel.app/main.js')).toMatchObject({ classification: 'forbidden' });
    expect(gtic(addresses.gticPublicBucket)).toEqual({
      address: 'https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/inputs/reference/ramsar/v0.1.0/ramsar.geojson',
      host: 'storage.googleapis.com',
      classification: 'target-owned-data',
      purpose: 'Public file bucket',
      signed: false,
    });
    expect(gtic(privateSigned)).toEqual({
      address: addresses.privatePlain,
      host: 'storage.googleapis.com',
      classification: 'target-owned-data',
      purpose: 'Private Layer Bucket',
      signed: true,
    });
    expect(gtic(addresses.privatePlain)).toMatchObject({ classification: 'target-owned-data', signed: false });
    expect(gtic(addresses.esriBasemap)).toMatchObject({ classification: 'approved-third-party' });
    expect(gtic(addresses.unknown)).toMatchObject({ classification: 'unknown', purpose: null });
    // A bucket path outside both GTIC buckets is not target data, even on the same host.
    expect(gtic('https://storage.googleapis.com/some-other-bucket/file.json')).toMatchObject({ classification: 'unknown' });
    expect(gtic('data:image/png;base64,AAAA')).toBeNull();

    // The same addresses against the staging target: Vercel Blob is its own data, the GTIC public bucket is not.
    expect(classifyRequest(addresses.vercelBlob, stagingAllowlist)).toMatchObject({ classification: 'target-owned-data' });
    expect(classifyRequest(addresses.gticPublicBucket, stagingAllowlist)).toMatchObject({ classification: 'unknown' });

    const recorded = [
      addresses.gticPublicBucket,
      privateSigned,
      addresses.privatePlain,
      addresses.esriBasemap,
      addresses.esriBasemap,
      addresses.vercelBlob,
      addresses.unknown,
    ].map((url) => gtic(url) as ClassifiedRequest);
    const summary = summarizeRequests(recorded);
    expect(summary.totalRequests).toBe(7);
    expect(summary.byClassification).toEqual({
      'target-owned-data': 3,
      'approved-third-party': 2,
      forbidden: 1,
      unknown: 1,
    });
    expect(summary.hosts[0]).toEqual({
      host: 'storage.googleapis.com',
      classification: 'target-owned-data',
      requests: 3,
    });
    expect(summary.forbiddenAddresses).toEqual([addresses.vercelBlob]);
    expect(summary.unknownAddresses).toEqual(['https://tracker.example.com/pixel.gif']);

    const report = formatHostSummary(summary, 'gtic-test');
    expect(report).toContain('7 total, 3 target data, 2 approved third party, 1 forbidden, 1 unknown');
    expect(report).not.toContain('?');
    expect(report).not.toContain('X-Goog-Signature');
    expect(report).not.toContain('abc123');
  });
});
