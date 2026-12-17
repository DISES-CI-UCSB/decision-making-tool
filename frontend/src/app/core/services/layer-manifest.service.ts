import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { toObservable } from '@angular/core/rxjs-interop';
import {
  buildManifestSidebarLayerGroups,
  groupManifestLayersBySidebarCategory,
  type LayerLocale,
  type RuntimeCatalogReleaseBatch,
  type RuntimeCatalogReleaseIndex,
  type ManifestSidebarLayerGroup,
  type ManifestSidebarLayersByCategory,
  type RuntimeLayerManifest,
  type RuntimeSirapManifest,
  type RuntimeSolutionManifestEntry,
  type RuntimeSpeciesManifest,
} from '@core/models/layer-manifest.model';
import { RUNTIME_CATALOG_RELEASE_INDEX_BLOB_URL } from '@core/config/runtime-manifest.constants';
import { expandSharedTargetSets } from '@core/models/shared-target-sets.utils';
import { AppStateService } from './app-state.service';
import { environment } from '../../../environments/environment';
import {
  EMPTY,
  catchError,
  combineLatest,
  forkJoin,
  map,
  of,
  shareReplay,
  switchMap,
  take,
  tap,
  type Observable,
} from 'rxjs';

export function validateCatalogReleaseIndex(value: unknown): RuntimeCatalogReleaseIndex {
  if (!value || typeof value !== 'object') {
    throw new Error('Catalog release index must be an object');
  }

  const index = value as Partial<RuntimeCatalogReleaseIndex>;
  if (index.format !== 'runtime-catalog-release-v1') {
    throw new Error('Catalog release index format must be runtime-catalog-release-v1');
  }
  if (!isSemVer(index.catalogVersion)) {
    throw new Error('Catalog release index catalogVersion must be a semantic version');
  }
  if (!isNonEmptyString(index.releaseId) || !isNonEmptyString(index.generatedAt)) {
    throw new Error('Catalog release index releaseId and generatedAt are required');
  }
  if (!Number.isInteger(index.expectedSolutionCount) || (index.expectedSolutionCount ?? 0) < 1) {
    throw new Error('Catalog release index expectedSolutionCount must be a positive integer');
  }
  if (!Array.isArray(index.batches) || index.batches.length === 0) {
    throw new Error('Catalog release index must declare at least one batch');
  }

  const batchIds = new Set<string>();
  for (const batch of index.batches) {
    if (
      !batch ||
      !isNonEmptyString(batch.id) ||
      !isNonEmptyString(batch.manifestUrl) ||
      !Number.isInteger(batch.expectedSolutionCount) ||
      batch.expectedSolutionCount < 1
    ) {
      throw new Error('Catalog release index batches must declare id, manifestUrl, and count');
    }
    if (batchIds.has(batch.id)) {
      throw new Error(`Catalog release index duplicates batch ID: ${batch.id}`);
    }
    batchIds.add(batch.id);
  }

  return index as RuntimeCatalogReleaseIndex;
}

/** SIRAP batches hold regional solutions and load only for users with SIRAP access. */
export function isSirapCatalogBatch(batch: RuntimeCatalogReleaseBatch): boolean {
  return /^sirap(-|$)/.test(batch.id);
}

/**
 * Merges loaded batch manifests in `loadedBatches` order. Only SIRAP batches may be left out of
 * `loadedBatches`; the expected solution count drops by the skipped batches' declared counts.
 */
export function mergeCatalogReleaseBatches(
  index: RuntimeCatalogReleaseIndex,
  manifests: (RuntimeLayerManifest | RuntimeSirapManifest)[],
  loadedBatches: readonly RuntimeCatalogReleaseBatch[] = index.batches,
): RuntimeLayerManifest {
  const loadedBatchIds = new Set(loadedBatches.map((batch) => batch.id));
  const skippedBatches = index.batches.filter((batch) => !loadedBatchIds.has(batch.id));
  if (
    manifests.length !== loadedBatches.length ||
    loadedBatchIds.size + skippedBatches.length !== index.batches.length ||
    skippedBatches.some((batch) => !isSirapCatalogBatch(batch))
  ) {
    throw new Error('Catalog release index did not load every declared batch');
  }
  const primaryManifest = manifests[0];
  if (!isRuntimeLayerManifest(primaryManifest)) {
    throw new Error('Catalog release primary batch is not a runtime layer manifest');
  }

  const solutionIds = new Set<string>();
  const solutions: RuntimeSolutionManifestEntry[] = [];
  manifests.forEach((manifest, batchIndex) => {
    const batch = loadedBatches[batchIndex];
    if (!Array.isArray(manifest?.solutions)) {
      throw new Error(`Catalog batch "${batch.id}" has no solutions array`);
    }
    if (manifest.solutions.length !== batch.expectedSolutionCount) {
      throw new Error(`Catalog batch "${batch.id}" solution count is invalid`);
    }
    for (const solution of manifest.solutions) {
      if (!isNonEmptyString(solution?.id)) {
        throw new Error(`Catalog batch "${batch.id}" contains an invalid solution`);
      }
      if (solutionIds.has(solution.id)) {
        throw new Error(`Catalog release duplicates solution ID: ${solution.id}`);
      }
      solutionIds.add(solution.id);
      solutions.push(
        expandSharedTargetSets(structuredClone(solution), manifest.targetSets, batch.id),
      );
    }
  });

  const skippedSolutionCount = skippedBatches.reduce(
    (count, batch) => count + batch.expectedSolutionCount,
    0,
  );
  if (solutions.length !== index.expectedSolutionCount - skippedSolutionCount) {
    throw new Error('Catalog release index expectedSolutionCount does not match loaded solutions');
  }

  const merged: RuntimeLayerManifest = {
    ...primaryManifest,
    releaseId: index.releaseId,
    catalogVersion: index.catalogVersion,
    solutions,
  };
  // The lists are now in each solution, so the merged catalog does not carry the shared copies.
  delete merged.targetSets;
  delete merged.targetSetsFormat;
  return merged;
}

@Injectable({ providedIn: 'root' })
export class LayerManifestService {
  private readonly http = inject(HttpClient);
  private readonly appState = inject(AppStateService);
  private readonly canAccessSirapScope$ = toObservable(this.appState.canAccessSirapScope);
  private readonly speciesManifestCache = new Map<string, Observable<RuntimeSpeciesManifest>>();
  private readonly prefetchedSpeciesManifestUrls = new Set<string>();
  readonly stylePreviewManifest$ = signal<RuntimeLayerManifest | null>(null);
  private readonly sirapCatalogLoadFailedState = signal(false);
  /** True while a user with SIRAP access sees only national scenarios because regional ones failed to load. */
  readonly sirapCatalogLoadFailed = this.sirapCatalogLoadFailedState.asReadonly();
  private readonly catalogReleaseIndexUrl =
    environment.catalogReleaseIndexBlobUrl?.trim() || RUNTIME_CATALOG_RELEASE_INDEX_BLOB_URL;
  private readonly manifest$ = this.loadCatalogRelease(this.catalogReleaseIndexUrl).pipe(
    shareReplay({ bufferSize: 1, refCount: true }),
  );

  getManifest(): Observable<RuntimeLayerManifest> {
    return this.manifest$;
  }

  getSidebarLayerGroups(locale: LayerLocale = 'en'): Observable<ManifestSidebarLayerGroup[]> {
    return this.manifest$.pipe(
      map((manifest) => buildManifestSidebarLayerGroups(manifest, locale)),
    );
  }

  getLayersBySidebarCategory(
    locale: LayerLocale = 'en',
  ): Observable<ManifestSidebarLayersByCategory> {
    return this.manifest$.pipe(
      map((manifest) => groupManifestLayersBySidebarCategory(manifest, locale)),
    );
  }

  /** The catalog release index this app loads, from CATALOG_RELEASE_INDEX_BLOB_URL or the default. */
  getCatalogReleaseIndexUrl(): string {
    return this.catalogReleaseIndexUrl;
  }

  setStylePreviewManifest(manifest: RuntimeLayerManifest | null): void {
    this.stylePreviewManifest$.set(manifest ? structuredClone(manifest) : null);
  }

  getSpeciesManifest(speciesManifestUrl: string): Observable<RuntimeSpeciesManifest> {
    const normalizedUrl = speciesManifestUrl.trim();
    const cachedManifest = this.speciesManifestCache.get(normalizedUrl);
    if (cachedManifest) {
      return cachedManifest;
    }

    const request$ = this.http
      .get<RuntimeSpeciesManifest>(normalizedUrl)
      .pipe(shareReplay({ bufferSize: 1, refCount: true }));
    this.speciesManifestCache.set(normalizedUrl, request$);
    return request$;
  }

  preloadSpeciesManifest(speciesManifestUrl: string): void {
    const normalizedUrl = speciesManifestUrl.trim();
    if (!normalizedUrl || this.prefetchedSpeciesManifestUrls.has(normalizedUrl)) {
      return;
    }

    this.prefetchedSpeciesManifestUrls.add(normalizedUrl);
    this.getSpeciesManifest(normalizedUrl)
      .pipe(
        take(1),
        catchError(() => {
          this.prefetchedSpeciesManifestUrls.delete(normalizedUrl);
          return EMPTY;
        }),
      )
      .subscribe();
  }

  /**
   * National batches load once. SIRAP batches load each time SIRAP access is gained, and the
   * merged catalog drops them when access ends, so visitors never request a regional manifest.
   */
  private loadCatalogRelease(indexUrl: string): Observable<RuntimeLayerManifest> {
    const nationalRelease$ = this.http.get<unknown>(this.toManifestRequestUrl(indexUrl)).pipe(
      map((index) => validateCatalogReleaseIndex(index)),
      switchMap((index) => {
        const nationalBatches = index.batches.filter((batch) => !isSirapCatalogBatch(batch));
        return forkJoin(nationalBatches.map((batch) => this.loadCatalogBatch(batch))).pipe(
          map((nationalManifests) => ({ index, nationalBatches, nationalManifests })),
        );
      }),
    );

    return combineLatest([nationalRelease$, this.canAccessSirapScope$]).pipe(
      switchMap(([{ index, nationalBatches, nationalManifests }, canAccessSirapScope]) => {
        const nationalCatalog = () =>
          mergeCatalogReleaseBatches(index, nationalManifests, nationalBatches);
        const sirapBatches = index.batches.filter(isSirapCatalogBatch);
        if (!canAccessSirapScope || sirapBatches.length === 0) {
          this.sirapCatalogLoadFailedState.set(false);
          return of(nationalCatalog());
        }

        return forkJoin(sirapBatches.map((batch) => this.loadCatalogBatch(batch))).pipe(
          map((sirapManifests) =>
            mergeCatalogReleaseBatches(
              index,
              [...nationalManifests, ...sirapManifests],
              [...nationalBatches, ...sirapBatches],
            ),
          ),
          tap(() => this.sirapCatalogLoadFailedState.set(false)),
          catchError((error) => {
            console.error(
              'Unable to load SIRAP catalog batches; showing national scenarios only',
              error,
            );
            this.sirapCatalogLoadFailedState.set(true);
            return of(nationalCatalog());
          }),
        );
      }),
    );
  }

  private loadCatalogBatch(batch: RuntimeCatalogReleaseBatch): Observable<RuntimeLayerManifest> {
    return this.http.get<RuntimeLayerManifest>(this.toManifestRequestUrl(batch.manifestUrl));
  }

  private toManifestRequestUrl(manifestUrl: string): string {
    const cacheBust = Date.now().toString();
    const separator = manifestUrl.includes('?') ? '&' : '?';
    return `${manifestUrl}${separator}v=${cacheBust}`;
  }
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isSemVer(value: unknown): value is string {
  return typeof value === 'string' && /^\d+\.\d+\.\d+$/.test(value);
}

function isRuntimeLayerManifest(
  value: RuntimeLayerManifest | RuntimeSirapManifest | undefined,
): value is RuntimeLayerManifest {
  return Boolean(
    value &&
    'version' in value &&
    'sourceCsv' in value &&
    'categories' in value &&
    'layers' in value,
  );
}
