import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, DestroyRef, inject, input, output, signal } from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import type {
  CustomAoiProfileSectionStatus,
  CustomAoiSpeciesSection,
  CustomPolygonMetricsGeometry,
  DetailedSpeciesCoverageRecord,
  DetailedSpeciesJobResponse,
  GeographyLevel,
  HydratedSpeciesGoalsRecord,
} from '@core/models';

const NATIONAL_RANGE_LABEL_KEY = 'analysis.aoi.customProfile.species.nationalModeledRangeColombia';
import { ApiService } from '@core/services/api.service';
import { AppLocaleService } from '@core/services/app-locale.service';
import { SpeciesGoalsLoaderService } from '@core/services/species-goals-loader.service';
import { ModalShellComponent } from '@core/shared/modal-shell/modal-shell';
import { TableHeaderTooltipComponent } from '@core/shared/table-header-tooltip/table-header-tooltip';
import { TranslatePipe, TranslateService } from '@ngx-translate/core';
import {
  catchError,
  combineLatest,
  concat,
  map,
  type Observable,
  of,
  shareReplay,
  startWith,
  Subject,
  Subscription,
  switchMap,
  takeWhile,
  tap,
  timer,
} from 'rxjs';
import { parseSpeciesSection } from '../custom-aoi-area-profile/custom-aoi-area-profile.utils';
import { formatSpeciesCoveragePercent } from '../utils/metric-presentation.utils';
import {
  DEFAULT_SPECIES_COVERAGE_SORT,
  nextSpeciesCoverageSortState,
  speciesCoverageSortAria,
  speciesCoverageSortColumnFromHeading,
  speciesCoverageSortIndicator,
  sortSpeciesCoverageRows,
  type SpeciesCoverageSortColumnId,
  type SpeciesCoverageSortState,
} from '../utils/species-coverage-sort.utils';

interface LoadedInventoryState {
  status: CustomAoiProfileSectionStatus;
  data: CustomAoiSpeciesSection | null;
  reason?: string | null;
}

type InventoryState = { status: 'idle' | 'loading' } | LoadedInventoryState;

export const LIVE_SPECIES_INVENTORY_UNAVAILABLE_REASONS = [
  'species_matrices_stubbed',
  'species_index_required',
] as const;

export function isLiveSpeciesInventoryUnavailableReason(
  reason: string | null | undefined,
): boolean {
  if (!reason) {
    return false;
  }
  return (
    LIVE_SPECIES_INVENTORY_UNAVAILABLE_REASONS.includes(
      reason as (typeof LIVE_SPECIES_INVENTORY_UNAVAILABLE_REASONS)[number],
    ) || reason.startsWith('species_matrix_group_missing')
  );
}

function isLoadedInventoryState(state: InventoryState): state is LoadedInventoryState {
  return state.status !== 'idle' && state.status !== 'loading';
}

function isSpeciesCoverageUnavailableError(error: unknown): boolean {
  if (!(error instanceof HttpErrorResponse) || error.status !== 503) {
    return false;
  }
  const detail = error.error;
  if (!detail || typeof detail !== 'object') {
    return false;
  }
  const status = (detail as { status?: unknown }).status;
  return status === 'species_index_required' || status === 'species_matrices_stubbed';
}

type CoverageState = 'idle' | 'submitting' | 'active' | 'failed' | 'cancelled';

interface SpeciesCoverageMetric {
  id: 'range-in-aoi' | 'solution-coverage' | 'pre-existing' | 'new';
  labelKey: string;
  denominatorKey: string;
  formattedPercent: string;
  formattedAmount: string;
  barPercent: number;
  color: string;
  ariaLabel: string;
}

const NATIONAL_SPECIES_COVERAGE_METRIC_IDS = ['solution-coverage', 'pre-existing', 'new'] as const;
const SIRAP_SPECIES_COVERAGE_METRIC_IDS = ['pre-existing', 'new', 'solution-coverage'] as const;

const TAXON_GROUP_LABEL_KEYS: Readonly<Record<string, string>> = {
  mammals: 'analysis.aoi.biodiversityTaxa.mammals',
  birds: 'analysis.aoi.biodiversityTaxa.birds',
  amphibians: 'analysis.aoi.biodiversityTaxa.amphibians',
  reptiles: 'analysis.aoi.biodiversityTaxa.reptiles',
  plants: 'analysis.aoi.biodiversityTaxa.plants',
};

interface SpeciesNationalRange {
  formattedAmount: string;
  ariaLabel: string;
}

interface ResolvedCatalogNationalRange {
  nationalRangeKm2: number | null;
  rangeInAoiPercent: number | null;
}

export function resolveCatalogNationalRange(
  rangeInAoiAreaKm2: number,
  catalogNationalRangeKm2: number | null | undefined,
): ResolvedCatalogNationalRange {
  if (
    catalogNationalRangeKm2 === null ||
    catalogNationalRangeKm2 === undefined ||
    !Number.isFinite(catalogNationalRangeKm2) ||
    catalogNationalRangeKm2 <= 0
  ) {
    return { nationalRangeKm2: null, rangeInAoiPercent: null };
  }
  return {
    nationalRangeKm2: catalogNationalRangeKm2,
    rangeInAoiPercent: (rangeInAoiAreaKm2 / catalogNationalRangeKm2) * 100,
  };
}

interface SpeciesCoverageView {
  nationalRange: SpeciesNationalRange;
  presence: SpeciesCoverageMetric;
  coverage: readonly SpeciesCoverageMetric[];
  contributionToNationalCoveragePercent: number | null;
  contributionToNationalTargetPercent: number | null;
}

export function isNationalRangeUnavailable(
  record: DetailedSpeciesCoverageRecord | HydratedSpeciesGoalsRecord,
): boolean {
  if ('availability' in record && record.availability === 'unavailable') {
    return true;
  }
  return record.range_area_km2 === null || record.range_area_km2 === undefined;
}

export interface MesaSpeciesCoverageValues {
  totalInAoi: number | null;
  heldInAoi: number | null;
  coverageWithinAoiPercent: number | null;
  contributionToNationalCoveragePercent: number | null;
  contributionToNationalTargetPercent: number | null;
}

export function mapMesaSpeciesCoverage(
  record: DetailedSpeciesCoverageRecord,
): MesaSpeciesCoverageValues {
  const fields = [record.total_in_aoi, record.held_in_aoi, record.coverage_within_aoi];
  if (fields.some((value) => value === undefined)) {
    throw new Error(`Missing Mesa coverage fields for species ${record.id}`);
  }
  return {
    totalInAoi: record.total_in_aoi ?? null,
    heldInAoi: record.held_in_aoi ?? null,
    coverageWithinAoiPercent: fractionToPercent(record.coverage_within_aoi ?? null),
    contributionToNationalCoveragePercent: fractionToPercent(
      record.contribution_to_national_coverage ?? null,
    ),
    contributionToNationalTargetPercent: fractionToPercent(
      record.contribution_to_national_target ?? null,
    ),
  };
}

export function clampSpeciesBarPercent(value: number): number {
  return Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0;
}

@Component({
  selector: 'app-custom-aoi-species-inventory',
  standalone: true,
  imports: [TranslatePipe, ModalShellComponent, TableHeaderTooltipComponent],
  templateUrl: './custom-aoi-species-inventory.html',
})
export class CustomAoiSpeciesInventoryComponent {
  readonly geometry = input<CustomPolygonMetricsGeometry | null>(null);
  readonly solutionId = input<string | null>(null);
  readonly useSirapCoverageColumnOrder = input(false);
  readonly geographyLevel = input<GeographyLevel | null>(null);
  readonly scopeId = input<string | null>(null);
  readonly preExistingCoverageColor = input('#2563eb');
  readonly newCoverageColor = input('#16a34a');
  readonly modalOpenChange = output<boolean>();

  private readonly api = inject(ApiService);
  private readonly appLocale = inject(AppLocaleService);
  private readonly speciesGoals = inject(SpeciesGoalsLoaderService);
  private readonly translate = inject(TranslateService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly inventoryRetry = new Subject<void>();
  private coverageSubscription: Subscription | null = null;
  private contextVersion = 0;

  protected readonly inventoryState = signal<InventoryState>({ status: 'idle' });
  protected readonly modalOpen = signal(false);
  protected readonly coverageState = signal<CoverageState>('idle');
  protected readonly coverageJob = signal<DetailedSpeciesJobResponse | null>(null);
  protected readonly precomputedCoverageRecords = signal<HydratedSpeciesGoalsRecord[]>([]);
  private readonly catalogNationalRanges = signal(new Map<string, number>());
  protected readonly speciesSearch = signal('');
  protected readonly speciesGroup = signal('all');
  protected readonly speciesIucn = signal('all');
  protected readonly speciesSort = signal<SpeciesCoverageSortState>({
    ...DEFAULT_SPECIES_COVERAGE_SORT,
  });
  protected readonly speciesSortLiveMessage = computed(() =>
    this.speciesSortStatusMessage(this.speciesSort()),
  );
  private readonly areaNumberFormatter = computed(
    () =>
      new Intl.NumberFormat(this.appLocale.locale(), {
        maximumFractionDigits: 2,
      }),
  );

  protected readonly speciesRecords = computed(() => {
    if (this.coverageJob()?.status === 'complete') {
      return (this.coverageJob()?.result?.records ?? []).filter(
        (record) => record.range_in_aoi_area_km2 > 0,
      );
    }
    const precomputed = this.precomputedCoverageRecords();
    if (precomputed.length > 0) {
      return precomputed.filter((record) => record.range_in_aoi_area_km2 > 0);
    }
    const state = this.inventoryState();
    return 'data' in state ? (state.data?.records ?? []) : [];
  });
  protected readonly speciesGroups = computed(() =>
    [...new Set(this.speciesRecords().map((record) => record.group))].sort((a, b) =>
      a.localeCompare(b, this.appLocale.locale()),
    ),
  );
  protected readonly speciesIucnStatuses = computed(() =>
    [
      ...new Set(
        this.speciesRecords()
          .map((record) => record.iucn_status)
          .filter(Boolean),
      ),
    ].sort(),
  );
  protected readonly filteredSpecies = computed(() => {
    const query = this.speciesSearch().trim().toLocaleLowerCase(this.appLocale.locale());
    const rows = this.speciesRecords().filter(
      (record) =>
        (!query ||
          record.scientific_name.toLocaleLowerCase(this.appLocale.locale()).includes(query)) &&
        (this.speciesGroup() === 'all' || record.group === this.speciesGroup()) &&
        (this.speciesIucn() === 'all' || record.iucn_status === this.speciesIucn()),
    );
    return sortSpeciesCoverageRows(
      rows,
      this.speciesSort(),
      this.appLocale.locale(),
      (record, columnId) => this.speciesSortValue(record, columnId),
      (record) => record.id,
    );
  });
  protected readonly detailedCoverageBySpecies = computed(() => {
    const records =
      this.precomputedCoverageRecords().length > 0
        ? this.precomputedCoverageRecords()
        : (this.coverageJob()?.result?.records ?? []);
    return new Map(records.map((record) => [record.id, record]));
  });
  protected readonly coverageViewBySpecies = computed(() => {
    this.appLocale.locale();
    return new Map(
      [...this.detailedCoverageBySpecies()].map(([speciesId, record]) => [
        speciesId,
        this.buildCoverageView(record),
      ]),
    );
  });
  protected readonly canCancelCoverage = computed(() => {
    const status = this.coverageJob()?.status;
    return status === 'queued' || status === 'running';
  });
  protected readonly speciesCoverageUnavailable = computed(() => {
    const reason = this.inventoryUnavailableReason();
    return (
      isLiveSpeciesInventoryUnavailableReason(reason) ||
      this.precomputedCoverageRecords().length > 0
    );
  });
  protected readonly inventoryUnavailableReason = computed((): string | null => {
    const state = this.inventoryState();
    if (!isLoadedInventoryState(state)) {
      return null;
    }
    return state.reason ?? state.data?.reason ?? null;
  });
  protected readonly inventoryStateMessageKey = computed((): string => {
    const state = this.inventoryState();
    if (!isLoadedInventoryState(state)) {
      return this.inventoryStateKey(state.status);
    }
    return this.inventoryStateKey(state.status, state.reason ?? state.data?.reason ?? null);
  });
  protected readonly coverageColumnIds = computed(() => {
    const metricIds = this.useSirapCoverageColumnOrder()
      ? SIRAP_SPECIES_COVERAGE_METRIC_IDS
      : NATIONAL_SPECIES_COVERAGE_METRIC_IDS;
    return metricIds.map((metricId) => {
      switch (metricId) {
        case 'solution-coverage':
          return 'solutionCoverage';
        case 'pre-existing':
          return 'preExistingCoverage';
        default:
          return 'newCoverage';
      }
    });
  });

  constructor() {
    this.destroyRef.onDestroy(() => {
      const job = this.coverageJob();
      this.stopCoveragePolling();
      if (job && (job.status === 'queued' || job.status === 'running')) {
        this.api.cancelDetailedSpeciesCoverageJob(job.job_id).subscribe({ error: () => undefined });
      }
    });

    const request = computed(() => ({
      geometry: this.geometry(),
      solutionId: this.solutionId(),
      geographyLevel: this.geographyLevel(),
      scopeId: this.scopeId(),
    }));

    toObservable(request)
      .pipe(
        tap(() => this.resetForContextChange()),
        switchMap(({ geometry, solutionId, geographyLevel, scopeId }) => {
          if (!geometry && (!solutionId || !geographyLevel || !scopeId)) {
            return of<InventoryState>({ status: 'idle' });
          }
          if (!geometry && solutionId && geographyLevel && scopeId) {
            return concat(
              of<InventoryState>({ status: 'loading' }),
              this.speciesGoals.load(solutionId, geographyLevel, scopeId).pipe(
                map((records) => {
                  if (records === null) {
                    return { status: 'unavailable', data: null } satisfies InventoryState;
                  }
                  this.precomputedCoverageRecords.set(records);
                  return {
                    status: records.length > 0 ? 'complete' : 'empty',
                    data: {
                      status: records.length > 0 ? 'complete' : 'empty',
                      records,
                    },
                  } satisfies InventoryState;
                }),
                catchError(() =>
                  of<InventoryState>({
                    status: 'failed',
                    data: null,
                  }),
                ),
              ),
            );
          }
          if (!geometry) {
            return of<InventoryState>({ status: 'idle' });
          }
          const precomputedRecords =
            solutionId && geographyLevel === 'siraps' && scopeId
              ? this.speciesGoals
                  .load(solutionId, geographyLevel, scopeId)
                  .pipe(shareReplay({ bufferSize: 1, refCount: true }))
              : null;
          const inventory = this.inventoryRetry.pipe(
            startWith(undefined),
            switchMap(() =>
              concat(
                of<InventoryState>({ status: 'loading' }),
                this.api
                  .getCustomAoiAreaProfile({
                    geometry,
                    sections: ['species'],
                    ...(solutionId ? { solution_id: solutionId } : {}),
                  })
                  .pipe(
                    switchMap((response) => {
                      const inventoryState = this.toInventoryState(parseSpeciesSection(response));
                      if (
                        isLoadedInventoryState(inventoryState) &&
                        this.shouldFallbackToPrecomputedSpecies(
                          inventoryState,
                          geographyLevel,
                          scopeId,
                          solutionId,
                        )
                      ) {
                        return this.loadPrecomputedInventory(
                          solutionId!,
                          geographyLevel!,
                          scopeId!,
                          precomputedRecords ?? undefined,
                        );
                      }
                      return of(inventoryState);
                    }),
                    catchError((error) => {
                      if (
                        this.canFallbackToPrecomputedSpecies(geographyLevel, scopeId, solutionId)
                      ) {
                        return this.loadPrecomputedInventory(
                          solutionId!,
                          geographyLevel!,
                          scopeId!,
                          precomputedRecords ?? undefined,
                        );
                      }
                      if (isSpeciesCoverageUnavailableError(error)) {
                        return of<InventoryState>({
                          status: 'unavailable',
                          data: null,
                          reason: 'species_index_required',
                        });
                      }
                      return of<InventoryState>({
                        status: 'failed',
                        data: null,
                      });
                    }),
                  ),
              ),
            ),
          );
          if (!solutionId || geographyLevel !== 'siraps' || !scopeId) {
            return inventory;
          }
          const catalogRanges = precomputedRecords!.pipe(
            tap((records) =>
              this.catalogNationalRanges.set(
                new Map((records ?? []).map((record) => [record.id, record.range_area_km2])),
              ),
            ),
            catchError(() => {
              this.catalogNationalRanges.set(new Map());
              return of(null);
            }),
          );
          return combineLatest([inventory, catalogRanges]).pipe(map(([state]) => state));
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((state) => this.inventoryState.set(state));
  }

  open(): void {
    this.speciesSort.set({ ...DEFAULT_SPECIES_COVERAGE_SORT });
    this.modalOpen.set(true);
    this.modalOpenChange.emit(true);
    if (this.geometry() && this.coverageState() === 'idle' && !this.speciesCoverageUnavailable()) {
      this.startDetailedSpeciesCoverage();
    }
  }

  protected close(): void {
    this.cancelStaleCoverage();
    this.modalOpen.set(false);
    this.modalOpenChange.emit(false);
  }

  protected retryInventory(): void {
    this.inventoryRetry.next();
  }

  protected restartCoverage(): void {
    this.startDetailedSpeciesCoverage(true);
  }

  protected cancelCoverage(): void {
    const job = this.coverageJob();
    if (!job || (job.status !== 'queued' && job.status !== 'running')) {
      return;
    }

    this.stopCoveragePolling();
    this.coverageState.set('cancelled');
    this.coverageJob.set({ ...job, status: 'cancelled' });
    this.api
      .cancelDetailedSpeciesCoverageJob(job.job_id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ error: () => undefined });
  }

  protected speciesCoverageView(speciesId: string): SpeciesCoverageView | undefined {
    return this.coverageViewBySpecies().get(speciesId);
  }

  protected updateSpeciesSearch(event: Event): void {
    this.speciesSearch.set((event.target as HTMLInputElement).value);
  }

  protected updateSpeciesGroup(event: Event): void {
    this.speciesGroup.set((event.target as HTMLSelectElement).value);
  }

  protected updateSpeciesIucn(event: Event): void {
    this.speciesIucn.set((event.target as HTMLSelectElement).value);
  }

  protected speciesAriaSort(
    columnId: SpeciesCoverageSortColumnId,
  ): 'ascending' | 'descending' | 'none' {
    return speciesCoverageSortAria(this.speciesSort(), columnId);
  }

  protected speciesSortIndicator(columnId: SpeciesCoverageSortColumnId): 'asc' | 'desc' | 'none' {
    return speciesCoverageSortIndicator(this.speciesSort(), columnId);
  }

  protected speciesSortByLabel(columnId: SpeciesCoverageSortColumnId): string {
    return this.translate.instant('analysis.overview.goalsWidget.modal.sortByColumn', {
      column: this.speciesSortColumnLabel(columnId),
    });
  }

  protected speciesHeaderSortColumn(headingId: string): SpeciesCoverageSortColumnId {
    return speciesCoverageSortColumnFromHeading(headingId) ?? 'relativeHeld';
  }

  protected onSpeciesSortHeader(columnId: SpeciesCoverageSortColumnId): void {
    this.speciesSort.set(nextSpeciesCoverageSortState(this.speciesSort(), columnId));
  }

  protected formatPercent(value: number): string {
    return formatSpeciesCoveragePercent(value, this.appLocale.locale());
  }

  protected formatAreaKm2(value: number): string {
    return `${this.areaNumberFormatter().format(value)} km²`;
  }

  /** An unknown group has no label key, so the translate pipe shows its ID unchanged. */
  protected speciesGroupLabelKey(group: string): string {
    return TAXON_GROUP_LABEL_KEYS[group] ?? group;
  }

  protected formatIucn(value: string | null): string {
    return value || this.translate.instant('analysis.aoi.customProfile.species.iucnNotReported');
  }

  private speciesSortValue(
    record: {
      id: string;
      scientific_name: string;
      range_area_km2?: number | null;
      range_in_aoi_area_km2?: number | null;
      range_in_aoi_pct?: number | null;
      pre_existing_covered_in_aoi_pct?: number | null;
      new_covered_in_aoi_pct?: number | null;
      solution_covered_in_aoi_pct?: number | null;
      availability?: string;
    },
    columnId: SpeciesCoverageSortColumnId,
  ): string | number | null {
    switch (columnId) {
      case 'name':
        return record.scientific_name;
      case 'nationalRangeKm2':
        if (this.usesCatalogNationalRange()) {
          return this.resolveRecordNationalRange(record).nationalRangeKm2;
        }
        if (record.availability === 'unavailable' || record.range_area_km2 == null) {
          return null;
        }
        return record.range_area_km2;
      case 'rangeInAoiPercent':
        if (this.usesCatalogNationalRange()) {
          return this.resolveRecordNationalRange(record).rangeInAoiPercent;
        }
        return record.range_in_aoi_pct ?? null;
      case 'preExistingRelativeHeld':
        return record.pre_existing_covered_in_aoi_pct ?? null;
      case 'newRelativeHeld':
        return record.new_covered_in_aoi_pct ?? null;
      case 'relativeHeld':
        return record.solution_covered_in_aoi_pct ?? null;
    }
  }

  private speciesSortColumnLabel(columnId: SpeciesCoverageSortColumnId): string {
    return this.translate.instant(`analysis.overview.goalsWidget.modal.sortColumns.${columnId}`);
  }

  private speciesSortStatusMessage(state: SpeciesCoverageSortState): string {
    const column = this.speciesSortColumnLabel(state.columnId);
    if (state.columnId === 'name') {
      return this.translate.instant(
        state.direction === 'asc'
          ? 'analysis.overview.goalsWidget.modal.sortedByColumnAz'
          : 'analysis.overview.goalsWidget.modal.sortedByColumnZa',
        { column },
      );
    }
    return this.translate.instant(
      state.direction === 'asc'
        ? 'analysis.overview.goalsWidget.modal.sortedByColumnAsc'
        : 'analysis.overview.goalsWidget.modal.sortedByColumnDesc',
      { column },
    );
  }

  protected inventoryStateKey(status: InventoryState['status'], reason?: string | null): string {
    if (status === 'unavailable' && isLiveSpeciesInventoryUnavailableReason(reason)) {
      return 'analysis.aoi.customProfile.species.stubbedUnavailable';
    }
    return `analysis.aoi.customProfile.states.${status}`;
  }

  protected hasQueuePosition(job: DetailedSpeciesJobResponse | null): boolean {
    return job?.queue_position !== null && job?.queue_position !== undefined;
  }

  protected hasWaitEstimate(job: DetailedSpeciesJobResponse | null): boolean {
    return job?.estimated_wait_seconds !== null && job?.estimated_wait_seconds !== undefined;
  }

  protected formatWaitEstimate(seconds: number | null | undefined): string {
    if (seconds === null || seconds === undefined) {
      return '';
    }
    if (seconds < 60) {
      return this.translate.instant('analysis.aoi.customProfile.species.waitSeconds', {
        count: Math.max(0, Math.round(seconds)),
      });
    }
    return this.translate.instant('analysis.aoi.customProfile.species.waitMinutes', {
      count: Math.max(1, Math.ceil(seconds / 60)),
    });
  }

  private resetForContextChange(): void {
    this.contextVersion += 1;
    this.cancelStaleCoverage();
    this.speciesSearch.set('');
    this.speciesGroup.set('all');
    this.speciesIucn.set('all');
    this.speciesSort.set({ ...DEFAULT_SPECIES_COVERAGE_SORT });
    this.precomputedCoverageRecords.set([]);
    this.catalogNationalRanges.set(new Map());
    if (this.modalOpen() && !this.speciesCoverageUnavailable()) {
      this.startDetailedSpeciesCoverage();
    }
  }

  private startDetailedSpeciesCoverage(forceRestart = false): void {
    const geometry = this.geometry();
    const solutionId = this.solutionId();
    if (!geometry || !solutionId || this.speciesCoverageUnavailable()) {
      return;
    }
    if (!forceRestart && this.coverageState() !== 'idle') {
      return;
    }

    this.stopCoveragePolling();
    const version = this.contextVersion;
    this.coverageState.set('submitting');
    this.coverageJob.set(null);
    this.coverageSubscription = this.api
      .createDetailedSpeciesCoverageJob({
        geometry,
        solution_id: solutionId,
      })
      .pipe(
        switchMap((created) =>
          this.isTerminalJob(created)
            ? of(created)
            : concat(
                of(created),
                timer(1500, 1500).pipe(
                  switchMap(() => this.api.getDetailedSpeciesCoverageJob(created.job_id)),
                  takeWhile((job) => !this.isTerminalJob(job), true),
                ),
              ),
        ),
        tap((job) => {
          if (version !== this.contextVersion) {
            return;
          }
          if (job.status === 'complete' && (!job.result || job.result.solution_id !== solutionId)) {
            this.coverageJob.set({
              ...job,
              status: 'failed',
              result: null,
              error_code: 'species_coverage_result_invalid',
            });
            this.coverageState.set('failed');
            return;
          }
          this.coverageJob.set(job);
          this.coverageState.set(
            job.status === 'failed'
              ? 'failed'
              : job.status === 'cancelled'
                ? 'cancelled'
                : 'active',
          );
        }),
        catchError((error) => {
          if (version === this.contextVersion) {
            this.coverageState.set(isSpeciesCoverageUnavailableError(error) ? 'idle' : 'failed');
          }
          return of(null);
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe();
  }

  private cancelStaleCoverage(): void {
    const job = this.coverageJob();
    this.stopCoveragePolling();
    if (job && (job.status === 'queued' || job.status === 'running')) {
      this.api
        .cancelDetailedSpeciesCoverageJob(job.job_id)
        .pipe(takeUntilDestroyed(this.destroyRef))
        .subscribe({ error: () => undefined });
    }
    this.coverageState.set('idle');
    this.coverageJob.set(null);
  }

  private stopCoveragePolling(): void {
    this.coverageSubscription?.unsubscribe();
    this.coverageSubscription = null;
  }

  private isTerminalJob(job: DetailedSpeciesJobResponse): boolean {
    return job.status === 'complete' || job.status === 'failed' || job.status === 'cancelled';
  }

  private buildCoverageView(record: DetailedSpeciesCoverageRecord): SpeciesCoverageView {
    const mesaCoverage =
      this.geometry() && !this.useSirapCoverageColumnOrder() && this.hasMesaCoverageFields(record)
        ? mapMesaSpeciesCoverage(record)
        : null;
    const coverageById = {
      'solution-coverage': mesaCoverage
        ? this.buildCoverageMetric(
            'solution-coverage',
            'analysis.aoi.customProfile.species.solutionCoverage',
            'analysis.aoi.customProfile.species.ofSpeciesRangeInsideAoi',
            record.scientific_name,
            mesaCoverage.coverageWithinAoiPercent,
            record.solution_covered_in_aoi_area_km2,
            '#475569',
          )
        : this.buildCoverageMetric(
            'solution-coverage',
            'analysis.aoi.customProfile.species.solutionCoverage',
            'analysis.aoi.customProfile.species.ofSpeciesRangeInsideAoi',
            record.scientific_name,
            record.solution_covered_in_aoi_pct,
            record.solution_covered_in_aoi_area_km2,
            '#475569',
          ),
      'pre-existing': this.buildCoverageMetric(
        'pre-existing',
        'analysis.aoi.customProfile.species.preExistingCoverage',
        'analysis.aoi.customProfile.species.ofSpeciesRangeInsideAoi',
        record.scientific_name,
        record.pre_existing_covered_in_aoi_pct,
        record.pre_existing_covered_in_aoi_area_km2,
        this.preExistingCoverageColor(),
      ),
      new: this.buildCoverageMetric(
        'new',
        'analysis.aoi.customProfile.species.newCoverage',
        'analysis.aoi.customProfile.species.ofSpeciesRangeInsideAoi',
        record.scientific_name,
        record.new_covered_in_aoi_pct,
        record.new_covered_in_aoi_area_km2,
        this.newCoverageColor(),
      ),
    } satisfies Record<'solution-coverage' | 'pre-existing' | 'new', SpeciesCoverageMetric>;
    const metricIds = this.useSirapCoverageColumnOrder()
      ? SIRAP_SPECIES_COVERAGE_METRIC_IDS
      : NATIONAL_SPECIES_COVERAGE_METRIC_IDS;

    const nationalRange = this.usesCatalogNationalRange()
      ? this.resolveRecordNationalRange(record)
      : {
          nationalRangeKm2: record.range_area_km2,
          rangeInAoiPercent: record.range_in_aoi_pct,
        };
    return {
      nationalRange: this.buildNationalRange(record, nationalRange.nationalRangeKm2),
      presence: this.buildCoverageMetric(
        'range-in-aoi',
        'analysis.aoi.customProfile.species.rangeInAoi',
        'analysis.aoi.customProfile.species.ofNationalModeledRange',
        record.scientific_name,
        nationalRange.rangeInAoiPercent,
        record.range_in_aoi_area_km2,
        '#0284c7',
      ),
      coverage: metricIds.map((metricId) => coverageById[metricId]),
      contributionToNationalCoveragePercent:
        mesaCoverage?.contributionToNationalCoveragePercent ?? null,
      contributionToNationalTargetPercent:
        mesaCoverage?.contributionToNationalTargetPercent ?? null,
    };
  }

  private buildNationalRange(
    record: DetailedSpeciesCoverageRecord,
    nationalRangeKm2: number | null,
  ): SpeciesNationalRange {
    const formattedAmount =
      nationalRangeKm2 === null || isNationalRangeUnavailable(record)
        ? this.translate.instant('analysis.common.valueUnavailable')
        : this.formatAreaKm2(nationalRangeKm2);
    return {
      formattedAmount,
      ariaLabel: [
        this.translate.instant(NATIONAL_RANGE_LABEL_KEY),
        record.scientific_name,
        formattedAmount,
      ].join(', '),
    };
  }

  private buildCoverageMetric(
    id: SpeciesCoverageMetric['id'],
    labelKey: string,
    denominatorKey: string,
    scientificName: string,
    percent: number | null,
    areaKm2: number | null,
    color: string,
    formattedAmountOverride?: string,
  ): SpeciesCoverageMetric {
    const formattedPercent = this.formatNullablePercent(percent);
    const formattedAmount =
      formattedAmountOverride ??
      (areaKm2 === null
        ? this.translate.instant('analysis.common.valueUnavailable')
        : this.formatAreaKm2(areaKm2));
    return {
      id,
      labelKey,
      denominatorKey,
      formattedPercent,
      formattedAmount,
      barPercent: percent === null ? 0 : clampSpeciesBarPercent(percent),
      color,
      ariaLabel: [
        this.translate.instant(labelKey),
        scientificName,
        formattedPercent,
        formattedAmount,
        this.translate.instant(denominatorKey),
      ].join(', '),
    };
  }

  private formatNullablePercent(value: number | null): string {
    return value === null
      ? this.translate.instant('analysis.common.valueUnavailable')
      : this.formatPercent(value);
  }

  private hasMesaCoverageFields(record: DetailedSpeciesCoverageRecord): boolean {
    return (
      record.total_in_aoi !== undefined &&
      record.held_in_aoi !== undefined &&
      record.coverage_within_aoi !== undefined
    );
  }

  private usesCatalogNationalRange(): boolean {
    return (
      this.geometry() !== null && this.geographyLevel() === 'siraps' && this.scopeId() !== null
    );
  }

  private resolveRecordNationalRange(record: {
    id: string;
    range_in_aoi_area_km2?: number | null;
  }): ResolvedCatalogNationalRange {
    return resolveCatalogNationalRange(
      record.range_in_aoi_area_km2 ?? 0,
      this.catalogNationalRanges().get(record.id),
    );
  }

  private toInventoryState(section: CustomAoiSpeciesSection): InventoryState {
    return {
      status: section.status,
      data: section,
      reason: section.reason ?? null,
    };
  }

  private canFallbackToPrecomputedSpecies(
    geographyLevel: GeographyLevel | null,
    scopeId: string | null,
    solutionId: string | null,
  ): boolean {
    return Boolean(solutionId && geographyLevel && scopeId);
  }

  private shouldFallbackToPrecomputedSpecies(
    state: LoadedInventoryState,
    geographyLevel: GeographyLevel | null,
    scopeId: string | null,
    solutionId: string | null,
  ): boolean {
    if (!this.canFallbackToPrecomputedSpecies(geographyLevel, scopeId, solutionId)) {
      return false;
    }
    if (state.status === 'failed') {
      return true;
    }
    if (state.status === 'unavailable') {
      return isLiveSpeciesInventoryUnavailableReason(state.reason ?? state.data?.reason);
    }
    return false;
  }

  private loadPrecomputedInventory(
    solutionId: string,
    geographyLevel: GeographyLevel,
    scopeId: string,
    records: Observable<HydratedSpeciesGoalsRecord[] | null> = this.speciesGoals.load(
      solutionId,
      geographyLevel,
      scopeId,
    ),
  ) {
    return records.pipe(
      map((records) => {
        if (records === null) {
          return {
            status: 'unavailable',
            data: null,
            reason: 'precomputed_species_unavailable',
          } satisfies InventoryState;
        }
        this.precomputedCoverageRecords.set(records);
        return {
          status: records.length > 0 ? 'complete' : 'empty',
          data: {
            status: records.length > 0 ? 'complete' : 'empty',
            records,
          },
        } satisfies InventoryState;
      }),
      catchError(() =>
        of<InventoryState>({
          status: 'failed',
          data: null,
        }),
      ),
    );
  }
}

function fractionToPercent(value: number | null): number | null {
  return value === null ? null : value * 100;
}
