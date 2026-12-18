import { NgTemplateOutlet } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { ArrayDataSource } from '@angular/cdk/collections';
import { CdkVirtualScrollViewport, ScrollingModule } from '@angular/cdk/scrolling';
import {
  Component,
  computed,
  DestroyRef,
  effect,
  HostListener,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import {
  resolveLayerLabel,
  isMecCompactV2Document,
  reachesCoverageCheckpoint,
  type AOI,
  type AnalysisMetricSectionFixture,
  type CachedSolutionMetricsDocument,
  type CustomPolygonMetricId,
  type CustomPolygonMetricsGeometry,
  type CustomPolygonMetricsResponse,
  type DetailedSpeciesCoverageRecord,
  type DetailedSpeciesCoverageRequest,
  type DetailedSpeciesJobResponse,
  type GoalFeatureRow,
  type GoalFeatureType,
  type GeographyLevel,
  type HydratedSpeciesGoalsRecord,
  type LayerLocale,
  hydrateMesaEcosystemCoverageRows,
  type MecCompactDocument,
  type MesaEcosystemCoverageCompactDocument,
  type MesaEcosystemCoverageRow,
  type MecViewId,
  type MetricComparisonValue,
  type MetricReadinessStatus,
  type MetricValue,
  type MetricValueFormatHint,
  type Solution,
  type SolutionGoalsDocument,
  type CatalogSolution,
  type StrategicEcosystemOutcomesDocument,
} from '@core/models';
import {
  getSolutionIncludeFlags,
  getSolutionTargetLevel,
  getSolutionTargetTypes,
  normalizeSolutionToken,
  solutionCostMatchesChoice,
} from '@core/models/solution-matching.utils';
import {
  AVAILABLE_SIRAP_REGION_IDS,
  isSirapRegionId,
  sirapRegionLabel,
  type SirapRegionId,
} from '@core/models/sirap-access.model';
import { ApiService } from '@core/services/api.service';
import { AppLocaleService } from '@core/services/app-locale.service';
import { nationalMetrics } from '@core/services/cached-metrics.utils';
import {
  MecMetricsLoaderService,
  type MecNationalDenominatorLoadResult,
  type MecMetricsLoadResult,
} from '@core/services/mec-metrics-loader.service';
import { MesaEcosystemCoverageLoaderService } from '@core/services/mesa-ecosystem-coverage-loader.service';
import {
  AppStateService,
  type AreaDisplayUnit,
  type ComparisonVisualizationMode,
  type MetricNumberFormatMode,
  type RightSidebarMode,
} from '@core/services/app-state.service';
import { SolutionCatalogService } from '@core/services/solution-catalog.service';
import { SolutionGoalsLoaderService } from '@core/services/solution-goals-loader.service';
import { SpeciesGoalsLoaderService } from '@core/services/species-goals-loader.service';
import { StrategicEcosystemOutcomesLoaderService } from '@core/services/strategic-ecosystem-outcomes-loader.service';
import {
  strategicOutcomeRowsForSolution,
  type StrategicEcosystemOutcomeRow,
} from '@core/services/strategic-ecosystem-outcomes.utils';
import { SolutionLayerService } from '@features/map/services/solution-layer.service';
import { FEATURE_FLAGS } from '@feature-flags';
import { InfoIconComponent } from '@core/shared/info-icon/info-icon';
import { ModalShellComponent } from '@core/shared/modal-shell/modal-shell';
import { TableHeaderTooltipComponent } from '@core/shared/table-header-tooltip/table-header-tooltip';
import type { EcosystemClassificationView } from '@features/left-sidebar/map-layers-panel/map-layers-panel-ecosystem.config';
import { TranslatePipe, TranslateService } from '@ngx-translate/core';
import {
  catchError,
  concat,
  distinctUntilChanged,
  finalize,
  forkJoin,
  map,
  of,
  switchMap,
  take,
  takeWhile,
  tap,
  throwError,
  timer,
} from 'rxjs';
import type { Observable } from 'rxjs';
import {
  AOI_ECOSYSTEM_SEGMENTS,
  CHART_PALETTES,
  type ChartPaletteId,
} from '@core/models/chart-palette.model';
import {
  aoiTypeToGeographyLevel,
  extractRawAoiScopeId,
  isMetricCompatibleAoiSource,
  resolveCachedAoiMetrics,
} from '../utils/aoi-cached-metrics.utils';
import { COLOMBIA_REFERENCE_AREA_KM2 } from '@features/map/utils/solution-raster.utils';
import {
  classifyCustomAoiBiodiversityEstimate,
  getCustomAoiSpeciesLoadingKey as resolveCustomAoiSpeciesLoadingKey,
  type CustomAoiBiodiversityEstimateBand,
  type CustomAoiSpeciesLoadingStage,
} from '../utils/custom-aoi-species.utils';
import {
  buildMetricComparisons as buildMetricComparisonValues,
  buildMetricSections,
} from '../utils/metric-display-builders.utils';
import {
  COMPARISON_METRIC_BLUEPRINTS,
  COMPARISON_SECTION_META,
  COMPARISON_SECTION_ORDER,
  CUSTOM_AOI_FAST_METRIC_IDS,
  CUSTOM_AOI_METRIC_DEFINITIONS,
  CUSTOM_AOI_SPECIES_METRIC_IDS,
  OVERVIEW_METRIC_BLUEPRINTS,
  OVERVIEW_SECTION_LOOKUP,
  OVERVIEW_SECTION_ORDER,
  overviewBlueprintVisibleForDomain,
  type ComparisonDeltaTone,
  type ComparisonMetricBlueprint,
  type ComparisonSectionId,
  type CustomAoiMetricDefinition,
  type OverviewMetricBlueprint,
  type OverviewMetricSection,
} from './panel-switcher.config';
import {
  DEFAULT_SPECIES_COVERAGE_SORT,
  nextSpeciesCoverageSortState,
  parseSpeciesCoverageSortSelectValue,
  speciesCoverageSortAria,
  speciesCoverageSortColumnFromHeading,
  speciesCoverageSortIndicator,
  speciesCoverageSortSelectValue,
  sortSpeciesCoverageRows,
  type SpeciesCoverageSortColumnId,
  type SpeciesCoverageSortState,
} from '../utils/species-coverage-sort.utils';
import {
  appendUnit as appendMetricUnit,
  areaUnitLabel,
  formatAreaValue as formatAreaMetricValue,
  formatSirapCompactArea,
  formatSirapProgressPercent,
  formatMetricDelta,
  formatMetricValue as formatPresentedMetricValue,
  formatNumber as formatPresentedNumber,
  formatPanelMetric,
  formatSpeciesCoveragePercent,
  getMetricDisplayUnit,
  isDisplayableMetricValue,
  displayableMetricValue,
  metricAvailabilityNote,
  type MetricFormatOptions,
} from '../utils/metric-presentation.utils';
import {
  applyMesaRelativeHeldToIavhRows,
  buildRegionalPlanningCellRows,
  buildCustomMecData,
  buildDummyCoverageRows,
  buildMecCoverageRowsByView,
  buildMecPreviewItems,
  calculateOverlapPercent,
  ECOSYSTEM_CLASSIFICATION_SUMMARY_URL,
  isMecViewAvailable,
  isWholeMetricCompatibleSirapAoi,
  mecAreaReferenceKey,
  MEC_BREAKDOWNS,
  resolveMecScopeSummary,
  resolveMecScopeIndex,
  resolveSirapMecScopeIndex,
  slugify,
  type MecBreakdownConfig,
  type MecBreakdownId,
  type MecCoverageRow,
  type CustomMecData,
  type MecPreviewItem,
  type MecSortId,
  STRATEGIC_ECOSYSTEM_BARS,
} from './aoi-ecosystems.utils';
import {
  backfillAoiSpeciesRichnessMetrics,
  formatSpeciesGroupsProtectedValue,
  formatSpeciesReferenceSplit,
  formatSpeciesReferenceUnit,
  formatSpeciesReferenceValue,
  needsSpeciesGoalsRichnessBackfill,
  overviewMetricCandidateIds,
  readSpeciesReferenceSummary,
  rollupSpeciesGoalsTaxa,
  SPECIES_GOALS_TAXA_IDS,
  SPECIES_RICHNESS_METRIC_BY_TAXON,
  summarizeEcosystemGoals,
  summarizeSpeciesGoalsRecords,
  type SpeciesReferenceGroupSummary,
  type SpeciesReferenceSplit,
  type SpeciesReferenceSummary,
} from './overview-metrics.utils';
import { isEcosystemServiceFeatureId } from '@core/models/ecosystem-service-layers';
import { classifyOverviewTargetDomains } from './overview-target-domains.utils';
import {
  CustomAoiSpeciesInventoryComponent,
  resolveCatalogNationalRange,
} from '../custom-aoi-species-inventory/custom-aoi-species-inventory';

type SidebarTab = 'overview' | 'aoi' | 'comparison';
type AoiSectionId =
  | 'general'
  | 'bio'
  | 'ecosystems'
  | 'strategic'
  | 'carbon'
  | 'land'
  | 'cultural'
  | 'marine';
type MetricsCsvRow = string[];
type CsvMetadataRow = [string, string];
type CsvScenarioInputRow = [string, string, string];
type MetricsCsvExportScope = 'overview' | 'aoi' | 'comparison';

interface MetricsCsvPreamble {
  exportDetails: CsvMetadataRow[];
  scenarioInputs: CsvScenarioInputRow[];
}

interface OverviewMetricDisplayEntry {
  id: string;
  labelKey: string;
  descriptionKey: string;
  methodologyKey?: string;
  sourceLabelKey?: string;
  sourceUrlKey?: string;
  iconClass?: string;
  value: string;
  fullValue: string | null;
  unit: string;
  /** Localized caveat when the metric is `partial`; empty when the value is complete. */
  partialNote: string;
  /** Dual 17/30 counts when national/targetless checkpoints differ. */
  referenceSplit?: SpeciesReferenceSplit | null;
  conditional: boolean;
  unavailable: boolean;
}

/** National groundwater recharge zone on the 1 km planning grid. The metrics release
 * publishes the selected recharge area but no percent-of-national value. */
const NATIONAL_GROUNDWATER_RECHARGE_AREA_KM2 = 291_623;

function ecosystemServiceGoalRows(document: SolutionGoalsDocument): GoalFeatureRow[] {
  return document.features.other.filter(
    (feature) => feature.relativeTarget !== null && isEcosystemServiceFeatureId(feature.featureId),
  );
}

const serviceLabelKey = (featureId: string) =>
  `analysis.overview.goalsWidget.services.${featureId}`;

interface OverviewGoalsDomainEntry {
  /** One row per feature, for domains small enough to list in the card. */
  featureRows?: CoverageFeature[];
  /** The rows already say everything, so the card offers no breakdown. */
  hideBreakdown?: boolean;
  id: string;
  featureType: GoalFeatureType;
  labelKey: string;
  methodLabelKey?: string;
  /** True when this domain was part of the solution's target set (prioritizr optimized for it). */
  targeted: boolean;
  targetLabel: string;
  /** The one target every feature shares; null when they differ or none is published. */
  targetPercent: number | null;
  metCount: number;
  totalCount: number;
  pctMet: number | null;
  /** Untargeted domains only: how many features incidentally reached the 17%/30% range-coverage checkpoints. */
  reached17Count: number;
  reached30Count: number;
}

interface OverviewGoalsTaxaEntry {
  id: string;
  label: string;
  metCount: number;
  totalCount: number;
  pctMet: number | null;
  reached17Count: number;
  reached30Count: number;
}

type GoalsModalSource = 'overview' | 'aoi';
type GoalsModalScope = 'solution-overview' | 'selected-aoi';
type GoalsModalFilterId =
  | 'all'
  | 'met'
  | 'not-met'
  | 'reached17'
  | 'below17'
  | 'reached30'
  | 'below30';

interface GoalsModalRow {
  id: string;
  name: string;
  secondaryLabel: string | null;
  taxonGroup: string | null;
  iucnStatus: string | null;
  met: boolean | null;
  relativeTarget: number | null;
  relativeHeld: number | null;
  preExistingRelativeHeld: number | null;
  newRelativeHeld: number | null;
  nationalRangeKm2: number | null;
  rangeInAoiAreaKm2: number | null;
  rangeInAoiPercent: number | null;
  rangeInSirapPercent: number | null;
  ecosystemAreaKm2: number | null;
  nationalExtentKm2: number | null;
  sirapExtentKm2: number | null;
  ecosystemSharePercent: number | null;
  nationalEcosystemSharePercent: number | null;
  solutionCoverageAreaKm2: number | null;
  remainingCoverageAreaKm2: number | null;
  remainingRelativeHeld: number | null;
  preExistingCoverageAreaKm2: number | null;
  newCoverageAreaKm2: number | null;
  reached17: boolean;
  reached30: boolean;
  notOnPlanningGrid?: boolean;
}

interface GoalsModalSummary {
  metCount: number;
  totalCount: number;
  pctMet: number | null;
  reached17Count: number;
  reached30Count: number;
}

interface ComparisonMetricDisplayEntry {
  id: string;
  labelKey: string;
  descriptionKey: string;
  baseline: string;
  baselineFull: string | null;
  candidate: string;
  candidateFull: string | null;
  delta: string;
  deltaFull: string | null;
  conditional: boolean;
  unavailable: boolean;
  deltaTone: ComparisonDeltaTone;
}

interface ComparisonMetricSection {
  id: ComparisonSectionId;
  titleKey: string;
  toneClass: 'general' | 'bio' | 'eco' | 'socio' | 'protect';
  metrics: ComparisonMetricDisplayEntry[];
}

interface SpatialOverlapDisplayEntry {
  id: string;
  labelKey: string;
  descriptionKey: string;
  value: string;
  fullValue: string | null;
  colorClass: 'overlap' | 'baseline' | 'candidate';
}

interface AoiBiodiversityBar {
  id: string;
  label: string;
  count: number | null;
}

interface AoiLandUseBar {
  id: string;
  metricId: CustomPolygonMetricId;
  label: string;
  percent: number;
  displayValue: string;
  color: string;
}

interface EcosystemClassificationSummaryValue {
  label: string;
  areaSquareKilometers: number;
}

interface EcosystemClassificationSummarySection {
  view: EcosystemClassificationView;
  values: EcosystemClassificationSummaryValue[];
}

interface EcosystemClassificationSummary {
  classifications: EcosystemClassificationSummarySection[];
}

interface ComparisonVisualizationOption {
  id: ComparisonVisualizationMode;
  labelKey: string;
  descriptionKey: string;
}

interface SirapOverviewMetricEntry {
  id: string;
  metricId: string;
  labelKey: string;
  value: string;
}

interface SirapOverviewTargetFeature {
  id: string;
  label: string;
  achievedPercent: number;
  achievedAreaKm2: number | null;
  targetPercent: number;
  shortfallPercent: number;
  met: boolean;
}

interface CoverageFeature {
  id: string;
  labelKey: string;
  achievedPercent: number;
  achievedAreaKm2: number | null;
  /** Reached its target, or the 17% checkpoint when the scenario did not target it. */
  met: boolean;
  /** Null when the scenario did not target the feature. */
  targetPercent: number | null;
  reached17: boolean;
  reached30: boolean;
}

interface CoverageTick {
  key: '17' | '30' | 'target';
  percent: number;
  colorClass: string;
  labelKey: string;
  /** Hover area, as percentages of the bar. */
  areaStart: number;
  areaWidth: number;
  /** Where the tick sits inside its hover area, in percent. */
  offsetInArea: number;
}

/** How far the last tick's hover area reaches to its right, in percent of the bar. */
const LAST_TICK_HOVER_REACH = 17;

/** Neighboring hover areas meet halfway between their ticks, so a tick never needs a precise aim. */
function buildCoverageTicks(target: number | null): CoverageTick[] {
  const isTarget = (percent: number) => target !== null && Math.abs(target - percent) < 0.01;
  const ticks: Pick<CoverageTick, 'key' | 'percent' | 'colorClass'>[] = [
    { key: '17', percent: 17, colorClass: 'bg-green-300' },
    { key: '30', percent: 30, colorClass: 'bg-green-700' },
  ];
  if (target !== null && !isTarget(17) && !isTarget(30)) {
    const percent = Math.min(100, Math.max(0, target));
    ticks.push({ key: 'target', percent, colorClass: 'bg-slate-900' });
    ticks.sort((a, b) => a.percent - b.percent);
  }
  return ticks.map((tick, index) => {
    const previous = ticks[index - 1];
    const next = ticks[index + 1];
    const areaStart = previous ? (previous.percent + tick.percent) / 2 : 0;
    const areaEnd = next
      ? (tick.percent + next.percent) / 2
      : Math.min(100, tick.percent + LAST_TICK_HOVER_REACH);
    const areaWidth = areaEnd - areaStart;
    return {
      ...tick,
      labelKey:
        tick.key === 'target' || isTarget(tick.percent)
          ? 'analysis.overview.goalsWidget.sirap.targetLabel'
          : `analysis.overview.goalsWidget.legend${tick.key}`,
      areaStart,
      areaWidth,
      offsetInArea: ((tick.percent - areaStart) / areaWidth) * 100,
    };
  });
}

interface SirapOverviewTargetGroup {
  id: string;
  label: string;
  targetPercent: number;
  targetMode: string;
  features: SirapOverviewTargetFeature[];
}

type CustomAoiMetricRequestMode = 'fast' | 'species';

type MecUnavailableReason =
  | 'no-selection'
  | 'custom-aoi'
  | 'marine-solution'
  | 'partial-sirap'
  | 'no-url';
type MecPanelState =
  | { status: 'unavailable'; reason: MecUnavailableReason }
  | { status: 'loading'; source?: 'custom' }
  | { status: 'error'; error: 'http' | 'invalid-document'; source?: 'custom' }
  | { status: 'scope-missing'; document: MecCompactDocument }
  | {
      status: 'loaded';
      document: MecCompactDocument;
      scopeIndex: number;
      nationalDocument: MecCompactDocument | null;
      referenceScopeIndex: number;
    }
  | { status: 'custom'; data: CustomMecData };
type MecRequest =
  | { key: string; kind: 'unavailable'; reason: MecUnavailableReason }
  | {
      key: string;
      kind: 'load';
      solutionId: string;
      geographyLevel: GeographyLevel;
      aoi: AOI;
    }
  | {
      key: string;
      kind: 'custom-load';
      solutionId?: string;
      geometry: CustomPolygonMetricsGeometry;
    };
const AREA_UNIT_OPTIONS: AreaDisplayUnit[] = ['km2', 'hectares'];

/** Regional SIRAP products exclude these national custom-AOI metric ids. */
const SIRAP_CUSTOM_AOI_EXCLUDED_METRIC_IDS = new Set<CustomPolygonMetricId>([
  'carbon_storage_biomass',
  'national_contribution',
  'mangrove_coverage',
  'soil_organic_carbon',
  'carbon_pct_of_national',
]);

const CUSTOM_AOI_SPECIES_DELAYED_STAGE_MS = 10_000;
const CUSTOM_AOI_SPECIES_EXTENDED_STAGE_MS = 60_000;
/** Prioritizr planning grid cells are 1 km x 1 km (EPSG:9377, 1000 m transform). */
const PLANNING_CELL_AREA_KM2 = 1;
const GOALS_MODAL_VIRTUAL_ROW_SIZE_PX = 57;
const GOALS_MODAL_VIRTUAL_MIN_BUFFER_PX = GOALS_MODAL_VIRTUAL_ROW_SIZE_PX * 4;
const GOALS_MODAL_VIRTUAL_MAX_BUFFER_PX = GOALS_MODAL_VIRTUAL_ROW_SIZE_PX * 8;
const GOALS_MODAL_GRID_FEATURE_COL = 'minmax(15rem, 1fr)';
const GOALS_MODAL_GRID_CHECKPOINT_COL = 'minmax(10rem, 1fr)';
const GOALS_MODAL_GRID_SPECIES_TARGET_STATUS_COLS = 'minmax(8rem, 1fr) minmax(7rem, 1fr)';
const GOALS_MODAL_GRID_ECOSYSTEM_TARGET_STATUS_COLS = 'minmax(8rem, 1fr) minmax(8rem, 1fr)';
const GOALS_MODAL_GRID_NATIONAL_SPECIES_METRIC_COLS =
  'minmax(11rem, 1fr) minmax(12rem, 1fr) minmax(12rem, 1fr) minmax(15rem, 1.2fr)';
const GOALS_MODAL_GRID_EXPANDED_SPECIES_METRIC_COLS =
  'minmax(11rem, 1fr) minmax(12rem, 1fr) minmax(12rem, 1fr) minmax(12rem, 1fr) minmax(12rem, 1fr)';
const GOALS_MODAL_GRID_COMPACT_SPECIES_METRIC_COLS = 'minmax(15rem, 1.2fr)';
const GOALS_MODAL_GRID_NATIONAL_ECOSYSTEM_METRIC_COLS =
  'minmax(8rem, 1fr) minmax(8rem, 1fr) minmax(8rem, 1fr) minmax(15rem, 1.2fr)';
const GOALS_MODAL_GRID_SIRAP_ECOSYSTEM_METRIC_COLS =
  'minmax(8rem, 1fr) minmax(8rem, 1fr) minmax(8rem, 1fr) minmax(8rem, 1fr) minmax(8rem, 1fr) minmax(15rem, 1.2fr)';
const MEC_MODAL_VIRTUAL_ROW_SIZE_PX = 57;
const MEC_MODAL_VIRTUAL_MIN_BUFFER_PX = MEC_MODAL_VIRTUAL_ROW_SIZE_PX * 4;
const MEC_MODAL_VIRTUAL_MAX_BUFFER_PX = MEC_MODAL_VIRTUAL_ROW_SIZE_PX * 8;
const MEC_MODAL_VIRTUAL_SCROLL_THRESHOLD = 30;
const GOALS_MODAL_COVERAGE_METRICS = [
  {
    id: 'range-in-aoi',
    areaKey: 'rangeInAoiAreaKm2',
    percentKey: 'rangeInAoiPercent',
  },
  {
    id: 'solution-coverage',
    areaKey: 'solutionCoverageAreaKm2',
    percentKey: 'relativeHeld',
  },
  {
    id: 'pre-existing-coverage',
    areaKey: 'preExistingCoverageAreaKm2',
    percentKey: 'preExistingRelativeHeld',
  },
  {
    id: 'new-coverage',
    areaKey: 'newCoverageAreaKm2',
    percentKey: 'newRelativeHeld',
  },
] as const;
const SIRAP_GOALS_MODAL_COVERAGE_METRICS = [
  GOALS_MODAL_COVERAGE_METRICS[0],
  GOALS_MODAL_COVERAGE_METRICS[2],
  GOALS_MODAL_COVERAGE_METRICS[3],
  GOALS_MODAL_COVERAGE_METRICS[1],
] as const;
const GOALS_MODAL_NATIONAL_COVERAGE_METRICS = [
  {
    id: 'pre-existing-coverage',
    areaKey: 'preExistingCoverageAreaKm2',
    percentKey: 'preExistingRelativeHeld',
  },
  {
    id: 'new-coverage',
    areaKey: 'newCoverageAreaKm2',
    percentKey: 'newRelativeHeld',
  },
] as const;
const EXPANDED_MEC_COLUMN_HEADINGS = [
  {
    id: 'available',
    labelKey: 'analysis.aoi.mec.modal.areaInsideAoi',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.areaInsideAoi',
    align: 'start',
  },
  {
    id: 'national-share',
    labelKey: 'analysis.aoi.mec.modal.nationalExtentInsideAoi',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.nationalExtentInsideAoi',
    align: 'start',
  },
  {
    id: 'aoi-share',
    labelKey: 'analysis.aoi.mec.modal.mappedAoiOccupied',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.mappedAoiOccupied',
    align: 'start',
  },
  {
    id: 'total-coverage',
    labelKey: 'analysis.aoi.mec.modal.totalCoverage',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.totalCoverage',
    align: 'start',
  },
  {
    id: 'pre-existing-coverage',
    labelKey: 'analysis.aoi.mec.modal.preExistingCoverage',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.preExistingCoverage',
    align: 'start',
  },
  {
    id: 'new-coverage',
    labelKey: 'analysis.aoi.mec.modal.newCoverage',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.newCoverage',
    align: 'start',
  },
] as const;
const COMPACT_MEC_COLUMN_HEADINGS = [
  {
    id: 'category',
    labelKey: 'analysis.aoi.mec.modal.category',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.category',
    align: 'start',
  },
  {
    id: 'available',
    labelKey: 'analysis.aoi.mec.modal.availableArea',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.areaInsideAoi',
    align: 'start',
  },
  {
    id: 'coverage',
    labelKey: 'analysis.aoi.mec.modal.solutionCoverage',
    questionKey: 'analysis.aoi.mec.modal.columnQuestions.totalCoverage',
    align: 'start',
  },
] as const;

@Component({
  selector: 'app-panel-switcher',
  standalone: true,
  imports: [
    TranslatePipe,
    NgTemplateOutlet,
    InfoIconComponent,
    ModalShellComponent,
    TableHeaderTooltipComponent,
    ScrollingModule,
    CustomAoiSpeciesInventoryComponent,
  ],
  templateUrl: './panel-switcher.html',
  styleUrl: './panel-switcher.scss',
})
export class PanelSwitcherComponent {
  private readonly customAoiSpeciesInventory = viewChild<CustomAoiSpeciesInventoryComponent>(
    'customAoiSpeciesInventory',
  );
  private readonly goalsModalSpeciesViewport = viewChild<CdkVirtualScrollViewport>(
    'goalsModalSpeciesViewport',
  );
  private readonly mecModalViewport = viewChild<CdkVirtualScrollViewport>('mecModalViewport');
  protected readonly customAoiSpeciesInventoryRequested = signal(false);
  protected readonly customAoiAreaProfileEnabled = FEATURE_FLAGS.customAoiAreaProfile;
  private readonly aoiSpeciesColorSlotByPalette: Record<ChartPaletteId, Record<string, number>> = {
    okabeIto: {
      plants: 2,
      mammals: 1,
      birds: 0,
      amphibians: 3,
      reptiles: 4,
    },
    tolBright: {
      plants: 2,
      mammals: 1,
      birds: 0,
      amphibians: 3,
      reptiles: 4,
    },
    tolMuted: {
      plants: 2,
      mammals: 0,
      birds: 1,
      amphibians: 3,
      reptiles: 4,
    },
    viridisBalanced: {
      plants: 3,
      mammals: 0,
      birds: 1,
      amphibians: 3,
      reptiles: 4,
    },
    cividisBalanced: {
      plants: 3,
      mammals: 1,
      birds: 2,
      amphibians: 0,
      reptiles: 4,
    },
  };
  private readonly aoiBiodiversityBaseCounts: readonly {
    id: string;
    labelKey: string;
    count: number;
  }[] = [
    { id: 'mammals', labelKey: 'analysis.aoi.biodiversityTaxa.mammals', count: 42 },
    { id: 'birds', labelKey: 'analysis.aoi.biodiversityTaxa.birds', count: 131 },
    { id: 'amphibians', labelKey: 'analysis.aoi.biodiversityTaxa.amphibians', count: 44 },
    { id: 'reptiles', labelKey: 'analysis.aoi.biodiversityTaxa.reptiles', count: 38 },
    { id: 'plants', labelKey: 'analysis.aoi.biodiversityTaxa.plants', count: 27 },
  ];
  private readonly aoiLandUseBaseBars: readonly {
    id: string;
    metricId: CustomPolygonMetricId;
    ofAoiMetricId: CustomPolygonMetricId;
    labelKey: string;
    dummyPercent: number;
    color: string;
  }[] = [
    {
      id: 'artificial-surfaces',
      metricId: 'land_use_artificial_surfaces_pct',
      ofAoiMetricId: 'land_use_artificial_surfaces_pct_of_aoi',
      labelKey: 'analysis.aoi.landUseLabels.artificialSurfaces',
      dummyPercent: 15,
      color: '#94a3b8',
    },
    {
      id: 'agricultural-areas',
      metricId: 'land_use_agricultural_areas_pct',
      ofAoiMetricId: 'land_use_agricultural_areas_pct_of_aoi',
      labelKey: 'analysis.aoi.landUseLabels.agriculturalAreas',
      dummyPercent: 25,
      color: '#D6A23A',
    },
    {
      id: 'forests-and-semi-natural-areas',
      metricId: 'land_use_forests_and_semi_natural_areas_pct',
      ofAoiMetricId: 'land_use_forests_and_semi_natural_areas_pct_of_aoi',
      labelKey: 'analysis.aoi.landUseLabels.forestsAndSemiNaturalAreas',
      dummyPercent: 60,
      color: '#16a34a',
    },
    {
      id: 'wetlands',
      metricId: 'land_use_wetlands_pct',
      ofAoiMetricId: 'land_use_wetlands_pct_of_aoi',
      labelKey: 'analysis.aoi.landUseLabels.wetlands',
      dummyPercent: 0,
      color: '#2dd4bf',
    },
    {
      id: 'water-bodies',
      metricId: 'land_use_water_bodies_pct',
      ofAoiMetricId: 'land_use_water_bodies_pct_of_aoi',
      labelKey: 'analysis.aoi.landUseLabels.waterBodies',
      dummyPercent: 0,
      color: '#2563eb',
    },
  ];
  private readonly appState = inject(AppStateService);
  private readonly appLocale = inject(AppLocaleService);
  private readonly api = inject(ApiService);
  private readonly http = inject(HttpClient, { optional: true });
  private readonly solutionCatalog = inject(SolutionCatalogService);
  private readonly solutionGoals = inject(SolutionGoalsLoaderService);
  private readonly speciesGoals = inject(SpeciesGoalsLoaderService);
  private readonly strategicOutcomes = inject(StrategicEcosystemOutcomesLoaderService);
  private readonly mecMetrics = inject(MecMetricsLoaderService);
  private readonly mesaEcosystemCoverage = inject(MesaEcosystemCoverageLoaderService);
  private readonly solutionLayer = inject(SolutionLayerService);
  private readonly translate = inject(TranslateService);
  private readonly destroyRef = inject(DestroyRef);
  private customAoiMetricsRequestSequence = 0;
  private customAoiSpeciesStageTimeouts: ReturnType<typeof setTimeout>[] = [];
  private goalsModalPreparationFrame: number | null = null;
  private goalsModalPreparationTimer: ReturnType<typeof setTimeout> | null = null;

  /** Reactive comparison colors sourced from the SolutionLayerService (driven by the left sidebar). */
  protected readonly comparisonBaselineColor = this.solutionLayer.baselineColor$;
  protected readonly comparisonCandidateColor = this.solutionLayer.candidateColor$;
  protected readonly comparisonOverlapColor = this.solutionLayer.overlapColor$;
  protected readonly solutionColor = this.solutionLayer.solutionColor$;
  protected readonly existingProtectedColor = this.solutionLayer.existingProtectedColor$;

  protected readonly rightSidebarMode = this.appState.rightSidebarMode$;
  protected readonly activeSolution = this.appState.activeSolution$;
  protected readonly customAoiDrawStatus = this.appState.customAoiDrawStatus$;
  protected readonly activeScenarioName = computed(
    () =>
      this.appState.activeSolutionLabel$()?.trim() ||
      this.localizedText('mapLayersPanel.activeSolutionLabel'),
  );
  protected readonly comparisonBaselineName = computed(
    () =>
      this.appState.activeSolutionLabel$()?.trim() ||
      this.localizedText('mapLayersPanel.activeSolutionLabel'),
  );
  protected readonly selectedAoi = this.appState.selectedAOI$;
  protected readonly customAoiGeometry = this.appState.customAOIGeometry$;
  protected readonly customAoiUpload = this.appState.customAoiUpload$;
  protected readonly isReadingCustomAoiUpload = signal(false);
  protected readonly customAoiUploadErrorKey = signal<string | null>(null);
  protected readonly comparisonSolution = this.appState.comparisonSolution$;
  protected readonly comparisonCandidateName = computed(
    () =>
      this.appState.comparisonSolutionLabel$()?.trim() ||
      this.localizedText('analysis.comparison.candidateLabel'),
  );
  protected readonly isComparisonCandidateNameEditing = signal(false);
  protected readonly isComparisonCandidateEditMenuOpen = signal(false);
  protected readonly comparisonCandidateNameDraft = signal('');
  protected readonly comparisonVisualizationMode = this.appState.comparisonVisualizationMode$;
  protected readonly fillDummyOverviewMetrics = this.appState.fillDummyOverviewMetrics$;
  protected readonly fillDummyComparisonMetrics = this.appState.fillDummyComparisonMetrics$;
  protected readonly showMetricIcons = this.appState.showMetricIcons$;
  protected readonly metricNumberFormatMode = this.appState.metricNumberFormatMode$;
  protected readonly areaDisplayUnit = this.appState.areaDisplayUnit$;
  protected readonly areaUnitOptions = AREA_UNIT_OPTIONS;
  protected readonly sidebarTabs: SidebarTab[] = ['overview', 'aoi', 'comparison'];
  protected readonly overviewSections = signal<AnalysisMetricSectionFixture[]>([]);
  protected readonly cachedMetricsDocument = signal<CachedSolutionMetricsDocument | null>(null);
  protected readonly solutionGoalsDocument = signal<SolutionGoalsDocument | null>(null);
  protected readonly strategicOutcomesDocument = signal<StrategicEcosystemOutcomesDocument | null>(
    null,
  );
  protected readonly isGoalsLoading = signal(false);
  protected readonly goalsLoadFailed = signal(false);
  private readonly overviewSpeciesGoalsRecords = signal<HydratedSpeciesGoalsRecord[] | null>(null);
  private readonly aoiSpeciesGoalsRecords = signal<HydratedSpeciesGoalsRecord[] | null>(null);
  protected readonly customAoiMetrics = signal<MetricValue[]>([]);
  protected readonly isCustomAoiMetricsLoading = signal(false);
  protected readonly customAoiMetricsLoadFailed = signal(false);
  protected readonly customAoiMetricsMessage = signal<string | null>(null);
  protected readonly isCustomAoiSpeciesMetricsLoading = signal(false);
  protected readonly customAoiSpeciesMetricsLoadFailed = signal(false);
  protected readonly customAoiSpeciesMetricsMessage = signal<string | null>(null);
  protected readonly customAoiSpeciesLoadingStage = signal<CustomAoiSpeciesLoadingStage>('initial');
  protected readonly customAoiBiodiversityEstimateBand =
    computed<CustomAoiBiodiversityEstimateBand>(() => this.classifyCustomAoiBiodiversityEstimate());
  protected readonly comparisonCandidateMetricsDocument =
    signal<CachedSolutionMetricsDocument | null>(null);
  protected readonly isOverviewLoading = signal(false);
  protected readonly overviewLoadFailed = signal(false);
  protected readonly overviewGainMetrics = computed<OverviewMetricDisplayEntry[]>(() =>
    this.buildOverviewMetricDisplayEntries('gains'),
  );
  protected readonly overviewEcosystemServicesMetrics = computed<OverviewMetricDisplayEntry[]>(() =>
    this.buildOverviewMetricDisplayEntries('ecosystemServices'),
  );
  protected readonly overviewCostMetrics = computed<OverviewMetricDisplayEntry[]>(() =>
    this.buildOverviewMetricDisplayEntries('costs'),
  );
  /**
   * A regional packet is authoritative for the whole SIRAP only when both its catalog scope and
   * its loaded primary geography explicitly declare that scope. Selected AOIs are intentionally
   * not part of this decision.
   */
  protected readonly isSirapScopedSolution = computed(() => {
    const catalogSolution = this.findActiveCatalogSolution(this.activeSolution());
    return (
      normalizeSolutionToken(catalogSolution?.scope ?? '') === 'sirap' ||
      normalizeSolutionToken(catalogSolution?.finderInputs?.scope ?? '') === 'sirap'
    );
  });
  protected readonly supportsSirapCustomAoiMetrics = computed(() => {
    if (!this.isCustomAoiSelected() || !this.isSirapScopedSolution()) {
      return false;
    }
    const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
    return (
      typeof sirapId === 'string' && AVAILABLE_SIRAP_REGION_IDS.includes(sirapId as SirapRegionId)
    );
  });
  protected readonly isSirapPacketOverview = computed(() => {
    const solution = this.activeSolution();
    const catalogSolution = this.findActiveCatalogSolution(solution);
    const primaryGeography = this.cachedMetricsDocument()?.primaryGeography;
    return (
      this.isSirapScopedSolution() &&
      primaryGeography?.level === 'sirap' &&
      Boolean(primaryGeography.scopeId) &&
      (!catalogSolution?.sirapId || primaryGeography.scopeId === catalogSolution.sirapId)
    );
  });
  protected readonly sirapOverviewTargetGroups = computed<SirapOverviewTargetGroup[]>(() => {
    if (!this.isSirapScopedSolution()) {
      return [];
    }
    const document = this.solutionGoalsDocument();
    const catalogSolution = this.findActiveCatalogSolution(this.activeSolution());
    if (
      !document?.regionalTargetGroups ||
      document.solutionId !== catalogSolution?.id ||
      document.targetContext.sirap?.regionId !== catalogSolution.sirapId
    ) {
      return [];
    }

    return document.regionalTargetGroups.flatMap((group) => {
      const features = group.features.flatMap((feature) => {
        const { relativeHeld, relativeTarget, relativeShortfall } = feature;
        if (
          typeof relativeHeld !== 'number' ||
          !Number.isFinite(relativeHeld) ||
          typeof relativeTarget !== 'number' ||
          !Number.isFinite(relativeTarget) ||
          typeof relativeShortfall !== 'number' ||
          !Number.isFinite(relativeShortfall) ||
          typeof feature.met !== 'boolean'
        ) {
          return [];
        }
        return [
          {
            id: feature.featureId,
            label: this.sirapTargetFeatureLabel(feature.featureId, feature.featureName),
            achievedPercent: relativeHeld * 100,
            achievedAreaKm2: this.sirapAchievedAreaKm2(feature.absoluteHeldKm2),
            targetPercent: relativeTarget * 100,
            shortfallPercent: relativeShortfall * 100,
            met: feature.met,
          },
        ];
      });
      return features.length
        ? [
            {
              id: group.id,
              label: this.localizedText(`analysis.overview.goalsWidget.sirap.targets.${group.id}`),
              targetPercent: group.targetPercent,
              targetMode: group.targetMode,
              features,
            },
          ]
        : [];
    });
  });
  protected readonly sirapTargetSummary = computed(() => {
    const features = this.sirapOverviewTargetGroups().flatMap((group) => group.features);
    const met = features.filter((feature) => feature.met).length;
    return { met, total: features.length, notMet: features.length - met };
  });
  /** The one target every SIRAP group shares, shown once by the summary; null when groups differ. */
  protected readonly sirapSharedTargetPercent = computed<number | null>(() => {
    const targets = new Set(this.sirapOverviewTargetGroups().map((group) => group.targetPercent));
    return targets.size === 1 ? [...targets][0] : null;
  });
  protected readonly sirapOverviewEcosystemMetrics = computed<SirapOverviewMetricEntry[]>(() =>
    this.buildSirapOverviewMetricEntries([
      ['iavh-total', 'ecosystem_coverage', 'analysis.overview.goalsWidget.sirap.ecosystems.iavh'],
    ]),
  );
  /** SIRAP goal summaries load only from an explicit regional release URL. */
  private readonly goalsDocumentSolutionId = computed<string | null>(() => {
    if (!FEATURE_FLAGS.marineScenarios && this.isMarineSolution()) {
      return null;
    }
    const solutionId = this.activeSolutionId();
    const catalogSolution = this.findActiveCatalogSolution(this.activeSolution());
    if (!solutionId || !catalogSolution) {
      return solutionId;
    }
    if (!this.isSirapScopedSolution()) {
      return solutionId;
    }
    return typeof catalogSolution.precomputedMetricUrls?.goals === 'string' ? solutionId : null;
  });
  protected readonly overviewGoalsDomains = computed<OverviewGoalsDomainEntry[]>(() =>
    this.buildOverviewGoalsDomains(),
  );
  private readonly overviewSpeciesGoalsRequest = computed<{
    solutionId: string;
    geographyLevel: GeographyLevel;
    scopeId: string;
  } | null>(() => {
    const solutionId = this.resolveMetricsSolutionId(this.activeSolution());
    if (!solutionId || this.isMarineSolution() || !this.solutionGoalsDocument()) {
      return null;
    }
    if (this.isSirapScopedSolution()) {
      const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
      if (!sirapId) {
        return null;
      }
      return { solutionId, geographyLevel: 'siraps', scopeId: sirapId };
    }
    return { solutionId, geographyLevel: 'national', scopeId: 'colombia' };
  });
  private readonly aoiSpeciesGoalsRequest = computed<{
    solutionId: string;
    geographyLevel: GeographyLevel;
    scopeId: string;
  } | null>(() => {
    const aoi = this.selectedAoi();
    const solutionId = this.resolveMetricsSolutionId(this.activeSolution());
    if (
      !aoi ||
      aoi.type === 'custom' ||
      !solutionId ||
      this.isMarineSolution() ||
      this.isOverviewLoading() ||
      (!this.cachedMetricsDocument() && !this.overviewLoadFailed()) ||
      !this.hasSpeciesGoalsArtifacts(aoi)
    ) {
      return null;
    }
    const context = this.resolveSelectedAoiSpeciesGoalsContext(aoi);
    if (!context) {
      return null;
    }
    const compactMetrics = this.resolveAoiMetrics(this.cachedMetricsDocument(), aoi);
    const needsBackfill = SPECIES_GOALS_TAXA_IDS.some((taxonId) =>
      needsSpeciesGoalsRichnessBackfill(
        compactMetrics.find(
          (metric) => metric.metricId === SPECIES_RICHNESS_METRIC_BY_TAXON[taxonId],
        ),
      ),
    );
    return needsBackfill ? { solutionId, ...context } : null;
  });
  protected readonly overviewGoalsTaxa = computed<OverviewGoalsTaxaEntry[]>(() =>
    this.buildOverviewGoalsTaxa(),
  );
  private readonly strategicOutcomeRows = computed<StrategicEcosystemOutcomeRow[]>(() =>
    strategicOutcomeRowsForSolution(
      this.strategicOutcomesDocument(),
      this.resolveMetricsSolutionId(this.activeSolution()),
    ),
  );
  protected readonly speciesReferenceSummary = computed<SpeciesReferenceSummary | null>(() => {
    const metric = this.findOverviewMetric('species_groups_protected');
    return metric ? readSpeciesReferenceSummary(metric) : null;
  });
  protected readonly speciesReferenceGroups = computed<SpeciesReferenceGroupSummary[]>(
    () => this.speciesReferenceSummary()?.groups ?? [],
  );
  protected readonly goalsModalOpen = signal(false);
  private readonly goalsModalScope = signal<GoalsModalScope>('solution-overview');
  protected readonly goalsModalDomainId = signal<string | null>(null);
  protected readonly goalsModalSearchQuery = signal('');
  protected readonly goalsModalSort = signal<SpeciesCoverageSortState>({
    ...DEFAULT_SPECIES_COVERAGE_SORT,
  });
  protected readonly goalsModalSortSelectValue = computed(() =>
    speciesCoverageSortSelectValue(this.goalsModalSort()),
  );
  protected readonly goalsModalSortGeneratedOption = computed(() => {
    const value = this.goalsModalSortSelectValue();
    if (value === 'coverage-desc' || value === 'coverage-asc' || value === 'name') {
      return null;
    }
    return {
      value,
      label: this.goalsModalSortOptionLabel(this.goalsModalSort()),
    };
  });
  protected readonly goalsModalSortLiveMessage = computed(() =>
    this.goalsModalSortStatusMessage(this.goalsModalSort()),
  );
  protected readonly goalsModalFilterId = signal<GoalsModalFilterId>('all');
  protected readonly goalsModalTaxonGroup = signal('all');
  protected readonly goalsModalEcosystemBreakdownId = signal<MecBreakdownId>('iavh');
  protected readonly goalsModalEcosystemMecDocument = signal<MecCompactDocument | null>(null);
  protected readonly goalsModalMesaEcosystemDocument =
    signal<MesaEcosystemCoverageCompactDocument | null>(null);
  protected readonly goalsModalEcosystemNationalAreas = signal<ReadonlyMap<string, number> | null>(
    null,
  );
  protected readonly goalsModalEcosystemMecLoading = signal(false);
  protected readonly goalsModalEcosystemMecLoadFailed = signal(false);
  protected readonly goalsModalSpeciesRows = signal<GoalsModalRow[]>([]);
  protected readonly goalsModalSpeciesLoading = signal(false);
  protected readonly goalsModalSpeciesLoadFailed = signal(false);
  protected readonly goalsModalContentReady = signal(false);
  protected readonly goalsModalVirtualRowSize = GOALS_MODAL_VIRTUAL_ROW_SIZE_PX;
  protected readonly goalsModalVirtualMinBuffer = GOALS_MODAL_VIRTUAL_MIN_BUFFER_PX;
  protected readonly goalsModalVirtualMaxBuffer = GOALS_MODAL_VIRTUAL_MAX_BUFFER_PX;
  protected readonly mecModalVirtualRowSize = MEC_MODAL_VIRTUAL_ROW_SIZE_PX;
  protected readonly mecModalVirtualMinBuffer = MEC_MODAL_VIRTUAL_MIN_BUFFER_PX;
  protected readonly mecModalVirtualMaxBuffer = MEC_MODAL_VIRTUAL_MAX_BUFFER_PX;
  protected readonly goalsModalCoverageMetrics = computed(() =>
    this.isSirapScopedSolution()
      ? SIRAP_GOALS_MODAL_COVERAGE_METRICS
      : GOALS_MODAL_COVERAGE_METRICS,
  );
  protected readonly goalsModalNationalCoverageMetrics = GOALS_MODAL_NATIONAL_COVERAGE_METRICS;
  protected readonly expandedMecColumnHeadings = EXPANDED_MEC_COLUMN_HEADINGS;
  protected readonly compactMecColumnHeadings = COMPACT_MEC_COLUMN_HEADINGS;
  private goalsModalEcosystemMecLoadKey: string | null = null;
  private goalsModalSpeciesRequestId = 0;
  protected readonly goalsModalDomain = computed<OverviewGoalsDomainEntry | null>(() => {
    const domainId = this.goalsModalDomainId();
    if (!domainId) {
      return null;
    }
    return (
      this.overviewGoalsDomains().find((domain) => domain.id === domainId) ??
      this.fallbackGoalsModalDomain(domainId)
    );
  });
  protected readonly isNationalGoalsModal = computed(
    () => this.goalsModalScope() === 'solution-overview' && !this.isSirapScopedSolution(),
  );
  protected readonly isSirapPrimaryGoalsModal = computed(
    () => this.isSirapScopedSolution() && this.goalsModalScope() === 'solution-overview',
  );
  protected readonly goalsModalEcosystemBreakdown = computed<MecBreakdownConfig>(
    () =>
      this.mecBreakdowns.find((item) => item.id === this.goalsModalEcosystemBreakdownId()) ??
      this.mecBreakdowns[4],
  );
  private readonly goalsModalEcosystemRowsByView = computed<
    ReadonlyMap<MecViewId, MecCoverageRow[]>
  >(() => {
    const document = this.goalsModalEcosystemMecDocument();
    if (!document) {
      return new Map<MecViewId, MecCoverageRow[]>();
    }
    const nationalScopeIndex = document.scopeCatalog.findIndex(([scopeId]) =>
      ['national', 'colombia'].includes(scopeId.toLocaleLowerCase()),
    );
    const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
    const scopeIndex =
      this.isSirapPrimaryGoalsModal() && sirapId
        ? (resolveSirapMecScopeIndex(document, sirapId) ?? 0)
        : nationalScopeIndex >= 0
          ? nationalScopeIndex
          : 0;
    const rowsByView = buildMecCoverageRowsByView(
      document,
      scopeIndex,
      null,
      this.isSirapPrimaryGoalsModal() ? 'sirap' : 'national',
      this.resolveGoalsModalNationalAreas(),
    );
    const regionalRows = buildRegionalPlanningCellRows(
      rowsByView.get('biomeRegion') ?? [],
      [...this.goalsModalMesaEcosystemRows().values()],
      this.goalsModalMesaEcosystemDocument()?.planningCellAreaKm2,
      this.resolveGoalsModalNationalAreas() ?? new Map(),
    );
    return regionalRows ? new Map(rowsByView).set('biomeRegion', regionalRows) : rowsByView;
  });
  private readonly goalsModalSourceRows = computed<GoalsModalRow[]>(() => {
    const domain = this.goalsModalDomain();
    const document = this.solutionGoalsDocument();
    if (!domain || !document) {
      return [];
    }

    if (domain.featureType === 'ecosystems') {
      const mecRows = this.goalsModalEcosystemRowsByView().get(
        this.goalsModalEcosystemBreakdown().view,
      );
      if (
        domain.targeted &&
        this.goalsModalEcosystemBreakdownId() === 'iavh' &&
        document.features.ecosystems.length > 0
      ) {
        return this.mergeGoalsModalEcosystemCoverage(document.features.ecosystems, mecRows);
      }
      if (mecRows) {
        const relativeTarget = this.getGoalsModalEcosystemRelativeTarget();
        const rows = mecRows.map((row) => this.toGoalsModalEcosystemRow(row, relativeTarget));
        return this.goalsModalEcosystemBreakdownId() === 'iavh'
          ? this.appendOffPlanningGridGoalRows(this.applyMesaRelativeHeldToGoalRows(rows), mecRows)
          : rows;
      }
    }
    if (domain.featureType === 'strategicEcosystems') {
      const target = domain.targeted
        ? this.singleRelativeTarget(
            document.targetContext.relativeTargetsByType['strategicEcosystems'],
          )
        : null;
      return this.strategicOutcomeRows().map((row) => this.toStrategicOutcomeModalRow(row, target));
    }
    if (domain.featureType === 'species') {
      return this.goalsModalSpeciesRows();
    }

    return document.features[domain.featureType].map((feature) => this.toGoalsModalRow(feature));
  });
  protected readonly goalsModalSummary = computed<GoalsModalSummary | null>(() => {
    const domain = this.goalsModalDomain();
    if (!domain) {
      return null;
    }
    if (domain.featureType === 'ecosystems' && !domain.targeted) {
      return this.summarizeGoalsModalCoverage(this.goalsModalSourceRows(), false);
    }
    if (
      domain.featureType === 'species' &&
      !(this.isNationalGoalsModal() && domain.targeted) &&
      this.goalsModalSpeciesRows().length > 0
    ) {
      const rows = this.goalsModalSpeciesRows();
      const denominatorRows = domain.targeted
        ? rows.filter((row) => row.relativeTarget !== null)
        : rows;
      const metCount = denominatorRows.filter((row) => row.met === true).length;
      return {
        metCount,
        totalCount: denominatorRows.length,
        pctMet:
          domain.targeted && denominatorRows.length > 0
            ? (metCount / denominatorRows.length) * 100
            : null,
        reached17Count: rows.filter((row) => row.reached17).length,
        reached30Count: rows.filter((row) => row.reached30).length,
      };
    }
    // Classification browsing must not change the target-progress denominator.
    return domain;
  });
  protected readonly goalsModalRows = computed<GoalsModalRow[]>(() => {
    const query = this.goalsModalSearchQuery().trim().toLocaleLowerCase(this.appLocale.locale());
    const filter = this.goalsModalFilterId();
    const taxonGroup = this.goalsModalTaxonGroup();
    const rows = this.goalsModalSourceRows()
      .filter(
        (row) =>
          !query ||
          [row.name, row.secondaryLabel]
            .filter(Boolean)
            .some((value) => value!.toLocaleLowerCase(this.appLocale.locale()).includes(query)),
      )
      .filter((row) => taxonGroup === 'all' || row.taxonGroup === taxonGroup)
      .filter((row) => {
        switch (filter) {
          case 'met':
            return row.met === true;
          case 'not-met':
            return row.met === false;
          case 'reached17':
            return row.reached17;
          case 'below17':
            return !row.reached17;
          case 'reached30':
            return row.reached30;
          case 'below30':
            return !row.reached30;
          default:
            return true;
        }
      });

    return this.sortGoalsModalRows(rows);
  });
  protected readonly goalsModalRowsDataSource = computed(
    () => new ArrayDataSource(this.goalsModalRows()),
  );
  protected goalsModalAriaSort(
    columnId: SpeciesCoverageSortColumnId,
  ): 'ascending' | 'descending' | 'none' {
    return speciesCoverageSortAria(this.goalsModalSort(), columnId);
  }
  protected goalsModalSortIndicator(
    columnId: SpeciesCoverageSortColumnId,
  ): 'asc' | 'desc' | 'none' {
    return speciesCoverageSortIndicator(this.goalsModalSort(), columnId);
  }
  protected goalsModalSortByLabel(columnId: SpeciesCoverageSortColumnId): string {
    return this.translate.instant('analysis.overview.goalsWidget.modal.sortByColumn', {
      column: this.goalsModalSortColumnLabel(columnId),
    });
  }
  protected speciesHeaderSortColumn(headingId: string): SpeciesCoverageSortColumnId {
    return speciesCoverageSortColumnFromHeading(headingId) ?? 'relativeHeld';
  }
  protected readonly goalsModalTaxonGroups = computed<string[]>(() => {
    if (this.goalsModalDomain()?.featureType !== 'species') {
      return [];
    }

    return Array.from(
      new Set(
        this.goalsModalSourceRows()
          .map((row) => row.taxonGroup)
          .filter((group): group is string => Boolean(group)),
      ),
    ).sort((a, b) =>
      this.localizedTaxonGroupLabel(a).localeCompare(
        this.localizedTaxonGroupLabel(b),
        this.appLocale.locale(),
      ),
    );
  });
  protected readonly overviewSectionExpanded = signal<Record<OverviewMetricSection, boolean>>({
    gains: true,
    ecosystemServices: true,
    costs: true,
  });

  protected readonly aoiMetrics = computed(() => {
    const aoi = this.selectedAoi();
    if (!aoi) {
      return [];
    }
    if (aoi.type === 'custom' && this.customAoiGeometry()) {
      return this.customAoiMetrics();
    }

    return backfillAoiSpeciesRichnessMetrics(
      this.resolveAoiMetrics(this.cachedMetricsDocument(), aoi),
      this.aoiSpeciesGoalsRecords(),
    );
  });
  protected readonly aoiMetricsById = computed<Map<string, MetricValue>>(
    () => new Map(this.aoiMetrics().map((metric) => [metric.metricId, metric] as const)),
  );
  protected readonly isSirapAoiSelected = computed(() => this.selectedAoi()?.type === 'sirap');
  protected readonly isCustomAoiSelected = computed(
    () => this.selectedAoi()?.type === 'custom' && this.customAoiGeometry() !== null,
  );
  protected readonly isMarineSolution = computed(() => {
    const solution = this.activeSolution();
    return (
      this.findActiveCatalogSolution(solution)?.domain === 'marine' ||
      solution?.metadata?.['domain'] === 'marine'
    );
  });
  protected readonly activeSolutionId = computed(() =>
    this.resolveMetricsSolutionId(this.activeSolution()),
  );
  protected readonly knownAoiCoverageMetricsV2 = computed(() => {
    const aoi = this.selectedAoi();
    const solutionId = this.activeSolutionId();
    return (
      Boolean(aoi && aoi.type !== 'custom' && solutionId) &&
      this.solutionCatalog.getById(solutionId!)?.capabilities?.aoiCoverageMetrics === 'v2'
    );
  });
  protected readonly goalsModalUsesExpandedCoverageLayout = computed(
    () =>
      this.knownAoiCoverageMetricsV2() ||
      this.isSirapPrimaryGoalsModal() ||
      this.usesGoalsModalCustomCoverage(),
  );
  protected readonly goalsModalSpeciesGridTemplate = computed(() =>
    this.buildGoalsModalGridTemplate('species'),
  );
  protected readonly goalsModalEcosystemGridTemplate = computed(() =>
    this.buildGoalsModalGridTemplate('ecosystems'),
  );
  protected readonly customAoiSpeciesSolutionId = computed(() =>
    this.isMarineSolution() ? null : this.activeSolutionId(),
  );
  protected readonly customAoiSpeciesScopeId = computed(() => {
    if (!this.supportsSirapCustomAoiMetrics()) {
      return null;
    }
    const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
    return typeof sirapId === 'string' ? sirapId : null;
  });
  protected readonly customAoiSpeciesModalOpen = signal(false);
  protected readonly canOpenCustomAoiSpeciesInventory = computed(
    () =>
      this.selectedAoi()?.type === 'custom' &&
      this.customAoiGeometry() !== null &&
      this.customAoiSpeciesSolutionId() !== null,
  );
  protected readonly customAoiSpeciesInventoryUnavailableKey = computed(() => {
    if (this.isMarineSolution()) {
      return 'analysis.aoi.customProfile.species.inventoryUnavailableMarine';
    }
    if (!this.customAoiGeometry()) {
      return 'analysis.aoi.customProfile.species.inventoryUnavailableGeometry';
    }
    if (!this.activeSolutionId()) {
      return 'analysis.aoi.customProfile.species.inventoryUnavailableSolution';
    }
    return null;
  });
  protected readonly showAoiSpeciesInventory = computed(() => {
    const solution = this.activeSolution();
    const aoi = this.selectedAoi();
    const domain =
      this.findActiveCatalogSolution(solution)?.domain ?? solution?.metadata?.['domain'];
    if (!aoi) {
      return false;
    }
    if (aoi.type === 'custom') {
      return this.customAoiAreaProfileEnabled;
    }
    return domain === 'land' && this.hasSpeciesGoalsArtifacts(aoi);
  });
  protected readonly sirapAggregateEcosystemMetrics = computed(() =>
    [
      ['iavh', 'ecosystem_coverage', 'analysis.aoi.sirapAggregate.iavh'],
      ['paramo', 'ecosystem_coverage_paramo', 'analysis.aoi.sirapAggregate.paramo'],
      ['dry-forest', 'ecosystem_coverage_dry_forest', 'analysis.aoi.sirapAggregate.dryForest'],
      ['wetlands', 'ecosystem_coverage_wetlands', 'analysis.aoi.sirapAggregate.wetlands'],
    ].map(([id, metricId, labelKey]) => ({
      id,
      labelKey,
      metric: this.aoiMetricsById().get(metricId),
    })),
  );
  protected readonly hasSirapAggregateEcosystemMetrics = computed(() =>
    this.sirapAggregateEcosystemMetrics().some((entry) => entry.metric !== undefined),
  );

  protected readonly comparisonMetrics = computed(() => {
    const baselineMetrics = this.resolveComparisonSourceMetrics(
      this.cachedMetricsDocument(),
      this.activeSolution(),
    );
    const candidateMetrics = this.resolveComparisonSourceMetrics(
      this.comparisonCandidateMetricsDocument(),
      this.comparisonSolution(),
    );
    if (baselineMetrics.length === 0 || candidateMetrics.length === 0) {
      return [];
    }

    return this.buildMetricComparisons(baselineMetrics, candidateMetrics);
  });
  protected readonly fillDummyAoiMetrics = this.appState.fillDummyAoiMetrics$;
  protected readonly chartPaletteId = this.appState.chartPaletteId$;
  protected readonly chartPalette = computed(() => CHART_PALETTES[this.chartPaletteId()]);
  protected readonly aoiEcosystemLegend = computed(() =>
    AOI_ECOSYSTEM_SEGMENTS.map((segment, index) => ({
      ...segment,
      label: this.getAoiEcosystemLabel(segment.id, segment.label),
      color: this.chartPalette().colors[index],
    })),
  );
  protected readonly aoiSectionExpanded = signal<Record<AoiSectionId, boolean>>({
    general: true,
    bio: true,
    ecosystems: true,
    strategic: false,
    carbon: false,
    land: false,
    cultural: false,
    marine: true,
  });
  protected readonly strategicEcosystemBars = STRATEGIC_ECOSYSTEM_BARS;
  protected readonly mecBreakdowns = MEC_BREAKDOWNS;
  protected readonly selectedMecBreakdownId = signal<MecBreakdownId>('broad');
  protected readonly selectedMecBreakdown = computed<MecBreakdownConfig>(
    () =>
      this.mecBreakdowns.find((item) => item.id === this.selectedMecBreakdownId()) ??
      this.mecBreakdowns[0],
  );
  protected readonly mecModalOpen = signal(false);
  protected readonly mecModalBreakdownId = signal<MecBreakdownId>('broad');
  protected readonly mecSearchQuery = signal('');
  protected readonly mecSortId = signal<MecSortId>('coverage');
  protected readonly ecosystemClassificationSummary = signal<EcosystemClassificationSummary | null>(
    null,
  );
  private readonly nationalMecAreaKm2ByClass = computed<ReadonlyMap<string, number>>(() => {
    const areas = new Map<string, number>();
    this.ecosystemClassificationSummary()?.classifications.forEach((section) => {
      section.values.forEach((value) => {
        if (Number.isFinite(value.areaSquareKilometers) && value.areaSquareKilometers > 0) {
          areas.set(
            mecAreaReferenceKey(section.view as MecViewId, value.label),
            value.areaSquareKilometers,
          );
        }
      });
    });
    return areas;
  });
  protected readonly ecosystemClassificationSummaryLoading = signal(false);
  protected readonly ecosystemClassificationSummaryError = signal(false);
  protected readonly mecPanelState = signal<MecPanelState>({
    status: 'unavailable',
    reason: 'no-selection',
  });
  private readonly knownAoiMesaEcosystemDocument =
    signal<MesaEcosystemCoverageCompactDocument | null>(null);
  /** The active region's own Mesa document, for "SIRAP extent" in a boundary's IAvH rows. */
  private readonly knownAoiMesaRegionDocument = signal<MesaEcosystemCoverageCompactDocument | null>(
    null,
  );
  private readonly mecCoverageRowsByView = computed<ReadonlyMap<MecViewId, MecCoverageRow[]>>(
    () => {
      const state = this.mecPanelState();
      if (state.status === 'loaded') {
        const sirapScoped = this.isSirapScopedSolution();
        const rowsByView = buildMecCoverageRowsByView(
          state.document,
          state.scopeIndex,
          state.nationalDocument,
          sirapScoped ? 'sirap' : 'national',
          sirapScoped ? this.nationalMecAreaKm2ByClass() : null,
          state.referenceScopeIndex,
        );
        return this.applyMesaRelativeHeldToIavhView(
          rowsByView,
          this.knownAoiMesaEcosystemDocument(),
          this.selectedAoi(),
        );
      }
      return state.status === 'custom'
        ? state.data.rowsByView
        : new Map<MecViewId, MecCoverageRow[]>();
    },
  );
  protected readonly mecScopeSummary = computed(() => {
    const state = this.mecPanelState();
    if (state.status === 'loaded') {
      return resolveMecScopeSummary(state.document, state.scopeIndex);
    }
    return state.status === 'custom' ? state.data.scopeSummary : null;
  });
  protected readonly mecPreviewItems = computed<MecPreviewItem[]>(() => {
    const config = this.selectedMecBreakdown();
    if (this.hasMecDataFor(config)) {
      const state = this.mecPanelState();
      if (state.status === 'custom') {
        return (state.data.previewByView.get(config.view as MecViewId) ?? []).map(
          (item, index) => ({
            ...item,
            ...(this.chartPalette().colors[index]
              ? { color: this.chartPalette().colors[index] }
              : {}),
          }),
        );
      }
      if (state.status !== 'loaded') {
        return [];
      }
      return buildMecPreviewItems(
        state.document,
        state.scopeIndex,
        this.getRealMecCoverageRows(config),
        this.resolveMecCandidateAreaKm2(),
        this.chartPalette().colors,
      );
    }
    return this.canUseMecDummyData() ? [...config.dummyItems] : [];
  });
  protected readonly mecDonutGradient = computed(() => {
    const items = this.mecPreviewItems();
    if (items.length === 0 || items.every((item) => item.percent === null)) {
      return '#e2e8f0';
    }

    let start = 0;
    const slices = items.map((item) => {
      const percent = Math.max(0, Math.min(100 - start, item.percent ?? 0));
      const end = start + percent;
      const slice = `${item.color ?? '#94a3b8'} ${start}% ${end}%`;
      start = end;
      return slice;
    });
    if (start < 100) {
      slices.push(`#e2e8f0 ${start}% 100%`);
    }
    return `conic-gradient(${slices.join(', ')})`;
  });
  protected readonly mecModalBreakdown = computed<MecBreakdownConfig>(
    () =>
      this.mecBreakdowns.find((item) => item.id === this.mecModalBreakdownId()) ??
      this.mecBreakdowns[0],
  );
  protected readonly iavhConsideredInRun = computed(() => {
    const scenario = this.findActiveCatalogSolution(this.activeSolution());
    return !this.isSirapScopedSolution() && scenario?.finderInputs && scenario.inputLayerIds
      ? getSolutionTargetTypes(scenario, { inferFromName: true }).has('ecosystems')
      : false;
  });
  protected readonly mecCoverageRows = computed<MecCoverageRow[]>(() => {
    const config = this.mecModalBreakdown();
    const rows = this.hasMecDataFor(config)
      ? this.getRealMecCoverageRows(config)
      : this.canUseMecDummyData()
        ? buildDummyCoverageRows(
            this.getClassificationLabels(config),
            this.resolveMecCandidateAreaKm2() ?? 230,
          )
        : this.getClassificationLabels(config).map((label, index) => ({
            id: `${index}-unavailable`,
            label,
            ecosystemAreaKm2: null,
            preExistingCoverageKm2: null,
            newPrioritizrCoverageKm2: null,
            preExistingPercent: null,
            newPrioritizrPercent: null,
          }));
    const query = this.mecSearchQuery().trim().toLocaleLowerCase(this.appLocale.locale());
    const filtered = query
      ? rows.filter((row) => row.label.toLocaleLowerCase(this.appLocale.locale()).includes(query))
      : rows;
    return [...filtered].sort((a, b) => this.compareMecCoverageRows(a, b));
  });
  protected readonly mecModalUsesVirtualScroll = computed(
    () => this.mecCoverageRows().length > MEC_MODAL_VIRTUAL_SCROLL_THRESHOLD,
  );
  private readonly aoiBiodiversityMetricIds: Record<string, string> = {
    mammals: 'species_richness_mammals',
    birds: 'species_richness_birds',
    amphibians: 'species_richness_amphibians',
    reptiles: 'species_richness_reptiles',
    plants: 'species_richness_plants',
  };

  protected readonly aoiBiodiversityBars = computed<AoiBiodiversityBar[]>(() => {
    const metricsById = this.aoiMetricsById();
    const hasCachedSpecies = this.aoiBiodiversityBaseCounts.some((item) =>
      isDisplayableMetricValue(metricsById.get(this.aoiBiodiversityMetricIds[item.id])),
    );

    if (hasCachedSpecies) {
      return this.aoiBiodiversityBaseCounts.map((item) => ({
        id: item.id,
        label: this.localizedText(item.labelKey),
        count: displayableMetricValue(metricsById.get(this.aoiBiodiversityMetricIds[item.id])),
      }));
    }

    if (this.isCustomAoiSelected()) {
      return this.aoiBiodiversityBaseCounts.map((item) => ({
        id: item.id,
        label: this.localizedText(item.labelKey),
        count: null,
      }));
    }

    if (this.fillDummyAoiMetrics()) {
      const selectedAoi = this.selectedAoi();
      const scale = selectedAoi ? this.getAoiBiodiversityScale(selectedAoi.id) : 1;
      return this.aoiBiodiversityBaseCounts.map((item) => ({
        id: item.id,
        label: this.localizedText(item.labelKey),
        count: Math.max(0, Math.round(item.count * scale)),
      }));
    }

    return this.aoiBiodiversityBaseCounts.map((item) => ({
      id: item.id,
      label: this.localizedText(item.labelKey),
      count: null,
    }));
  });
  protected readonly hasResolvedCustomAoiBiodiversityBars = computed(() =>
    this.aoiBiodiversityBars().some((entry) => entry.count !== null),
  );
  protected readonly aoiSpeciesPartialNote = computed<string>(() => {
    const metricsById = this.aoiMetricsById();
    const displayedMetric = this.aoiBiodiversityBaseCounts
      .map((item) => metricsById.get(this.aoiBiodiversityMetricIds[item.id]))
      .find((metric) => isDisplayableMetricValue(metric));
    return this.metricPartialNote(displayedMetric);
  });
  protected readonly aoiBiodiversityMaxCount = computed<number>(() =>
    this.aoiBiodiversityBars().reduce((maxValue, item) => {
      if (item.count === null) {
        return maxValue;
      }
      return Math.max(maxValue, item.count);
    }, 0),
  );
  protected readonly hasLiveAoiLandUseBreakdown = computed(() =>
    this.aoiLandUseBaseBars.some((bar) =>
      isDisplayableMetricValue(this.aoiMetricsById().get(bar.metricId)),
    ),
  );
  protected readonly hasCompactAoiLandUseOfAoiBreakdown = computed(() =>
    this.aoiLandUseBaseBars.some((bar) =>
      isDisplayableMetricValue(this.aoiMetricsById().get(bar.ofAoiMetricId)),
    ),
  );
  /** land_use_*_pct: scenario ∩ AOI mix. Compact for known AOIs, live for custom polygons. */
  protected readonly aoiLandUseScenarioBars = computed<AoiLandUseBar[]>(() => {
    if (this.hasLiveAoiLandUseBreakdown()) {
      return this.buildAoiLandUseBars('live');
    }
    if (this.fillDummyAoiMetrics() && !this.isCustomAoiSelected()) {
      return this.buildAoiLandUseBars('dummy');
    }
    return [];
  });
  /**
   * Whole-AOI mix: compact land_use_*_pct_of_aoi for known admin/SIRAP,
   * live of_aoi (falling back to live land_use_*_pct) for custom polygons.
   */
  protected readonly aoiLandUseAoiBars = computed<AoiLandUseBar[]>(() => {
    if (this.isCustomAoiSelected() && this.hasCompactAoiLandUseOfAoiBreakdown()) {
      return this.buildAoiLandUseBars('live', this.aoiMetricsById(), 'ofAoi');
    }
    if (this.isCustomAoiSelected() && this.hasLiveAoiLandUseBreakdown()) {
      return this.buildAoiLandUseBars('live');
    }
    if (!this.isCustomAoiSelected() && this.hasCompactAoiLandUseOfAoiBreakdown()) {
      return this.buildAoiLandUseBars('live', this.aoiMetricsById(), 'ofAoi');
    }
    return [];
  });
  protected readonly aoiHeroPriorityBarColor = computed(() =>
    this.getPaletteColorBySlot(this.getGreenPaletteSlot()),
  );

  protected readonly comparisonSectionExpanded = signal<Record<ComparisonSectionId, boolean>>({
    general: true,
    ecosystems: true,
    protection: false,
  });
  protected readonly spatialOverlapEntries = computed<SpatialOverlapDisplayEntry[]>(() =>
    this.buildSpatialOverlapEntries(),
  );
  protected readonly comparisonSections = computed<ComparisonMetricSection[]>(() =>
    this.buildComparisonSections(),
  );
  protected readonly comparisonVisualizationOptions: ComparisonVisualizationOption[] = [
    {
      id: 'threeColorOverlay',
      labelKey: 'analysis.comparison.visualizationModes.threeColorOverlay.label',
      descriptionKey: 'analysis.comparison.visualizationModes.threeColorOverlay.description',
    },
    {
      id: 'swipe',
      labelKey: 'analysis.comparison.visualizationModes.swipe.label',
      descriptionKey: 'analysis.comparison.visualizationModes.swipe.description',
    },
  ];

  constructor() {
    // A failed upload's message is stale once the user draws instead (from the card or the map button).
    effect(() => {
      if (this.customAoiDrawStatus() === 'drawing') {
        this.customAoiUploadErrorKey.set(null);
      }
    });

    effect(() => {
      if (!this.customAoiSpeciesInventoryRequested()) {
        return;
      }
      const inventory = this.customAoiSpeciesInventory();
      if (inventory) {
        inventory.open();
        this.customAoiSpeciesInventoryRequested.set(false);
      }
    });

    // The MEC list can be created before its dialog is shown. It then records a height of 0, draws too few
    // rows and leaves blank space while scrolling, so it re-measures whenever its real size changes.
    effect((onCleanup) => {
      const viewport = this.mecModalViewport();
      if (!viewport || typeof ResizeObserver === 'undefined') {
        return;
      }
      const observer = new ResizeObserver(() => viewport.checkViewportSize());
      observer.observe(viewport.elementRef.nativeElement);
      onCleanup(() => observer.disconnect());
    });

    this.destroyRef.onDestroy(() => {
      this.stopCustomAoiSpeciesLoadingStages();
      this.cancelGoalsModalPreparation();
    });

    toObservable(this.selectedAoi)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((aoi) => {
        if (!aoi || aoi.type !== 'custom') {
          this.tearDownAoiCoverageModals();
        }
      });

    toObservable(this.activeSolution)
      .pipe(
        map((solution) => this.resolveLoadableMetricsSolutionId(solution)),
        distinctUntilChanged(),
        switchMap((solutionId) => {
          if (!solutionId) {
            this.overviewSections.set([]);
            this.cachedMetricsDocument.set(null);
            this.isOverviewLoading.set(false);
            this.overviewLoadFailed.set(false);
            return of<CachedSolutionMetricsDocument | null>(null);
          }

          this.isOverviewLoading.set(true);
          this.overviewLoadFailed.set(false);

          return this.api.getSolutionMetrics(solutionId).pipe(
            catchError(() => {
              this.overviewLoadFailed.set(true);
              return of<CachedSolutionMetricsDocument | null>(null);
            }),
            finalize(() => this.isOverviewLoading.set(false)),
          );
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((document) => {
        this.cachedMetricsDocument.set(document);
        this.overviewSections.set(this.buildOverviewSections(this.overviewMetrics(document)));
      });

    toObservable(this.goalsDocumentSolutionId)
      .pipe(
        distinctUntilChanged(),
        switchMap((solutionId) => {
          if (!solutionId) {
            this.solutionGoalsDocument.set(null);
            this.isGoalsLoading.set(false);
            this.goalsLoadFailed.set(false);
            return of<SolutionGoalsDocument | null>(null);
          }

          this.isGoalsLoading.set(true);
          this.goalsLoadFailed.set(false);

          return this.solutionGoals.loadGoals(solutionId).pipe(
            catchError(() => {
              this.goalsLoadFailed.set(true);
              return of<SolutionGoalsDocument | null>(null);
            }),
            finalize(() => this.isGoalsLoading.set(false)),
          );
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((document) => {
        this.solutionGoalsDocument.set(document);
      });

    toObservable(this.overviewSpeciesGoalsRequest)
      .pipe(
        distinctUntilChanged(
          (previous, current) =>
            previous?.solutionId === current?.solutionId &&
            previous?.geographyLevel === current?.geographyLevel &&
            previous?.scopeId === current?.scopeId,
        ),
        switchMap((request) => {
          if (!request) {
            this.overviewSpeciesGoalsRecords.set(null);
            return of<HydratedSpeciesGoalsRecord[] | null>(null);
          }
          return this.speciesGoals
            .load(request.solutionId, request.geographyLevel, request.scopeId)
            .pipe(catchError(() => of<HydratedSpeciesGoalsRecord[] | null>(null)));
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((records) => {
        this.overviewSpeciesGoalsRecords.set(records);
      });

    toObservable(this.aoiSpeciesGoalsRequest)
      .pipe(
        distinctUntilChanged(
          (previous, current) =>
            previous?.solutionId === current?.solutionId &&
            previous?.geographyLevel === current?.geographyLevel &&
            previous?.scopeId === current?.scopeId,
        ),
        switchMap((request) => {
          if (!request) {
            this.aoiSpeciesGoalsRecords.set(null);
            return of<HydratedSpeciesGoalsRecord[] | null>(null);
          }
          return this.speciesGoals
            .load(request.solutionId, request.geographyLevel, request.scopeId)
            .pipe(catchError(() => of<HydratedSpeciesGoalsRecord[] | null>(null)));
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((records) => {
        this.aoiSpeciesGoalsRecords.set(records);
      });

    toObservable(this.activeSolution)
      .pipe(
        map((solution) => this.resolveLoadableMetricsSolutionId(solution)),
        distinctUntilChanged(),
        switchMap((solutionId) => {
          if (!solutionId) {
            return of<StrategicEcosystemOutcomesDocument | null>(null);
          }
          return this.strategicOutcomes.loadForSolution(solutionId);
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((document) => {
        this.strategicOutcomesDocument.set(document);
      });

    const mecRequest = computed<MecRequest>(() =>
      this.buildMecRequest(this.activeSolution(), this.selectedAoi(), this.customAoiGeometry()),
    );
    toObservable(mecRequest)
      .pipe(
        distinctUntilChanged((previous, current) => previous.key === current.key),
        switchMap((request) => {
          if (request.kind === 'unavailable') {
            return of<MecPanelState>({ status: 'unavailable', reason: request.reason });
          }

          if (request.kind === 'custom-load') {
            return concat(
              of<MecPanelState>({ status: 'loading', source: 'custom' }),
              this.api
                .getCustomAoiAreaProfile({
                  geometry: request.geometry,
                  sections: ['ecosystems'],
                  ...(request.solutionId ? { solution_id: request.solutionId } : {}),
                })
                .pipe(
                  map(
                    (response): MecPanelState => ({
                      status: 'custom',
                      data: buildCustomMecData(response, request.solutionId ?? null, {
                        allowVariableMesaRowCount: this.supportsSirapCustomAoiMetrics(),
                        nationalAreaKm2ByClass: this.supportsSirapCustomAoiMetrics()
                          ? this.nationalMecAreaKm2ByClass()
                          : null,
                      }),
                    }),
                  ),
                  catchError(() =>
                    of<MecPanelState>({
                      status: 'error',
                      error: 'http',
                      source: 'custom',
                    }),
                  ),
                ),
            );
          }

          this.knownAoiMesaEcosystemDocument.set(null);
          this.knownAoiMesaRegionDocument.set(null);
          this.loadKnownAoiMesaDocument(request);
          return concat(
            of<MecPanelState>({ status: 'loading' }),
            this.loadKnownAoiMecDocuments(request).pipe(
              map(({ selected, national }) =>
                this.toMecPanelState(selected, request.aoi, national),
              ),
              catchError(() =>
                of<MecPanelState>({
                  status: 'error',
                  error: 'http',
                }),
              ),
            ),
          );
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((state) => {
        this.mecPanelState.set(state);
        if (
          state.status === 'custom' ||
          state.status === 'unavailable' ||
          state.status === 'error'
        ) {
          this.knownAoiMesaEcosystemDocument.set(null);
        }
        if (state.status === 'custom' && state.data.mode === 'mesa-solution') {
          this.selectedMecBreakdownId.set('iavh');
          this.mecModalBreakdownId.set('iavh');
          this.mecSortId.set('coverage');
        }
      });

    toObservable(this.customAoiGeometry)
      .pipe(
        distinctUntilChanged((previous, current) =>
          this.areCustomAoiGeometriesEqual(previous, current),
        ),
        switchMap((geometry) => {
          if (!geometry || (!FEATURE_FLAGS.marineScenarios && this.isMarineSolution())) {
            this.customAoiMetricsRequestSequence += 1;
            this.tearDownAoiCoverageModals();
            this.customAoiMetrics.set([]);
            this.isCustomAoiMetricsLoading.set(false);
            this.customAoiMetricsLoadFailed.set(false);
            this.customAoiMetricsMessage.set(null);
            this.isCustomAoiSpeciesMetricsLoading.set(false);
            this.customAoiSpeciesMetricsLoadFailed.set(false);
            this.customAoiSpeciesMetricsMessage.set(null);
            this.stopCustomAoiSpeciesLoadingStages();
            return of<MetricValue[]>([]);
          }

          const requestId = ++this.customAoiMetricsRequestSequence;
          this.customAoiMetrics.set([]);
          this.isCustomAoiMetricsLoading.set(true);
          this.customAoiMetricsLoadFailed.set(false);
          this.customAoiMetricsMessage.set(null);
          this.isCustomAoiSpeciesMetricsLoading.set(false);
          this.customAoiSpeciesMetricsLoadFailed.set(false);
          this.customAoiSpeciesMetricsMessage.set(null);
          this.stopCustomAoiSpeciesLoadingStages();

          return this.loadCustomAoiMetricBatch(
            geometry,
            this.resolveCustomAoiMetricIds('fast'),
            'fast',
            requestId,
          ).pipe(
            catchError((error: unknown) => {
              this.customAoiMetricsLoadFailed.set(true);
              this.customAoiMetricsMessage.set(this.getCustomAoiErrorMessage(error));
              return of<MetricValue[]>([]);
            }),
            finalize(() => this.isCustomAoiMetricsLoading.set(false)),
            switchMap((fastMetrics) => {
              if (this.customAoiMetricsLoadFailed()) {
                return of(fastMetrics);
              }

              this.isCustomAoiSpeciesMetricsLoading.set(true);
              this.startCustomAoiSpeciesLoadingStages();
              return concat(
                of(fastMetrics),
                this.loadCustomAoiMetricBatch(
                  geometry,
                  this.resolveCustomAoiMetricIds('species'),
                  'species',
                  requestId,
                ).pipe(
                  map((speciesMetrics) => {
                    return this.mergeCustomAoiMetricValues(fastMetrics, speciesMetrics);
                  }),
                  catchError((error: unknown) => {
                    this.customAoiSpeciesMetricsLoadFailed.set(true);
                    this.customAoiSpeciesMetricsMessage.set(this.getCustomAoiErrorMessage(error));
                    return of(fastMetrics);
                  }),
                  finalize(() => {
                    this.isCustomAoiSpeciesMetricsLoading.set(false);
                    this.stopCustomAoiSpeciesLoadingStages();
                  }),
                ),
              );
            }),
          );
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((metrics) => {
        this.customAoiMetrics.set(metrics);
      });

    toObservable(this.comparisonSolution)
      .pipe(
        map((solution) => this.resolveLoadableMetricsSolutionId(solution)),
        distinctUntilChanged(),
        switchMap((solutionId) => {
          if (!solutionId) {
            return of<CachedSolutionMetricsDocument | null>(null);
          }

          return this.api
            .getSolutionMetrics(solutionId)
            .pipe(catchError(() => of<CachedSolutionMetricsDocument | null>(null)));
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((document) => {
        this.comparisonCandidateMetricsDocument.set(document);
      });

    this.loadEcosystemClassificationSummary();
  }

  /**
   * Resolve the solution id used to load cached metrics. Prefer the real
   * `metadata.solutionId` (always the manifest id) over `solution.id`, which can
   * be a mock id when the candidate is built via the dev-tools panel.
   */
  private resolveLoadableMetricsSolutionId(solution: Solution | null): string | null {
    if (!FEATURE_FLAGS.marineScenarios && this.isMarineCatalogSolution(solution)) {
      return null;
    }
    return this.resolveMetricsSolutionId(solution);
  }

  private isMarineCatalogSolution(solution: Solution | null): boolean {
    return (
      this.findActiveCatalogSolution(solution)?.domain === 'marine' ||
      solution?.metadata?.['domain'] === 'marine'
    );
  }

  private resolveMetricsSolutionId(solution: Solution | null): string | null {
    const solutionId = solution?.metadata?.['solutionId'];
    if (typeof solutionId === 'string' && solutionId.length > 0) {
      return solutionId;
    }
    return solution?.id ?? null;
  }

  protected formatMetricValue(
    metric: MetricValue,
    mode: MetricNumberFormatMode = this.metricNumberFormatMode(),
  ): string {
    return formatPresentedMetricValue(
      metric,
      this.metricFormatOptions(mode),
      this.translate.instant('analysis.common.valueUnavailable'),
    );
  }

  protected formatDelta(
    metric: MetricComparisonValue,
    mode: MetricNumberFormatMode = this.metricNumberFormatMode(),
  ): string {
    return formatMetricDelta(
      metric,
      this.metricFormatOptions(mode),
      this.translate.instant('analysis.common.deltaUnavailable'),
    );
  }

  protected getModeLabelKey(mode: RightSidebarMode): string {
    return `analysis.modes.${mode}`;
  }

  protected getStatusKey(status: MetricReadinessStatus): string {
    return `analysis.status.${status}`;
  }

  protected getTabLabelKey(tab: SidebarTab): string {
    return `analysis.modes.${tab}`;
  }

  protected isTabActive(tab: SidebarTab): boolean {
    const mode = this.rightSidebarMode();
    if (tab === 'overview') {
      return mode === 'welcome' || mode === 'overview';
    }

    return mode === tab;
  }

  /** AOI and comparison metrics depend on an active scenario. */
  protected isSidebarTabDisabled(tab: SidebarTab): boolean {
    return tab !== 'overview' && this.activeSolution() === null;
  }

  protected selectTab(tab: SidebarTab): void {
    if (this.isSidebarTabDisabled(tab)) {
      return;
    }

    if (tab === 'overview') {
      const hasSolution = this.activeSolution() !== null;
      this.appState.setRightSidebarMode(hasSolution ? 'overview' : 'welcome');
      return;
    }

    this.appState.setRightSidebarMode(tab);
  }

  protected showGoalsTooltip(
    event: Event,
    domainId: string,
    context: 'target' | 'additional' = 'target',
  ): void {
    this.showMethodologyTooltip(
      event,
      context === 'additional'
        ? `right-sidebar-v3-overview-goals-additional-domain-method-tooltip-${domainId}`
        : `right-sidebar-v3-overview-goals-domain-help-tooltip-${domainId}`,
    );
  }

  protected hideGoalsTooltip(domainId: string, context: 'target' | 'additional' = 'target'): void {
    this.hideMethodologyTooltip(
      context === 'additional'
        ? `right-sidebar-v3-overview-goals-additional-domain-method-tooltip-${domainId}`
        : `right-sidebar-v3-overview-goals-domain-help-tooltip-${domainId}`,
    );
  }

  protected showMethodologyTooltip(event: Event, tooltipId: string): void {
    const trigger = event.currentTarget as HTMLElement;
    const tooltip = document.getElementById(tooltipId);

    if (!tooltip || typeof tooltip.showPopover !== 'function') {
      return;
    }

    if (!tooltip.matches(':popover-open')) {
      tooltip.showPopover();
    }

    this.positionMethodologyTooltip(trigger, tooltip);
  }

  private positionMethodologyTooltip(trigger: HTMLElement, tooltip: HTMLElement): void {
    const triggerRect = trigger.getBoundingClientRect();
    const tooltipRect = tooltip.getBoundingClientRect();
    const viewportPadding = 16;
    const triggerCenter = triggerRect.left + triggerRect.width / 2;
    const left = Math.min(
      window.innerWidth - tooltipRect.width - viewportPadding,
      Math.max(viewportPadding, triggerCenter - tooltipRect.width / 2),
    );
    const belowTop = triggerRect.bottom + 8;
    const opensAbove = belowTop + tooltipRect.height > window.innerHeight - viewportPadding;
    const top = opensAbove ? triggerRect.top - tooltipRect.height - 8 : belowTop;
    const arrowLeft = Math.min(tooltipRect.width - 12, Math.max(12, triggerCenter - left));

    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${Math.max(viewportPadding, top)}px`;
    tooltip.style.setProperty('--v3-tooltip-arrow-left', `${arrowLeft}px`);
    tooltip.classList.toggle('v3-methodology-tooltip-above', opensAbove);
  }

  protected hideMethodologyTooltip(tooltipId: string): void {
    const tooltip = document.getElementById(tooltipId);

    if (tooltip?.matches(':popover-open')) {
      tooltip.hidePopover();
    }
  }

  /** Keeps help open while the pointer or keyboard focus is on it, so its source link stays reachable. */
  protected hideMethodologyTooltipUnlessInUse(event: Event, tooltipId: string): void {
    const help = event.currentTarget as HTMLElement;
    const inUse =
      event.type === 'focusout'
        ? help.contains((event as FocusEvent).relatedTarget as Node | null) ||
          help.matches(':hover')
        : help.matches(':focus-within');

    if (!inUse) {
      this.hideMethodologyTooltip(tooltipId);
    }
  }

  /** Open help is placed against the viewport, so it has to be moved along with its icon on scroll. */
  protected followScrolledMethodologyTooltips(event: Event): void {
    const scroller = event.target as HTMLElement;
    const visible = scroller.getBoundingClientRect();

    for (const tooltip of scroller.querySelectorAll<HTMLElement>(
      '.v3-methodology-tooltip-interactive',
    )) {
      const help = tooltip.parentElement;
      if (!help || !tooltip.matches(':popover-open')) {
        continue;
      }

      const helpRect = help.getBoundingClientRect();
      if (helpRect.bottom < visible.top || helpRect.top > visible.bottom) {
        tooltip.hidePopover();
      } else {
        this.positionMethodologyTooltip(help, tooltip);
      }
    }
  }

  protected requestCustomAoiDraw(): void {
    if (!this.activeSolution()) {
      return;
    }

    this.appState.setRightSidebarMode('aoi');
    this.appState.requestCustomAoiDraw();
  }

  protected requestCustomAoiDrawCancel(): void {
    this.appState.requestCustomAoiDrawCancel();
  }

  protected requestCustomAoiDrawClear(): void {
    this.appState.requestCustomAoiDrawClear();
  }

  protected async uploadCustomAoiShapefile(input: HTMLInputElement): Promise<void> {
    const files = Array.from(input.files ?? []);
    input.value = ''; // so picking the same file again still fires (change)
    if (files.length === 0 || !this.activeSolution()) {
      return;
    }

    this.customAoiUploadErrorKey.set(null);
    this.isReadingCustomAoiUpload.set(true);
    try {
      // Loaded on demand: most visitors never upload a file.
      const { readShapefileAoi } = await import('@features/map/utils/shapefile-aoi');
      this.appState.requestCustomAoiUpload(await readShapefileAoi(files));
    } catch (error) {
      const code = (error as { code?: string }).code ?? 'unreadable';
      this.customAoiUploadErrorKey.set(`analysis.aoi.selection.uploadErrors.${code}`);
    } finally {
      this.isReadingCustomAoiUpload.set(false);
    }
  }

  protected hasOverviewMetricsCsvRows(): boolean {
    return !this.isOverviewLoading() && this.buildOverviewMetricsCsvRows().length > 0;
  }

  protected downloadOverviewMetricsCsv(): void {
    const rows = this.buildOverviewMetricsCsvRows();
    if (rows.length === 0) {
      return;
    }

    const solution = this.activeSolution();
    this.downloadMetricsCsv(
      rows,
      this.buildCsvFilename('overview-metrics', solution?.name ?? 'scenario'),
      this.buildOverviewCsvMetadata(),
    );
  }

  protected hasAoiMetricsCsvRows(): boolean {
    return this.buildAoiMetricsCsvRows().length > 0;
  }

  protected downloadAoiMetricsCsv(): void {
    const rows = this.buildAoiMetricsCsvRows();
    if (rows.length === 0) {
      return;
    }

    const aoi = this.selectedAoi();
    this.downloadMetricsCsv(
      rows,
      this.buildCsvFilename('aoi-metrics', aoi?.name ?? 'area'),
      this.buildAoiCsvMetadata(),
    );
  }

  protected hasComparisonMetricsCsvRows(): boolean {
    return Boolean(this.comparisonSolution()) && this.buildComparisonMetricsCsvRows().length > 0;
  }

  protected downloadComparisonMetricsCsv(): void {
    const rows = this.buildComparisonMetricsCsvRows();
    if (rows.length === 0) {
      return;
    }

    const baselineName = this.activeScenarioName() ?? 'baseline';
    const candidateName = this.comparisonSolution()?.name ?? 'candidate';
    this.downloadMetricsCsv(
      rows,
      this.buildCsvFilename('comparison-metrics', `${baselineName}-vs-${candidateName}`),
      this.buildComparisonCsvMetadata(),
    );
  }

  protected getAreaDisplayUnitLabel(unit: AreaDisplayUnit): string {
    return this.areaUnitLabel(unit);
  }

  protected isAreaDisplayUnitSelected(unit: AreaDisplayUnit): boolean {
    return this.areaDisplayUnit() === unit;
  }

  protected selectAreaDisplayUnit(unit: AreaDisplayUnit): void {
    this.appState.setAreaDisplayUnit(unit);
  }

  protected formatAreaFallback(valueKm2: number): string {
    return this.formatAreaValue(valueKm2);
  }

  /**
   * Localized caveat for a `partial` metric, empty for any other status. Every surface that renders
   * a partial value routes through here so the value is never presented as complete.
   */
  protected metricPartialNote(metric: MetricValue | null | undefined): string {
    const note = metricAvailabilityNote(metric);
    if (!note) {
      return '';
    }

    const counts = Object.fromEntries(
      Object.entries(note.counts).map(([name, count]) => [
        name,
        this.formatNumber(count, 'full', 0, 0),
      ]),
    );
    return this.translate.instant(note.key, counts);
  }

  protected isPositiveDelta(delta: number | null): boolean {
    return delta !== null && delta > 0;
  }

  protected isNegativeDelta(delta: number | null): boolean {
    return delta !== null && delta < 0;
  }

  protected getGoalsAchievedPercent(fallbackPercent: number): string {
    const goalsPercent = displayableMetricValue(this.findOverviewMetric('conservation_goals_met'));
    return this.formatNumber(goalsPercent ?? fallbackPercent, this.metricNumberFormatMode(), 0, 1);
  }

  protected getGoalsAchievedBarWidth(fallbackPercent: number): number {
    const goalsPercent = displayableMetricValue(this.findOverviewMetric('conservation_goals_met'));
    return Math.max(0, Math.min(100, goalsPercent ?? fallbackPercent));
  }

  protected formatGoalsCount(metCount: number, totalCount: number): string {
    const met = this.formatNumber(metCount, this.metricNumberFormatMode(), 0, 0);
    const total = this.formatNumber(totalCount, this.metricNumberFormatMode(), 0, 0);
    return `${met} / ${total}`;
  }

  protected formatGoalsFullCount(metCount: number, totalCount: number): string {
    const met = this.formatNumber(metCount, 'full', 0, 0);
    const total = this.formatNumber(totalCount, 'full', 0, 0);
    return `${met} / ${total}`;
  }

  protected getRangeCoverageSharePercent(count: number, totalCount: number): number {
    if (totalCount <= 0) {
      return 0;
    }
    return Math.max(0, Math.min(100, (count / totalCount) * 100));
  }

  protected getGoalsProgressBarWidth(pctMet: number | null): number {
    return Math.max(0, Math.min(100, pctMet ?? 0));
  }

  protected getGoalsPercentLabel(pctMet: number | null): string {
    if (pctMet === null) {
      return '--';
    }
    return this.appendUnit(this.formatNumber(pctMet, this.metricNumberFormatMode(), 0, 1), '%');
  }

  protected getSirapTargetModeLabel(targetMode: string): string | null {
    const keyByMode: Record<string, string> = {
      'inherits-strategic': 'analysis.overview.goalsWidget.sirap.targetModes.inheritsStrategic',
      'paired-with-strategic':
        'analysis.overview.goalsWidget.sirap.targetModes.pairedWithStrategic',
    };
    const key = keyByMode[targetMode];
    return key ? this.localizedText(key) : null;
  }

  protected getSirapTargetStatusLabel(feature: SirapOverviewTargetFeature): string {
    if (feature.met) {
      return this.localizedText('analysis.overview.goalsWidget.sirap.status.met');
    }
    return this.translate.instant('analysis.overview.goalsWidget.sirap.status.shortfall', {
      percent: this.getSirapProgressPercentLabel(feature.shortfallPercent),
    });
  }

  /** "3.2% shortfall", shown only when a targeted feature missed its target, as in the SIRAP rows. */
  protected coverageFeatureShortfall(feature: CoverageFeature): string | null {
    if (feature.met || feature.targetPercent === null) {
      return null;
    }
    return this.translate.instant('analysis.overview.goalsWidget.sirap.status.shortfall', {
      percent: this.getSirapProgressPercentLabel(feature.targetPercent - feature.achievedPercent),
    });
  }

  /**
   * "53% (14.5K km²)": rounds the percent down, so a row never reads as reaching a 17% or 30% checkpoint it missed
   * (29.8% shows 29%, not 30%). The area uses the same format as the coverage breakdown.
   */
  protected formatCoverageFeatureProgress(feature: CoverageFeature): string {
    const percent = `${this.formatNumber(Math.floor(feature.achievedPercent + 1e-9), this.metricNumberFormatMode(), 0, 0)}%`;
    return feature.achievedAreaKm2 === null
      ? percent
      : `${percent} (${this.formatMecEcosystemArea(feature.achievedAreaKm2)})`;
  }

  /** Ticks for a coverage bar: 17%, 30%, and the feature's own target when it is neither. */
  protected coverageTicks(target: number | null): CoverageTick[] {
    return buildCoverageTicks(target);
  }

  protected clampSirapBarPercent(percent: number): number {
    return Math.min(100, Math.max(0, percent));
  }

  protected getSirapProgressPercentLabel(pctMet: number | null): string {
    if (pctMet === null) {
      return '--';
    }
    return formatSirapProgressPercent(pctMet, this.metricFormatOptions('full'));
  }

  protected formatSirapFeatureProgress(feature: SirapOverviewTargetFeature): string {
    const percent = this.getSirapProgressPercentLabel(feature.achievedPercent);
    const area = this.formatSirapAchievedArea(feature);
    return area ? `${percent} (${area})` : percent;
  }

  protected formatSirapAchievedArea(feature: SirapOverviewTargetFeature): string | null {
    return feature.achievedAreaKm2 === null
      ? null
      : formatSirapCompactArea(feature.achievedAreaKm2, this.metricFormatOptions('compact'));
  }

  private sirapAchievedAreaKm2(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
  }

  private sirapTargetFeatureLabel(featureId: string, fallback: string): string {
    const knownFeatureIds = new Set([
      'paramos',
      'humedales',
      'bosque-seco',
      'ec-wetlands',
      'congriales',
      'savannas',
    ]);
    return knownFeatureIds.has(featureId)
      ? this.localizedText(`analysis.overview.goalsWidget.sirap.features.${featureId}`)
      : fallback;
  }

  protected getGoalsTargetRuleLabel(): string {
    const document = this.solutionGoalsDocument();
    if (!document) {
      return this.localizedText('analysis.overview.goalsWidget.targetRuleUnavailable');
    }

    const targetLabels = this.overviewGoalsDomains()
      .filter((domain) => domain.targeted)
      .map((domain) => domain.targetLabel)
      .filter((label, index, labels) => label && labels.indexOf(label) === index);

    if (targetLabels.length === 0) {
      return this.localizedText('analysis.overview.goalsWidget.targetRuleNone');
    }

    if (targetLabels.length === 1) {
      return this.translate.instant('analysis.overview.goalsWidget.targetRuleSingle', {
        target: targetLabels[0],
      });
    }

    return this.localizedText('analysis.overview.goalsWidget.targetRuleVariable');
  }

  protected getOverviewMetricValue(metricId: string, fallbackWhenMissing = '--'): string {
    const metric = this.findOverviewMetric(metricId);
    if (isDisplayableMetricValue(metric)) {
      return this.formatOverviewMetricForPanel(metric);
    }

    return fallbackWhenMissing;
  }

  protected getOverviewMetricFullValue(metricId: string): string | null {
    const metric = this.findOverviewMetric(metricId);
    if (!isDisplayableMetricValue(metric)) {
      return null;
    }

    const fullValue = this.formatOverviewMetricForPanel(metric, 'full');
    const compactValue = this.formatOverviewMetricForPanel(metric, 'compact');
    return fullValue !== compactValue ? fullValue : null;
  }

  /** Illustrative range-coverage checkpoints (Aichi 17% / GBF 30%) used to summarize
   * incidental coverage for domains that were *not* part of the solution's target set.
   * These are not real targets - no target was set - so we never call them "met".
   * `relativeHeld` is a 0–1 fraction; 16.9999999% still counts as 17%. */
  private reachesRangeCoverageCheckpoint(
    relativeHeld: number | null | undefined,
    targetPercent: 17 | 30,
  ): boolean {
    if (relativeHeld === null || relativeHeld === undefined) {
      return false;
    }
    return reachesCoverageCheckpoint(relativeHeld * 100, targetPercent);
  }

  private buildOverviewGoalsDomains(): OverviewGoalsDomainEntry[] {
    const document = this.solutionGoalsDocument();
    if (!document) {
      return [];
    }

    const catalogSolution = this.findActiveCatalogSolution(this.activeSolution());
    const targetedDomains = classifyOverviewTargetDomains(
      document.targetContext,
      catalogSolution?.finderInputs ?? null,
    );
    const strategicTargeted = targetedDomains.has('strategicEcosystems');
    const strategicRasterRows = this.strategicOutcomeRows();
    const strategicRelativeTarget = this.singleRelativeTarget(
      document.targetContext.relativeTargetsByType['strategicEcosystems'],
    );
    // Marine has no raster outcome rows; its mangrove targets come from the solver.
    const strategicRows =
      this.isMarineSolution() && strategicTargeted
        ? document.features.strategicEcosystems.map((feature) =>
            this.coverageFeature(
              feature.featureId,
              feature.featureId === 'manglares'
                ? 'analysis.overview.goalsWidget.strategicFeatures.mangroves'
                : feature.featureName,
              feature.relativeHeld ?? 0,
              { relativeTarget: feature.relativeTarget, met: feature.met === true },
            ),
          )
        : strategicRasterRows.map((row) =>
            this.coverageFeature(
              row.featureId,
              row.labelKey,
              row.coverageFraction,
              strategicTargeted
                ? {
                    relativeTarget: strategicRelativeTarget,
                    met:
                      strategicRelativeTarget !== null &&
                      row.coverageFraction + Number.EPSILON >= strategicRelativeTarget,
                  }
                : null,
              row.coveredAreaKm2,
            ),
          );
    const strategicTotalCount = strategicRows.length;
    const strategicMetCount = strategicRows.filter((row) => row.met).length;
    const strategicRasterCheckpoints = {
      reached17Count: strategicRasterRows.filter((row) => row.reached17).length,
      reached30Count: strategicRasterRows.filter((row) => row.reached30).length,
    };
    const strategicCheckpoints = strategicTargeted
      ? this.countRangeCoverageCheckpoints(document.features.strategicEcosystems)
      : strategicRasterCheckpoints;
    const speciesTargeted = targetedDomains.has('species');
    const speciesReference = speciesTargeted ? null : this.speciesReferenceSummary();
    const speciesGoalsSummary = speciesTargeted
      ? null
      : summarizeSpeciesGoalsRecords(this.overviewSpeciesGoalsRecords());
    const speciesTotalCount = speciesTargeted
      ? document.summary.byType.species.totalSpeciesCount
      : (speciesReference?.totalCount ??
        speciesGoalsSummary?.totalCount ??
        document.features.species.length);
    const ecosystemSummary = summarizeEcosystemGoals(document.features.ecosystems);
    const ecosystemTotalCount =
      ecosystemSummary.totalCount || (this.hasSirapMecCoverageBreakdown() ? 1 : 0);

    // Solver rows exist only when the scenario targeted these services; otherwise
    // report what the scenario covers anyway from its published metrics.
    const targetedServiceRows = ecosystemServiceGoalRows(document);
    const servicesTargeted = targetedServiceRows.length > 0;
    const serviceRows = servicesTargeted
      ? targetedServiceRows.map((feature) =>
          this.coverageFeature(
            feature.featureId,
            serviceLabelKey(feature.featureId),
            feature.relativeHeld ?? 0,
            { relativeTarget: feature.relativeTarget, met: feature.met === true },
          ),
        )
      : this.untargetedServiceRows();

    const entries: OverviewGoalsDomainEntry[] = [
      {
        id: 'strategic-ecosystems',
        featureType: 'strategicEcosystems',
        labelKey: 'analysis.overview.goalsWidget.strategicEcosystems',
        ...(strategicTargeted
          ? {}
          : {
              methodLabelKey: 'analysis.overview.goalsWidget.strategicRasterDerivedMethod',
            }),
        targeted: strategicTargeted,
        ...this.goalsTargetLabels(
          document.targetContext.relativeTargetsByType['strategicEcosystems'],
        ),
        metCount: strategicTargeted ? strategicMetCount : 0,
        totalCount: strategicTotalCount,
        pctMet:
          strategicTargeted && strategicTotalCount > 0
            ? (strategicMetCount / strategicTotalCount) * 100
            : null,
        ...strategicCheckpoints,
        // Without one shared target the rows could not say whether each was met.
        ...(strategicTargeted && strategicRelativeTarget === null
          ? {}
          : { featureRows: strategicRows }),
        hideBreakdown: this.isMarineSolution(),
      },
      {
        id: 'ecosystems',
        featureType: 'ecosystems',
        labelKey: 'analysis.overview.goalsWidget.ecosystems',
        targeted: targetedDomains.has('ecosystems'),
        ...this.goalsTargetLabels(document.targetContext.relativeTargetsByType['ecosystems']),
        metCount: ecosystemSummary.metCount,
        totalCount: ecosystemTotalCount,
        pctMet: ecosystemSummary.pctMet,
        reached17Count: ecosystemSummary.reached17Count,
        reached30Count: ecosystemSummary.reached30Count,
      },
      {
        id: 'species',
        featureType: 'species',
        labelKey: 'analysis.overview.goalsWidget.species',
        ...(speciesReference
          ? { methodLabelKey: 'analysis.overview.goalsWidget.speciesReferenceMethod' }
          : {}),
        targeted: speciesTargeted,
        ...this.goalsTargetLabels(document.targetContext.relativeTargetsByType['species']),
        metCount: speciesTargeted ? document.summary.byType.species.metSpeciesCount : 0,
        totalCount: speciesTotalCount,
        pctMet: speciesTargeted ? document.summary.byType.species.pctMet : null,
        ...(speciesReference
          ? {
              reached17Count: speciesReference.reached17Count,
              reached30Count: speciesReference.reached30Count,
            }
          : speciesGoalsSummary
            ? {
                reached17Count: speciesGoalsSummary.reached17Count,
                reached30Count: speciesGoalsSummary.reached30Count,
              }
            : this.countRangeCoverageCheckpoints(document.features.species)),
      },
      {
        id: 'ecosystem-services',
        featureType: 'other',
        labelKey: 'analysis.overview.goalsWidget.ecosystemServices',
        ...(servicesTargeted
          ? {}
          : { methodLabelKey: 'analysis.overview.goalsWidget.ecosystemServicesMetricsMethod' }),
        targeted: servicesTargeted,
        // Not relativeTargetsByType['other']: that also covers non-service rows, and
        // the solver writes 17% as both 0.17 and 0.17000000000000004.
        ...this.goalsTargetLabels([
          ...new Set(
            targetedServiceRows.map((feature) => Number((feature.relativeTarget ?? 0).toFixed(4))),
          ),
        ]),
        metCount: serviceRows.filter((row) => row.met).length,
        totalCount: serviceRows.length,
        pctMet: null,
        reached17Count: serviceRows.filter((row) => row.reached17).length,
        reached30Count: serviceRows.filter((row) => row.reached30).length,
        featureRows: serviceRows,
        hideBreakdown: true,
      },
    ];

    const visibleEntries = this.isMarineSolution()
      ? entries.filter(
          (entry) =>
            entry.featureType === 'ecosystems' ||
            (entry.featureType === 'strategicEcosystems' && entry.targeted),
        )
      : entries;
    return visibleEntries.filter((entry) => entry.totalCount > 0);
  }

  private untargetedServiceRows(): CoverageFeature[] {
    // SIRAP reporting excludes percent-of-national carbon.
    if (this.isSirapScopedSolution()) {
      return [];
    }
    const carbonPct = displayableMetricValue(this.findOverviewMetric('carbon_pct_of_national'));
    const rechargeKm2 = displayableMetricValue(this.findOverviewMetric('water_regulation_area'));
    return [
      { id: 'carbono', relativeHeld: carbonPct === null ? null : carbonPct / 100 },
      {
        id: 'agua_dulce',
        relativeHeld:
          rechargeKm2 === null ? null : rechargeKm2 / NATIONAL_GROUNDWATER_RECHARGE_AREA_KM2,
      },
    ].flatMap(({ id, relativeHeld }) =>
      relativeHeld === null
        ? []
        : [this.coverageFeature(id, serviceLabelKey(id), relativeHeld, null)],
    );
  }

  private coverageFeature(
    id: string,
    labelKey: string,
    relativeHeld: number,
    target: { relativeTarget: number | null; met: boolean } | null,
    achievedAreaKm2: number | null = null,
  ): CoverageFeature {
    const reached17 = this.reachesRangeCoverageCheckpoint(relativeHeld, 17);
    return {
      id,
      labelKey,
      achievedPercent: relativeHeld * 100,
      achievedAreaKm2: this.sirapAchievedAreaKm2(achievedAreaKm2),
      met: target ? target.met : reached17,
      targetPercent: target?.relativeTarget != null ? target.relativeTarget * 100 : null,
      reached17,
      reached30: this.reachesRangeCoverageCheckpoint(relativeHeld, 30),
    };
  }

  /** Counts, from real measured relativeHeld values, how many features reached each
   * illustrative range-coverage checkpoint. Used only for untargeted ("Additional
   * outcomes") domains - targeted domains use the real metCount/pctMet instead. */
  private countRangeCoverageCheckpoints(
    features: GoalFeatureRow[],
  ): Pick<OverviewGoalsDomainEntry, 'reached17Count' | 'reached30Count'> {
    let reached17Count = 0;
    let reached30Count = 0;
    for (const feature of features) {
      if (feature.relativeHeld === null || feature.relativeHeld === undefined) {
        continue;
      }
      if (this.reachesRangeCoverageCheckpoint(feature.relativeHeld, 17)) {
        reached17Count += 1;
      }
      if (this.reachesRangeCoverageCheckpoint(feature.relativeHeld, 30)) {
        reached30Count += 1;
      }
    }
    return { reached17Count, reached30Count };
  }

  protected readonly targetProgressGoalsDomains = computed<OverviewGoalsDomainEntry[]>(() =>
    this.overviewGoalsDomains().filter((domain) => domain.targeted),
  );

  protected readonly additionalOutcomeGoalsDomains = computed<OverviewGoalsDomainEntry[]>(() =>
    this.overviewGoalsDomains().filter((domain) => {
      if (domain.targeted) {
        return false;
      }
      return !(
        this.isSirapScopedSolution() &&
        domain.id === 'ecosystems' &&
        this.sirapOverviewEcosystemMetrics().length > 0
      );
    }),
  );

  private goalsTargetLabels(
    targets: number[] | undefined,
  ): Pick<OverviewGoalsDomainEntry, 'targetLabel' | 'targetPercent'> {
    const validTargets = (targets ?? []).filter((target) => Number.isFinite(target));
    return {
      targetLabel: this.formatGoalsRelativeTargetLabel(targets),
      targetPercent: validTargets.length === 1 ? validTargets[0] * 100 : null,
    };
  }

  private formatGoalsRelativeTargetLabel(targets: number[] | undefined): string {
    const validTargets = (targets ?? []).filter((target) => Number.isFinite(target));
    if (validTargets.length === 0) {
      return this.localizedText('analysis.overview.goalsWidget.targetUnknown');
    }

    if (validTargets.length === 1) {
      return this.translate.instant('analysis.overview.goalsWidget.targetPercent', {
        percent: this.formatNumber(validTargets[0] * 100, this.metricNumberFormatMode(), 0, 1),
      });
    }

    return this.localizedText('analysis.overview.goalsWidget.targetVariable');
  }

  private singleRelativeTarget(targets: number[] | undefined): number | null {
    const uniqueTargets = [...new Set((targets ?? []).filter(Number.isFinite))];
    return uniqueTargets.length === 1 ? uniqueTargets[0] : null;
  }

  private buildOverviewGoalsTaxa(): OverviewGoalsTaxaEntry[] {
    const document = this.solutionGoalsDocument();
    const speciesDomain = this.overviewGoalsDomains().find((entry) => entry.id === 'species');
    if (!document || !speciesDomain) {
      return [];
    }

    if (!speciesDomain.targeted && this.speciesReferenceGroups().length > 0) {
      return this.speciesReferenceGroups().map((group) => ({
        ...group,
        label: this.localizedTaxonGroupLabel(group.id, group.label),
        metCount: 0,
        pctMet: null,
      }));
    }

    const catalogTaxa = rollupSpeciesGoalsTaxa(this.overviewSpeciesGoalsRecords());
    if (catalogTaxa.length > 0) {
      return catalogTaxa.map((rollup) => ({
        id: rollup.id,
        label: this.localizedTaxonGroupLabel(rollup.id),
        metCount: rollup.metCount,
        totalCount: rollup.totalCount,
        pctMet: rollup.pctMet,
        reached17Count: rollup.reached17Count,
        reached30Count: rollup.reached30Count,
      }));
    }

    return Object.entries(document.rollups.species.byTaxa).map(([id, rollup]) => ({
      id,
      label: this.localizedTaxonGroupLabel(id, rollup.label),
      metCount: rollup.metSpeciesCount,
      totalCount: rollup.totalSpeciesCount,
      pctMet: rollup.pctMet,
      ...this.countRangeCoverageCheckpoints(
        document.features.species.filter((feature) => feature.taxonGroup === id),
      ),
    }));
  }

  private toGoalsModalRow(feature: GoalFeatureRow): GoalsModalRow {
    const secondaryLabel =
      feature.featureType === 'species'
        ? this.buildSpeciesSecondaryLabel(feature.taxonGroup ?? null, feature.iucnStatus ?? null)
        : null;
    return {
      id: feature.featureId,
      name: this.isSirapScopedSolution()
        ? this.sirapTargetFeatureLabel(feature.featureId, feature.label ?? feature.featureName)
        : (feature.label ?? feature.featureName),
      secondaryLabel,
      taxonGroup: feature.taxonGroup ?? null,
      iucnStatus: feature.iucnStatus ?? null,
      met: feature.met,
      relativeTarget: feature.relativeTarget,
      relativeHeld: feature.relativeHeld,
      preExistingRelativeHeld: null,
      newRelativeHeld: null,
      nationalRangeKm2: null,
      rangeInAoiAreaKm2: null,
      rangeInAoiPercent: null,
      rangeInSirapPercent: null,
      ecosystemAreaKm2: null,
      nationalExtentKm2: null,
      sirapExtentKm2: null,
      ecosystemSharePercent: null,
      nationalEcosystemSharePercent: null,
      solutionCoverageAreaKm2: this.sirapAchievedAreaKm2(feature.absoluteHeldKm2),
      remainingCoverageAreaKm2: null,
      remainingRelativeHeld: null,
      preExistingCoverageAreaKm2: null,
      newCoverageAreaKm2: null,
      reached17: this.reachesRangeCoverageCheckpoint(feature.relativeHeld, 17),
      reached30: this.reachesRangeCoverageCheckpoint(feature.relativeHeld, 30),
    };
  }

  private toStrategicOutcomeModalRow(
    row: StrategicEcosystemOutcomeRow,
    relativeTarget: number | null,
  ): GoalsModalRow {
    return {
      id: row.featureId,
      name: this.translate.instant(row.labelKey),
      secondaryLabel: null,
      taxonGroup: null,
      iucnStatus: null,
      met: relativeTarget === null ? null : row.coverageFraction + Number.EPSILON >= relativeTarget,
      relativeTarget,
      relativeHeld: row.coverageFraction,
      preExistingRelativeHeld: null,
      newRelativeHeld: null,
      nationalRangeKm2: null,
      rangeInAoiAreaKm2: null,
      rangeInAoiPercent: null,
      rangeInSirapPercent: null,
      ecosystemAreaKm2: null,
      nationalExtentKm2: null,
      sirapExtentKm2: null,
      ecosystemSharePercent: null,
      nationalEcosystemSharePercent: null,
      solutionCoverageAreaKm2: row.coveredAreaKm2,
      remainingCoverageAreaKm2: null,
      remainingRelativeHeld: null,
      preExistingCoverageAreaKm2: null,
      newCoverageAreaKm2: null,
      reached17: row.reached17,
      reached30: row.reached30,
    };
  }

  private toGoalsModalEcosystemRow(
    row: MecCoverageRow,
    relativeTarget: number | null,
  ): GoalsModalRow {
    const relativeHeld =
      row.preExistingPercent === null || row.newPrioritizrPercent === null
        ? null
        : (row.preExistingPercent + row.newPrioritizrPercent) / 100;
    return {
      id: row.id,
      name: row.label,
      secondaryLabel: null,
      taxonGroup: null,
      iucnStatus: null,
      met:
        relativeHeld === null || relativeTarget === null
          ? null
          : relativeHeld + Number.EPSILON >= relativeTarget,
      relativeTarget,
      relativeHeld,
      preExistingRelativeHeld:
        row.preExistingPercent === null ? null : row.preExistingPercent / 100,
      newRelativeHeld: row.newPrioritizrPercent === null ? null : row.newPrioritizrPercent / 100,
      nationalRangeKm2: null,
      rangeInAoiAreaKm2: null,
      rangeInAoiPercent: null,
      rangeInSirapPercent: null,
      ecosystemAreaKm2: row.ecosystemAreaKm2,
      nationalExtentKm2: row.nationalExtentKm2 ?? null,
      sirapExtentKm2: row.sirapExtentKm2 ?? null,
      ecosystemSharePercent: row.ecosystemSharePercent ?? null,
      nationalEcosystemSharePercent: row.nationalClassPercent ?? null,
      solutionCoverageAreaKm2: row.solutionCoverageKm2 ?? null,
      remainingCoverageAreaKm2: row.remainingCoverageKm2 ?? null,
      remainingRelativeHeld:
        row.remainingCoveragePercent === null || row.remainingCoveragePercent === undefined
          ? null
          : row.remainingCoveragePercent / 100,
      preExistingCoverageAreaKm2: row.preExistingCoverageKm2,
      newCoverageAreaKm2: row.newPrioritizrCoverageKm2,
      reached17: this.reachesRangeCoverageCheckpoint(relativeHeld, 17),
      reached30: this.reachesRangeCoverageCheckpoint(relativeHeld, 30),
    };
  }

  private mergeGoalsModalEcosystemCoverage(
    features: GoalFeatureRow[],
    mecRows: MecCoverageRow[] | undefined,
  ): GoalsModalRow[] {
    const goalRows = features.map((feature) => this.toGoalsModalRow(feature));
    const mecDocument = this.goalsModalEcosystemMecDocument();
    const withExtent =
      !mecRows || !mecDocument || !isMecCompactV2Document(mecDocument)
        ? goalRows
        : goalRows.map((goalRow) => {
            const mecRow = mecRows.find((row) => slugify(row.label) === slugify(goalRow.name));
            if (!mecRow) {
              return goalRow;
            }
            const coverageRow = this.toGoalsModalEcosystemRow(mecRow, goalRow.relativeTarget);
            return {
              ...goalRow,
              ecosystemAreaKm2: coverageRow.ecosystemAreaKm2,
              nationalExtentKm2: coverageRow.nationalExtentKm2,
              sirapExtentKm2: coverageRow.sirapExtentKm2,
              ecosystemSharePercent: coverageRow.ecosystemSharePercent,
              nationalEcosystemSharePercent: coverageRow.nationalEcosystemSharePercent,
              preExistingRelativeHeld: coverageRow.preExistingRelativeHeld,
              newRelativeHeld: coverageRow.newRelativeHeld,
              preExistingCoverageAreaKm2: coverageRow.preExistingCoverageAreaKm2,
              newCoverageAreaKm2: coverageRow.newCoverageAreaKm2,
            };
          });
    return this.appendOffPlanningGridGoalRows(
      this.applyMesaRelativeHeldToGoalRows(this.applyPlanningGridHeldSplit(withExtent, features)),
      mecRows,
    );
  }

  /**
   * Total coverage is the summary CSV's planning-cell `relative_held`. When the goals
   * document also carries that held count split into pre-existing and new Prioritizr
   * cells, show those shares in the Pre-existing and Candidate columns so the three
   * columns add up (UCS-241). Without the split, the MEC map-area shares stay.
   */
  private applyPlanningGridHeldSplit(
    rows: GoalsModalRow[],
    features: GoalFeatureRow[],
  ): GoalsModalRow[] {
    const byId = new Map(features.map((feature) => [feature.featureId, feature]));
    return rows.map((row) => {
      const feature = byId.get(row.id);
      const total = feature?.totalAmount;
      const preExisting = feature?.absolutePreExisting;
      const newPrioritizr = feature?.absoluteNewPrioritizr;
      if (
        typeof total !== 'number' ||
        !(total > 0) ||
        typeof preExisting !== 'number' ||
        typeof newPrioritizr !== 'number' ||
        !Number.isFinite(preExisting) ||
        !Number.isFinite(newPrioritizr)
      ) {
        return row;
      }
      return {
        ...row,
        preExistingRelativeHeld: preExisting / total,
        newRelativeHeld: newPrioritizr / total,
        preExistingCoverageAreaKm2: preExisting * PLANNING_CELL_AREA_KM2,
        newCoverageAreaKm2: newPrioritizr * PLANNING_CELL_AREA_KM2,
      };
    });
  }

  private applyMesaRelativeHeldToIavhView(
    rowsByView: ReadonlyMap<MecViewId, MecCoverageRow[]>,
    document: MesaEcosystemCoverageCompactDocument | null,
    aoi: AOI | null,
  ): ReadonlyMap<MecViewId, MecCoverageRow[]> {
    const iavhRows = rowsByView.get('biomeRegion');
    if (!document || !aoi || !iavhRows) {
      return rowsByView;
    }
    const cellRows = hydrateMesaEcosystemCoverageRows(
      document,
      extractRawAoiScopeId(aoi.id),
      aoi.name,
    );
    const regionDocument = this.knownAoiMesaRegionDocument();
    const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
    const regionalRows = buildRegionalPlanningCellRows(
      iavhRows,
      cellRows,
      document.planningCellAreaKm2,
      this.nationalMecAreaKm2ByClass(),
      regionDocument && sirapId ? hydrateMesaEcosystemCoverageRows(regionDocument, sirapId) : [],
    );
    if (regionalRows) {
      return new Map(rowsByView).set('biomeRegion', regionalRows);
    }
    const mesaRows = new Map(
      cellRows.map((row) => [
        slugify(row.feature),
        {
          relativeHeld: row.relativeHeld,
          totalAmount: row.totalAmount,
          absoluteHeld: row.absoluteHeld,
        },
      ]),
    );
    if (mesaRows.size === 0) {
      return rowsByView;
    }
    const next = new Map(rowsByView);
    next.set('biomeRegion', applyMesaRelativeHeldToIavhRows(iavhRows, mesaRows));
    return next;
  }

  private applyMesaRelativeHeldToGoalRows(rows: GoalsModalRow[]): GoalsModalRow[] {
    const mesaRows = this.goalsModalMesaEcosystemRows();
    if (mesaRows.size === 0) {
      return rows;
    }
    return rows.map((row) => {
      const mesa = mesaRows.get(slugify(row.name));
      if (!mesa) {
        return {
          ...row,
          relativeHeld: null,
          relativeTarget: null,
          met: null,
          reached17: false,
          reached30: false,
          notOnPlanningGrid: true,
        };
      }
      return {
        ...row,
        relativeHeld: mesa.relativeHeld,
        met: mesa.met,
        reached17: this.reachesRangeCoverageCheckpoint(mesa.relativeHeld, 17),
        reached30: this.reachesRangeCoverageCheckpoint(mesa.relativeHeld, 30),
        notOnPlanningGrid: false,
      };
    });
  }

  private appendOffPlanningGridGoalRows(
    rows: GoalsModalRow[],
    mecRows: MecCoverageRow[] | undefined,
  ): GoalsModalRow[] {
    const mesaRows = this.goalsModalMesaEcosystemRows();
    if (mesaRows.size === 0 || !mecRows?.length) {
      return rows;
    }
    const existing = new Set(rows.map((row) => slugify(row.name)));
    const extras = mecRows
      .filter((row) => {
        const key = slugify(row.label);
        return !existing.has(key) && !mesaRows.has(key);
      })
      .map((row) => this.toOffPlanningGridGoalRow(row));
    return extras.length === 0 ? rows : [...rows, ...extras];
  }

  private toOffPlanningGridGoalRow(row: MecCoverageRow): GoalsModalRow {
    return {
      ...this.toGoalsModalEcosystemRow(row, null),
      relativeHeld: null,
      relativeTarget: null,
      met: null,
      reached17: false,
      reached30: false,
      notOnPlanningGrid: true,
    };
  }

  private goalsModalMesaEcosystemRows(): ReadonlyMap<string, MesaEcosystemCoverageRow> {
    const document = this.goalsModalMesaEcosystemDocument();
    const context = this.resolveGoalsModalSpeciesContext();
    if (!document || !context) {
      return new Map();
    }
    return new Map(
      hydrateMesaEcosystemCoverageRows(document, context.scopeId, this.selectedAoi()?.name).map(
        (row) => [slugify(row.feature), row],
      ),
    );
  }

  private getGoalsModalEcosystemRelativeTarget(): number | null {
    const mecDocument = this.goalsModalEcosystemMecDocument();
    if (mecDocument && isMecCompactV2Document(mecDocument)) {
      return (mecDocument.nationalCoverageBenchmark?.targetPercent ?? 0) / 100 || null;
    }
    const targets = this.solutionGoalsDocument()?.targetContext.relativeTargetsByType['ecosystems'];
    const uniqueTargets = [...new Set((targets ?? []).filter(Number.isFinite))];
    return uniqueTargets.length === 1 ? uniqueTargets[0] : null;
  }

  private sortGoalsModalRows(rows: GoalsModalRow[]): GoalsModalRow[] {
    return sortSpeciesCoverageRows(
      rows,
      this.goalsModalSort(),
      this.appLocale.locale(),
      (row, columnId) => this.goalsModalSortValue(row, columnId),
      (row) => row.id,
    );
  }

  private goalsModalSortValue(
    row: GoalsModalRow,
    columnId: SpeciesCoverageSortColumnId,
  ): string | number | null {
    switch (columnId) {
      case 'name':
        return row.name;
      case 'nationalRangeKm2':
        return row.nationalRangeKm2;
      case 'rangeInAoiPercent':
        return row.rangeInAoiPercent;
      case 'preExistingRelativeHeld':
        return row.preExistingRelativeHeld;
      case 'newRelativeHeld':
        return row.newRelativeHeld;
      case 'relativeHeld':
        return row.relativeHeld;
    }
  }

  private goalsModalSortColumnLabel(columnId: SpeciesCoverageSortColumnId): string {
    return this.translate.instant(`analysis.overview.goalsWidget.modal.sortColumns.${columnId}`);
  }

  private goalsModalSortOptionLabel(state: SpeciesCoverageSortState): string {
    const column = this.goalsModalSortColumnLabel(state.columnId);
    if (state.columnId === 'name') {
      return this.translate.instant(
        state.direction === 'asc'
          ? 'analysis.overview.goalsWidget.modal.sortColumnAz'
          : 'analysis.overview.goalsWidget.modal.sortColumnZa',
        { column },
      );
    }
    return this.translate.instant(
      state.direction === 'asc'
        ? 'analysis.overview.goalsWidget.modal.sortColumnAsc'
        : 'analysis.overview.goalsWidget.modal.sortColumnDesc',
      { column },
    );
  }

  private goalsModalSortStatusMessage(state: SpeciesCoverageSortState): string {
    const column = this.goalsModalSortColumnLabel(state.columnId);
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

  private scrollGoalsModalSpeciesToTop(): void {
    queueMicrotask(() => {
      const viewport = this.goalsModalSpeciesViewport();
      if (!viewport) {
        return;
      }
      const element = viewport.elementRef.nativeElement as HTMLElement;
      if (typeof element.scrollTo === 'function') {
        viewport.scrollToIndex(0);
        viewport.checkViewportSize();
        return;
      }
      element.scrollTop = 0;
    });
  }

  protected openGoalsModal(domainId: string, source: GoalsModalSource = 'overview'): void {
    if (
      domainId === 'species' &&
      source !== 'overview' &&
      this.selectedAoi()?.type === 'custom' &&
      !this.customAoiGeometry()
    ) {
      return;
    }
    this.cancelGoalsModalPreparation();
    this.goalsModalScope.set(this.resolveGoalsModalScope(source, domainId));
    this.goalsModalDomainId.set(domainId);
    this.goalsModalSearchQuery.set('');
    this.goalsModalSort.set({ ...DEFAULT_SPECIES_COVERAGE_SORT });
    this.goalsModalFilterId.set('all');
    this.goalsModalTaxonGroup.set('all');
    this.goalsModalEcosystemBreakdownId.set('iavh');
    this.goalsModalContentReady.set(false);
    this.goalsModalSpeciesRows.set([]);
    this.goalsModalSpeciesLoadFailed.set(false);
    this.goalsModalOpen.set(true);
    this.scheduleGoalsModalContent();
    if (this.goalsModalDomain()?.featureType === 'ecosystems') {
      this.loadGoalsModalEcosystemMec();
    } else if (domainId === 'species') {
      this.loadGoalsModalSpecies();
    }
  }

  private fallbackGoalsModalDomain(domainId: string): OverviewGoalsDomainEntry | null {
    if (domainId !== 'species') {
      return null;
    }
    const document = this.solutionGoalsDocument();
    const catalogSolution = this.findActiveCatalogSolution(this.activeSolution());
    const targeted = document
      ? classifyOverviewTargetDomains(
          document.targetContext,
          catalogSolution?.finderInputs ?? null,
        ).has('species')
      : false;
    return {
      id: 'species',
      featureType: 'species',
      labelKey: 'analysis.overview.goalsWidget.species',
      targeted,
      targetLabel: document
        ? this.formatGoalsRelativeTargetLabel(
            document.targetContext.relativeTargetsByType['species'],
          )
        : this.localizedText('analysis.overview.goalsWidget.targetUnknown'),
      targetPercent: null,
      metCount: 0,
      totalCount: 0,
      pctMet: null,
      reached17Count: 0,
      reached30Count: 0,
    };
  }

  protected closeGoalsModal(): void {
    this.goalsModalSpeciesRequestId += 1;
    this.cancelGoalsModalPreparation();
    this.goalsModalContentReady.set(false);
    this.goalsModalOpen.set(false);
    this.goalsModalScope.set('solution-overview');
    this.goalsModalDomainId.set(null);
    this.goalsModalSearchQuery.set('');
    this.goalsModalFilterId.set('all');
    this.goalsModalTaxonGroup.set('all');
    this.goalsModalEcosystemBreakdownId.set('iavh');
    this.goalsModalSpeciesRows.set([]);
    this.goalsModalSpeciesLoading.set(false);
    this.goalsModalSpeciesLoadFailed.set(false);
    this.goalsModalEcosystemMecDocument.set(null);
    this.goalsModalMesaEcosystemDocument.set(null);
    this.goalsModalEcosystemNationalAreas.set(null);
    this.goalsModalEcosystemMecLoading.set(false);
    this.goalsModalEcosystemMecLoadFailed.set(false);
    this.goalsModalEcosystemMecLoadKey = null;
  }

  private tearDownAoiCoverageModals(): void {
    this.closeGoalsModal();
    this.closeMecModal();
    this.customAoiSpeciesInventoryRequested.set(false);
    this.customAoiSpeciesModalOpen.set(false);
  }

  private scheduleGoalsModalContent(): void {
    const revealContent = () => {
      this.goalsModalPreparationTimer = setTimeout(() => {
        this.goalsModalPreparationTimer = null;
        if (this.goalsModalOpen()) {
          this.goalsModalContentReady.set(true);
        }
      }, 0);
    };

    if (typeof requestAnimationFrame === 'function') {
      this.goalsModalPreparationFrame = requestAnimationFrame(() => {
        this.goalsModalPreparationFrame = null;
        revealContent();
      });
      return;
    }
    revealContent();
  }

  private cancelGoalsModalPreparation(): void {
    if (this.goalsModalPreparationFrame !== null) {
      cancelAnimationFrame(this.goalsModalPreparationFrame);
      this.goalsModalPreparationFrame = null;
    }
    if (this.goalsModalPreparationTimer === null) {
      return;
    }
    clearTimeout(this.goalsModalPreparationTimer);
    this.goalsModalPreparationTimer = null;
  }

  protected isGoalsBreakdownDisabled(domainId: string): boolean {
    return (
      domainId === 'species' && this.selectedAoi()?.type === 'custom' && !this.customAoiGeometry()
    );
  }

  protected retryGoalsModalSpecies(): void {
    this.loadGoalsModalSpecies();
  }

  private loadGoalsModalSpecies(): void {
    const solutionId = this.resolveMetricsSolutionId(this.activeSolution());
    const useCustomCoverage = this.usesGoalsModalCustomCoverage();
    const selectedAoi = this.selectedAoi();
    if (useCustomCoverage && (!this.customAoiGeometry() || selectedAoi?.type !== 'custom')) {
      this.goalsModalSpeciesLoading.set(false);
      return;
    }
    const context = useCustomCoverage ? null : this.resolveGoalsModalSpeciesContext();
    if ((!useCustomCoverage && !context) || !solutionId) {
      this.goalsModalSpeciesLoading.set(false);
      this.goalsModalSpeciesLoadFailed.set(true);
      return;
    }

    const requestId = ++this.goalsModalSpeciesRequestId;
    this.goalsModalSpeciesRows.set([]);
    this.goalsModalSpeciesLoading.set(true);
    this.goalsModalSpeciesLoadFailed.set(false);
    const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
    // Custom-AOI selected records must describe the drawn geometry. The SIRAP
    // sidecar below is only a reference denominator for the "of SIRAP range"
    // annotation; it must never replace the polygon-intersection results.
    const selected = useCustomCoverage
      ? this.loadCustomAoiDetailedSpeciesGoals(this.customAoiGeometry()!, solutionId)
      : this.loadKnownAoiSpeciesGoals(solutionId, context!);
    const loadSirapRangeContext =
      this.isSirapScopedSolution() &&
      this.goalsModalScope() === 'selected-aoi' &&
      this.selectedAoi() &&
      sirapId &&
      (this.selectedAoi()?.type !== 'custom' || this.usesGoalsModalCustomSirapCoverage());
    const records = loadSirapRangeContext
      ? forkJoin({
          selected,
          sirap: this.speciesGoals.load(solutionId, 'siraps', sirapId),
        })
      : selected.pipe(map((records) => ({ selected: records, sirap: null })));
    records.pipe(takeUntilDestroyed(this.destroyRef)).subscribe(({ selected, sirap }) => {
      if (requestId !== this.goalsModalSpeciesRequestId || !this.goalsModalOpen()) {
        return;
      }
      if (selected === null) {
        this.goalsModalSpeciesLoadFailed.set(true);
      } else {
        const sirapRangeBySpecies = new Map(
          (sirap ?? []).map((record) => [record.id, record.range_in_aoi_area_km2] as const),
        );
        const nationalRangeBySpecies = new Map(
          (sirap ?? []).map((record) => [record.id, record.range_area_km2] as const),
        );
        const visibleRecords =
          this.isSirapScopedSolution() || useCustomCoverage
            ? selected.filter((record) => record.range_in_aoi_area_km2 > 0)
            : selected;
        this.goalsModalSpeciesRows.set(
          visibleRecords.map((record) => {
            const nationalRange = this.usesGoalsModalCustomSirapCoverage()
              ? resolveCatalogNationalRange(
                  record.range_in_aoi_area_km2,
                  nationalRangeBySpecies.get(record.id),
                )
              : undefined;
            return this.toSpeciesGoalsModalRow(
              record,
              sirapRangeBySpecies.get(record.id) ?? null,
              nationalRange,
            );
          }),
        );
      }
      this.goalsModalSpeciesLoading.set(false);
    });
  }

  private loadKnownAoiSpeciesGoals(
    solutionId: string,
    context: { geographyLevel: GeographyLevel; scopeId: string },
  ): Observable<HydratedSpeciesGoalsRecord[] | null> {
    const request = this.aoiSpeciesGoalsRequest();
    const cached = this.aoiSpeciesGoalsRecords();
    if (
      cached &&
      request &&
      request.solutionId === solutionId &&
      request.geographyLevel === context.geographyLevel &&
      request.scopeId === context.scopeId
    ) {
      return of(cached);
    }
    return this.speciesGoals.load(solutionId, context.geographyLevel, context.scopeId);
  }

  private resolveSelectedAoiSpeciesGoalsContext(
    aoi: AOI | null,
  ): { geographyLevel: GeographyLevel; scopeId: string } | null {
    if (!aoi || aoi.type === 'custom' || !isMetricCompatibleAoiSource(aoi)) {
      return null;
    }
    const geographyLevel = aoiTypeToGeographyLevel(aoi.type);
    return geographyLevel ? { geographyLevel, scopeId: extractRawAoiScopeId(aoi.id) } : null;
  }

  private resolveGoalsModalSpeciesContext(): {
    geographyLevel: GeographyLevel;
    scopeId: string;
  } | null {
    if (this.goalsModalScope() === 'solution-overview') {
      const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
      if (this.isSirapScopedSolution() && sirapId) {
        return { geographyLevel: 'siraps', scopeId: sirapId };
      }
      return { geographyLevel: 'national', scopeId: 'colombia' };
    }
    const aoi = this.selectedAoi();
    if (!aoi) {
      const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
      if (this.isSirapScopedSolution() && sirapId) {
        return { geographyLevel: 'siraps', scopeId: sirapId };
      }
      return { geographyLevel: 'national', scopeId: 'colombia' };
    }
    return this.resolveSelectedAoiSpeciesGoalsContext(aoi);
  }

  private loadCustomAoiDetailedSpeciesGoals(
    geometry: CustomPolygonMetricsGeometry,
    solutionId: string,
  ): Observable<HydratedSpeciesGoalsRecord[] | null> {
    if (!this.customAoiGeometry() || this.selectedAoi()?.type !== 'custom') {
      return of(null);
    }
    return this.pollDetailedSpeciesCoverageJob({ geometry, solution_id: solutionId }, solutionId);
  }

  private pollDetailedSpeciesCoverageJob(
    request: DetailedSpeciesCoverageRequest,
    solutionId: string,
  ): Observable<HydratedSpeciesGoalsRecord[] | null> {
    return this.api.createDetailedSpeciesCoverageJob(request).pipe(
      switchMap((created) =>
        this.isTerminalDetailedSpeciesJob(created)
          ? of(created)
          : concat(
              of(created),
              timer(1500, 1500).pipe(
                switchMap(() => this.api.getDetailedSpeciesCoverageJob(created.job_id)),
                takeWhile((job) => !this.isTerminalDetailedSpeciesJob(job), true),
              ),
            ),
      ),
      map((job) => {
        if (
          job.status !== 'complete' ||
          !job.result ||
          job.result.solution_id !== solutionId ||
          job.result.records.some((record) => !this.hasDetailedSpeciesCoverageFields(record))
        ) {
          return null;
        }
        return job.result.records.map((record) => this.toHydratedDetailedSpeciesRecord(record));
      }),
      catchError(() => of(null)),
    );
  }

  private isTerminalDetailedSpeciesJob(job: DetailedSpeciesJobResponse): boolean {
    return job.status === 'complete' || job.status === 'failed' || job.status === 'cancelled';
  }

  private hasDetailedSpeciesCoverageFields(record: DetailedSpeciesCoverageRecord): boolean {
    return (
      record.solution_covered_in_aoi_pct !== undefined &&
      record.pre_existing_covered_in_aoi_pct !== undefined &&
      record.new_covered_in_aoi_pct !== undefined
    );
  }

  private toHydratedDetailedSpeciesRecord(
    record: DetailedSpeciesCoverageRecord,
  ): HydratedSpeciesGoalsRecord {
    const configuredTargetPercent = null;
    return {
      ...record,
      availability: 'available',
      no_range_in_scope: record.range_in_aoi_area_km2 <= 0,
      configured_target_percent: configuredTargetPercent,
      met_17_percent: record.solution_covered_in_aoi_pct >= 17,
      met_30_percent: record.solution_covered_in_aoi_pct >= 30,
      configured_target_met: null,
    };
  }

  private toSpeciesGoalsModalRow(
    record: HydratedSpeciesGoalsRecord,
    rangeInSirapAreaKm2: number | null = null,
    catalogNationalRange?: {
      nationalRangeKm2: number | null;
      rangeInAoiPercent: number | null;
    },
  ): GoalsModalRow {
    const remainingCoverageAreaKm2 = Math.max(
      record.range_in_aoi_area_km2 - record.solution_covered_in_aoi_area_km2,
      0,
    );
    return {
      id: record.id,
      name: record.scientific_name,
      secondaryLabel: this.buildSpeciesSecondaryLabel(record.group, record.iucn_status),
      taxonGroup: record.group,
      iucnStatus: record.iucn_status,
      met: record.configured_target_met,
      relativeTarget:
        record.configured_target_percent === null ? null : record.configured_target_percent / 100,
      relativeHeld: record.solution_covered_in_aoi_pct / 100,
      preExistingRelativeHeld: record.pre_existing_covered_in_aoi_pct / 100,
      newRelativeHeld: record.new_covered_in_aoi_pct / 100,
      nationalRangeKm2:
        catalogNationalRange === undefined
          ? record.range_area_km2
          : catalogNationalRange.nationalRangeKm2,
      rangeInAoiAreaKm2: record.range_in_aoi_area_km2,
      rangeInAoiPercent:
        catalogNationalRange === undefined
          ? record.range_in_aoi_pct / 100
          : catalogNationalRange.rangeInAoiPercent === null
            ? null
            : catalogNationalRange.rangeInAoiPercent / 100,
      rangeInSirapPercent:
        rangeInSirapAreaKm2 !== null && rangeInSirapAreaKm2 > 0
          ? record.range_in_aoi_area_km2 / rangeInSirapAreaKm2
          : null,
      ecosystemAreaKm2: null,
      nationalExtentKm2: null,
      sirapExtentKm2: null,
      ecosystemSharePercent: null,
      nationalEcosystemSharePercent: null,
      solutionCoverageAreaKm2: record.solution_covered_in_aoi_area_km2,
      remainingCoverageAreaKm2,
      remainingRelativeHeld:
        record.range_in_aoi_area_km2 > 0
          ? remainingCoverageAreaKm2 / record.range_in_aoi_area_km2
          : null,
      preExistingCoverageAreaKm2: record.pre_existing_covered_in_aoi_area_km2,
      newCoverageAreaKm2: record.new_covered_in_aoi_area_km2,
      reached17: record.met_17_percent,
      reached30: record.met_30_percent,
    };
  }

  protected setGoalsModalSearchQuery(value: string): void {
    this.goalsModalSearchQuery.set(value);
  }

  protected setGoalsModalSortId(value: string): void {
    this.goalsModalSort.set(parseSpeciesCoverageSortSelectValue(value));
    this.scrollGoalsModalSpeciesToTop();
  }

  protected onGoalsModalSortHeader(columnId: SpeciesCoverageSortColumnId): void {
    this.goalsModalSort.set(nextSpeciesCoverageSortState(this.goalsModalSort(), columnId));
    this.scrollGoalsModalSpeciesToTop();
  }

  protected setGoalsModalFilterId(value: string): void {
    this.goalsModalFilterId.set(value as GoalsModalFilterId);
  }

  protected setGoalsModalTaxonGroup(value: string): void {
    this.goalsModalTaxonGroup.set(value);
  }

  protected readonly trackGoalsModalRow = (_index: number, row: GoalsModalRow): string =>
    `${this.goalsModalSortSelectValue()}:${row.id}`;

  protected trackMecCoverageRow(_index: number, row: MecCoverageRow): string {
    return row.id;
  }

  protected getGoalsModalTitleKey(): string {
    const selectedAoi = this.selectedAoi();
    const namedKnownAoi =
      this.goalsModalScope() === 'selected-aoi' &&
      selectedAoi !== null &&
      selectedAoi.type !== 'custom';
    switch (this.goalsModalDomain()?.featureType) {
      case 'strategicEcosystems':
        return 'analysis.overview.goalsWidget.modal.nationalStrategicEcosystemsTitle';
      case 'ecosystems':
        return this.isSirapPrimaryGoalsModal()
          ? 'analysis.overview.goalsWidget.modal.sirapEcosystemsTitle'
          : 'analysis.overview.goalsWidget.modal.nationalEcosystemsTitle';
      case 'species':
        if (this.isSirapPrimaryGoalsModal()) {
          return 'analysis.overview.goalsWidget.modal.sirapSpeciesTitle';
        }
        if (this.isNationalGoalsModal() || this.goalsModalScope() === 'solution-overview') {
          return 'analysis.overview.goalsWidget.modal.nationalSpeciesTitle';
        }
        return namedKnownAoi
          ? 'analysis.overview.goalsWidget.modal.aoiSpeciesTitle'
          : 'analysis.overview.goalsWidget.modal.speciesCoverageTitle';
      default:
        return 'analysis.overview.goalsWidget.modal.title';
    }
  }

  protected getGoalsModalTitleParams(): Record<string, string> {
    if (this.isSirapPrimaryGoalsModal()) {
      const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
      return {
        sirapName: isSirapRegionId(sirapId) ? sirapRegionLabel(sirapId) : 'SIRAP',
      };
    }
    const selectedAoi = this.selectedAoi();
    if (
      this.goalsModalScope() === 'selected-aoi' &&
      selectedAoi &&
      selectedAoi.type !== 'custom' &&
      selectedAoi.name
    ) {
      return { aoiName: selectedAoi.name };
    }
    return {};
  }

  private resolveGoalsModalScope(source: GoalsModalSource, domainId: string): GoalsModalScope {
    if (source === 'aoi') {
      return 'selected-aoi';
    }
    if (domainId === 'ecosystems' || this.isSirapScopedSolution()) {
      return 'solution-overview';
    }
    const aoi = this.selectedAoi();
    if (aoi && (aoi.type !== 'custom' || this.customAoiGeometry())) {
      return 'selected-aoi';
    }
    return 'solution-overview';
  }

  private usesGoalsModalCustomCoverage(): boolean {
    return (
      this.goalsModalScope() === 'selected-aoi' &&
      this.selectedAoi()?.type === 'custom' &&
      this.customAoiGeometry() !== null
    );
  }

  private usesGoalsModalCustomSirapCoverage(): boolean {
    return this.usesGoalsModalCustomCoverage() && this.supportsSirapCustomAoiMetrics();
  }

  private buildGoalsModalGridTemplate(kind: 'species' | 'ecosystems'): string {
    const targeted = this.goalsModalDomain()?.targeted === true;
    const trailing = targeted
      ? kind === 'ecosystems'
        ? GOALS_MODAL_GRID_ECOSYSTEM_TARGET_STATUS_COLS
        : GOALS_MODAL_GRID_SPECIES_TARGET_STATUS_COLS
      : GOALS_MODAL_GRID_CHECKPOINT_COL;
    let metricCols = GOALS_MODAL_GRID_COMPACT_SPECIES_METRIC_COLS;
    if (kind === 'ecosystems') {
      metricCols = this.isSirapPrimaryGoalsModal()
        ? GOALS_MODAL_GRID_SIRAP_ECOSYSTEM_METRIC_COLS
        : GOALS_MODAL_GRID_NATIONAL_ECOSYSTEM_METRIC_COLS;
    } else if (this.isNationalGoalsModal()) {
      metricCols = GOALS_MODAL_GRID_NATIONAL_SPECIES_METRIC_COLS;
    } else if (this.goalsModalUsesExpandedCoverageLayout()) {
      metricCols = GOALS_MODAL_GRID_EXPANDED_SPECIES_METRIC_COLS;
    }
    return `${GOALS_MODAL_GRID_FEATURE_COL} ${metricCols} ${trailing}`;
  }

  protected getGoalsModalDescriptionKey(domain: OverviewGoalsDomainEntry): string {
    if (domain.featureType === 'ecosystems') {
      return domain.targeted
        ? 'analysis.overview.goalsWidget.modal.ecosystemTargetedDescription'
        : 'analysis.overview.goalsWidget.modal.ecosystemAdditionalDescription';
    }
    if (domain.featureType === 'strategicEcosystems' && !domain.targeted) {
      return 'analysis.overview.goalsWidget.modal.strategicRasterAdditionalDescription';
    }
    if (domain.featureType === 'species') {
      if (!domain.targeted && this.speciesReferenceSummary()) {
        return 'analysis.overview.goalsWidget.modal.speciesReferenceAdditionalDescription';
      }
      return domain.targeted
        ? 'analysis.overview.goalsWidget.modal.speciesTargetedDescription'
        : 'analysis.overview.goalsWidget.modal.speciesAdditionalDescription';
    }
    return domain.targeted
      ? 'analysis.overview.goalsWidget.modal.targetedDescription'
      : 'analysis.overview.goalsWidget.modal.additionalDescription';
  }

  protected getGoalsModalSummary(domain: OverviewGoalsDomainEntry): GoalsModalSummary {
    return this.goalsModalSummary() ?? domain;
  }

  private summarizeGoalsModalCoverage(
    rows: readonly GoalsModalRow[],
    targeted: boolean,
  ): GoalsModalSummary {
    const scored = rows.filter((row) => !row.notOnPlanningGrid);
    const metCount = scored.filter((row) => row.met === true).length;
    return {
      metCount,
      totalCount: scored.length,
      pctMet: targeted && scored.length > 0 ? (metCount / scored.length) * 100 : null,
      reached17Count: scored.filter((row) => row.reached17).length,
      reached30Count: scored.filter((row) => row.reached30).length,
    };
  }

  protected getGoalsModalEcosystemCategoryCount(config: MecBreakdownConfig): number {
    return this.goalsModalEcosystemRowsByView().get(config.view)?.length ?? config.count;
  }

  protected isGoalsModalEcosystemBreakdownAvailable(config: MecBreakdownConfig): boolean {
    return (
      this.goalsModalEcosystemRowsByView().has(config.view) ||
      (config.id === 'iavh' && (this.solutionGoalsDocument()?.features.ecosystems.length ?? 0) > 0)
    );
  }

  protected selectGoalsModalEcosystemBreakdown(breakdownId: MecBreakdownId): void {
    const config = this.mecBreakdowns.find((item) => item.id === breakdownId);
    if (!config || !this.isGoalsModalEcosystemBreakdownAvailable(config)) {
      return;
    }
    this.goalsModalEcosystemBreakdownId.set(breakdownId);
    this.goalsModalSearchQuery.set('');
    this.goalsModalFilterId.set('all');
  }

  private resolveGoalsModalNationalAreas(): ReadonlyMap<string, number> | null {
    const fromArtifact = this.goalsModalEcosystemNationalAreas();
    if (fromArtifact && fromArtifact.size > 0) {
      return fromArtifact;
    }
    const fromSummary = this.nationalMecAreaKm2ByClass();
    return fromSummary.size > 0 ? fromSummary : fromArtifact;
  }

  private loadGoalsModalEcosystemMec(): void {
    const solutionId = this.resolveMetricsSolutionId(this.activeSolution());
    if (!solutionId) {
      return;
    }

    const context = this.resolveGoalsModalSpeciesContext();
    const geographyLevel: GeographyLevel =
      context?.geographyLevel ?? (this.isSirapPrimaryGoalsModal() ? 'siraps' : 'national');
    const loadKey = `${solutionId}|${geographyLevel}`;
    if (this.goalsModalEcosystemMecLoadKey === loadKey) {
      return;
    }

    this.goalsModalEcosystemMecLoadKey = loadKey;
    this.goalsModalEcosystemMecDocument.set(null);
    this.goalsModalMesaEcosystemDocument.set(null);
    this.goalsModalEcosystemNationalAreas.set(null);
    this.goalsModalEcosystemMecLoading.set(true);
    this.goalsModalEcosystemMecLoadFailed.set(false);
    this.mesaEcosystemCoverage
      .load(solutionId, geographyLevel)
      .pipe(take(1), takeUntilDestroyed(this.destroyRef))
      .subscribe((mesa) => {
        if (this.goalsModalEcosystemMecLoadKey !== loadKey) {
          return;
        }
        this.goalsModalMesaEcosystemDocument.set(mesa.status === 'loaded' ? mesa.document : null);
      });
    const load: Observable<{
      mec: MecMetricsLoadResult;
      nationalDenominator: MecNationalDenominatorLoadResult | null;
    }> = this.isSirapPrimaryGoalsModal()
      ? forkJoin({
          mec: this.mecMetrics.loadMecMetrics(solutionId, geographyLevel),
          nationalDenominator: this.mecMetrics.loadNationalDenominator(solutionId),
        })
      : this.mecMetrics
          .loadMecMetrics(solutionId, geographyLevel)
          .pipe(map((mec) => ({ mec, nationalDenominator: null })));
    load
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe(({ mec: result, nationalDenominator }) => {
        if (this.goalsModalEcosystemMecLoadKey !== loadKey) {
          return;
        }
        this.goalsModalEcosystemMecDocument.set(
          result.status === 'loaded' ? result.document : null,
        );
        if (nationalDenominator?.status === 'loaded' && result.status === 'loaded') {
          const nationalAreas = new Map<string, number>();
          nationalDenominator.document.rows.forEach(([classIndex, area]) => {
            const classification = nationalDenominator.document.classCatalog[classIndex];
            const view = classification
              ? nationalDenominator.document.viewCatalog[classification[0]]?.[0]
              : null;
            if (classification && view) {
              nationalAreas.set(mecAreaReferenceKey(view, classification[2]), area);
            }
          });
          this.goalsModalEcosystemNationalAreas.set(nationalAreas);
        }
        this.goalsModalEcosystemMecLoadFailed.set(result.status !== 'loaded');
        this.goalsModalEcosystemMecLoading.set(false);
      });
  }

  protected retryGoalsModalEcosystemMec(): void {
    this.goalsModalEcosystemMecLoadKey = null;
    this.loadGoalsModalEcosystemMec();
  }

  protected formatGoalsModalPercent(value: number | null): string {
    if (value === null || value === undefined) {
      return '--';
    }
    return formatSpeciesCoveragePercent(value * 100, this.appLocale.locale());
  }

  protected formatGoalsModalTarget(row: GoalsModalRow): string {
    if (row.notOnPlanningGrid) {
      return this.translate.instant('analysis.overview.goalsWidget.modal.notTargeted');
    }
    return this.formatGoalsModalPercent(row.relativeTarget);
  }

  protected formatGoalsModalSharePercent(value: number | null | undefined): string {
    if (value === null || value === undefined || !Number.isFinite(value)) {
      return '--';
    }
    return formatSpeciesCoveragePercent(value, this.appLocale.locale());
  }

  protected formatGoalsModalArea(value: number | null | undefined): string {
    if (value === null || value === undefined || !Number.isFinite(value)) {
      return '--';
    }
    return this.formatAreaValue(value);
  }

  protected formatSpeciesTablePercent(value: number | null): string {
    if (value === null || value === undefined) {
      return '--';
    }
    return formatSpeciesCoveragePercent(value * 100, this.appLocale.locale());
  }

  protected getOverviewPriorityZoneCountValue(): string {
    const zoneCount = this.solutionLayer.liveSolutionMetrics$()?.priorityZoneCount;
    if (zoneCount === null || zoneCount === undefined) {
      return '--';
    }
    return this.formatNumber(zoneCount, this.metricNumberFormatMode(), 0, 0);
  }

  protected getOverviewPriorityZoneCountFullValue(): string | null {
    const zoneCount = this.solutionLayer.liveSolutionMetrics$()?.priorityZoneCount;
    if (zoneCount === null || zoneCount === undefined) {
      return null;
    }

    const compactValue = this.getOverviewPriorityZoneCountValue();
    const fullValue = this.formatNumber(zoneCount, 'full', 0, 0);
    return compactValue === fullValue ? null : fullValue;
  }

  protected toggleOverviewSection(sectionId: OverviewMetricSection): void {
    this.overviewSectionExpanded.update((state) => ({
      ...state,
      [sectionId]: !state[sectionId],
    }));
  }

  protected isOverviewSectionExpanded(sectionId: OverviewMetricSection): boolean {
    return this.overviewSectionExpanded()[sectionId];
  }

  protected toggleAoiSection(sectionId: AoiSectionId): void {
    this.aoiSectionExpanded.update((state) => ({
      ...state,
      [sectionId]: !state[sectionId],
    }));
  }

  protected isAoiSectionExpanded(sectionId: AoiSectionId): boolean {
    return this.aoiSectionExpanded()[sectionId];
  }

  protected selectMecBreakdown(event: Event): void {
    const value = (event.target as HTMLSelectElement).value as MecBreakdownId;
    if (this.mecBreakdowns.some((item) => item.id === value)) {
      this.selectedMecBreakdownId.set(value);
    }
  }

  protected selectMecModalBreakdown(breakdownId: MecBreakdownId): void {
    this.mecModalBreakdownId.set(breakdownId);
    this.mecSearchQuery.set('');
  }

  protected openMecModal(): void {
    this.mecModalBreakdownId.set(this.selectedMecBreakdownId());
    const state = this.mecPanelState();
    this.mecSortId.set(
      state.status === 'custom' && state.data.mode === 'composition' ? 'composition' : 'coverage',
    );
    this.mecSearchQuery.set('');
    this.mecModalOpen.set(true);
  }

  protected closeMecModal(): void {
    this.mecModalOpen.set(false);
  }

  protected openAoiSpeciesInventory(): void {
    const aoi = this.selectedAoi();
    if (!aoi) {
      return;
    }
    if (aoi.type === 'custom') {
      if (this.supportsSirapCustomAoiMetrics()) {
        this.openGoalsModal('species', 'aoi');
        return;
      }
      if (this.canOpenCustomAoiSpeciesInventory()) {
        this.customAoiSpeciesInventoryRequested.set(true);
      }
      return;
    }
    this.openGoalsModal('species', 'aoi');
  }

  protected getSirapAggregateEcosystemValue(metric: MetricValue | undefined): string {
    return isDisplayableMetricValue(metric)
      ? this.formatMetricForPanel(metric)
      : this.translate.instant('analysis.common.valueUnavailable');
  }

  protected getSirapAggregateEcosystemStatusKey(metric: MetricValue | undefined): string | null {
    if (isDisplayableMetricValue(metric)) {
      return null;
    }
    return metric?.status === 'blocked'
      ? 'analysis.aoi.sirapAggregate.blocked'
      : 'analysis.aoi.sirapAggregate.unavailable';
  }

  protected updateMecSearch(event: Event): void {
    this.mecSearchQuery.set((event.target as HTMLInputElement).value);
  }

  protected updateMecSort(event: Event): void {
    this.mecSortId.set((event.target as HTMLSelectElement).value as MecSortId);
  }

  protected getMecModalTitleKey(): string {
    return this.isCustomMecState()
      ? 'analysis.aoi.mec.modal.customTitle'
      : 'analysis.aoi.mec.modal.title';
  }

  protected isCustomMecState(): boolean {
    return this.mecPanelState().status === 'custom';
  }

  protected isExpandedMecState(): boolean {
    const state = this.mecPanelState();
    return (
      state.status === 'custom' ||
      (this.knownAoiCoverageMetricsV2() &&
        state.status === 'loaded' &&
        isMecCompactV2Document(state.document) &&
        Boolean(state.nationalDocument && isMecCompactV2Document(state.nationalDocument)))
    );
  }

  protected hasCustomMecCoverage(): boolean {
    const state = this.mecPanelState();
    return state.status === 'custom' && state.data.hasSolutionCoverage;
  }

  protected getMecModalCopyKey(sharedKey: string): string {
    return sharedKey;
  }

  protected hasExpandedMecCoverage(): boolean {
    return this.isCustomMecState() ? this.hasCustomMecCoverage() : this.isExpandedMecState();
  }

  protected supportsMecDrilldown(config = this.selectedMecBreakdown()): boolean {
    return config.id === 'broad' || config.id === 'detailed' || config.id === 'iavh';
  }

  protected shouldShowMecPreview(config: MecBreakdownConfig): boolean {
    return (
      this.canUseMecDummyData() ||
      this.hasMecDataFor(config) ||
      (!this.isCustomAoiSelected() && this.supportsMecDrilldown(config))
    );
  }

  protected getMecPreviewMaximum(): number {
    return Math.max(...this.mecPreviewItems().map((item) => item.percent ?? 0), 1);
  }

  protected formatMecPreviewPercent(value: number | null): string {
    if (value === null) {
      return this.isCustomMecState()
        ? this.translate.instant('analysis.common.valueUnavailable')
        : '--';
    }
    return this.appendUnit(this.formatNumber(value, this.metricNumberFormatMode(), 0, 1), '%');
  }

  protected hasMecDataFor(config: MecBreakdownConfig): boolean {
    const state = this.mecPanelState();
    if (state.status === 'loaded') {
      return isMecViewAvailable(state.document, config.view as MecViewId);
    }
    return (
      state.status === 'custom' &&
      state.data.status === 'complete' &&
      state.data.rowsByView.has(config.view as MecViewId)
    );
  }

  protected shouldShowMecStatus(config: MecBreakdownConfig): boolean {
    return !this.canUseMecDummyData() && !this.hasMecDataFor(config);
  }

  protected getMecStatusTitleKey(config: MecBreakdownConfig): string {
    const state = this.mecPanelState();
    if (state.status === 'loading') {
      return state.source === 'custom'
        ? 'analysis.aoi.mec.states.custom.loadingTitle'
        : 'analysis.aoi.mec.states.loadingTitle';
    }
    if (state.status === 'error') {
      return state.source === 'custom'
        ? 'analysis.aoi.mec.states.custom.failedTitle'
        : 'analysis.aoi.mec.states.errorTitle';
    }
    if (state.status === 'scope-missing') {
      return 'analysis.aoi.mec.states.scopeMissingTitle';
    }
    if (state.status === 'custom') {
      return `analysis.aoi.mec.states.custom.${state.data.status}Title`;
    }
    if (
      state.status === 'loaded' &&
      !isMecViewAvailable(state.document, config.view as MecViewId)
    ) {
      return 'analysis.aoi.mec.states.unsupportedTitle';
    }
    if (state.status === 'unavailable' && state.reason === 'custom-aoi') {
      return 'analysis.aoi.mec.states.customTitle';
    }
    if (state.status === 'unavailable' && state.reason === 'marine-solution') {
      return 'analysis.aoi.mec.states.marineTitle';
    }
    if (state.status === 'unavailable' && state.reason === 'partial-sirap') {
      return 'analysis.aoi.mec.states.partialSirapTitle';
    }
    return 'analysis.aoi.mec.unavailableTitle';
  }

  protected getMecStatusDescriptionKey(config: MecBreakdownConfig): string {
    const state = this.mecPanelState();
    if (state.status === 'loading') {
      return state.source === 'custom'
        ? 'analysis.aoi.mec.states.custom.loadingDescription'
        : 'analysis.aoi.mec.states.loadingDescription';
    }
    if (state.status === 'error') {
      return state.source === 'custom'
        ? 'analysis.aoi.mec.states.custom.failedDescription'
        : 'analysis.aoi.mec.states.errorDescription';
    }
    if (state.status === 'scope-missing') {
      return 'analysis.aoi.mec.states.scopeMissingDescription';
    }
    if (state.status === 'custom') {
      return `analysis.aoi.mec.states.custom.${state.data.status}Description`;
    }
    if (
      state.status === 'loaded' &&
      !isMecViewAvailable(state.document, config.view as MecViewId)
    ) {
      return 'analysis.aoi.mec.states.unsupportedDescription';
    }
    if (state.status === 'unavailable' && state.reason === 'custom-aoi') {
      return 'analysis.aoi.mec.states.customDescription';
    }
    if (state.status === 'unavailable' && state.reason === 'marine-solution') {
      return 'analysis.aoi.mec.states.marineDescription';
    }
    if (state.status === 'unavailable' && state.reason === 'partial-sirap') {
      return 'analysis.aoi.mec.states.partialSirapDescription';
    }
    return 'analysis.aoi.mec.unavailableDescription';
  }

  protected getMecStatusRole(): 'status' | 'alert' {
    const state = this.mecPanelState();
    return state.status === 'error' || (state.status === 'custom' && state.data.status === 'failed')
      ? 'alert'
      : 'status';
  }

  protected getStrategicEcosystemPercent(metricId: string, dummyPercent: number): number {
    const percent = this.getAoiOverlapPercent(metricId);
    return percent ?? (this.fillDummyAoiMetrics() ? dummyPercent : 0);
  }

  protected getStrategicEcosystemPercentLabel(metricId: string, dummyPercent: number): string {
    const percent = this.getAoiOverlapPercent(metricId);
    if (percent !== null) {
      return this.appendUnit(this.formatNumber(percent, this.metricNumberFormatMode(), 0, 1), '%');
    }
    return this.fillDummyAoiMetrics() ? `${dummyPercent}%` : '--';
  }

  protected getStrategicEcosystemDescriptionKey(): string {
    return this.isCustomAoiSelected()
      ? 'analysis.aoi.strategic.customDescription'
      : 'analysis.aoi.strategic.description';
  }

  protected getMarineCoverageValue(metricId: string, dummyAreaKm2: number): string {
    if (this.isCustomAoiSelected()) {
      return '--';
    }
    return this.getAoiMetricValue(metricId, this.formatAreaValue(dummyAreaKm2));
  }

  protected getMarineCoverageFullValue(metricId: string): string | null {
    return this.isCustomAoiSelected() ? null : this.getAoiMetricFullValue(metricId);
  }

  protected getMecAoiAreaValue(): string {
    const scopeAreaKm2 = this.mecScopeSummary()?.scopeAreaKm2;
    if (scopeAreaKm2 !== undefined) {
      return this.formatAreaValue(scopeAreaKm2);
    }
    const area = this.resolveSelectedAoiAreaKm2();
    if (area !== null) {
      return this.formatAreaValue(area);
    }
    return this.fillDummyAoiMetrics() ? this.formatAreaValue(512) : '--';
  }

  protected getMecCandidateAreaValue(): string {
    const area = this.resolveMecCandidateAreaKm2();
    if (area !== null) {
      return this.formatAreaValue(area);
    }
    return this.fillDummyAoiMetrics() ? this.formatAreaValue(230) : '--';
  }

  protected getMecPreviewAreaValue(): string {
    return this.isLoadedMecV2() || this.isCustomMecState()
      ? this.getMecAoiAreaValue()
      : this.getMecCandidateAreaValue();
  }

  protected getMecPreviewAreaLabelKey(): string {
    return this.isLoadedMecV2() || this.isCustomMecState()
      ? 'analysis.aoi.mec.aoiArea'
      : 'analysis.aoi.mec.legacyCandidateArea';
  }

  protected getMecSourceKey(): string {
    const state = this.mecPanelState();
    if (state.status === 'custom') {
      return 'analysis.aoi.mec.customSource';
    }
    return state.status === 'loaded' && !isMecCompactV2Document(state.document)
      ? 'analysis.aoi.mec.legacySource'
      : 'analysis.aoi.mec.source';
  }

  protected getMecUnclassifiedShareValue(): string {
    return this.formatMecCoveragePercent(this.mecScopeSummary()?.unclassifiedPercent ?? null);
  }

  protected getMecClassifiedAreaValue(): string {
    const value = this.mecScopeSummary()?.classifiedKm2;
    return value === undefined
      ? this.translate.instant('analysis.common.valueUnavailable')
      : this.formatAreaValue(value);
  }

  protected formatMecEcosystemArea(value: number | null): string {
    return value === null
      ? this.isCustomMecState()
        ? this.translate.instant('analysis.common.valueUnavailable')
        : '--'
      : this.formatAreaValue(value);
  }

  protected resolveMecEcosystemAreaKm2(
    areaKm2: number | null | undefined,
    cellAreaKm2: number | null | undefined,
  ): number | null {
    const candidate = areaKm2 ?? cellAreaKm2 ?? null;
    return candidate !== null && Number.isFinite(candidate) ? candidate : null;
  }

  protected formatMecEcosystemAmount(
    areaKm2: number | null | undefined,
    cellAreaKm2: number | null | undefined,
  ): string {
    return this.formatMecEcosystemArea(this.resolveMecEcosystemAreaKm2(areaKm2, cellAreaKm2));
  }

  protected formatMecMeasureAmount(
    areaKm2: number | null | undefined,
    cellCount: number | null | undefined,
    totalInAoi: number | null | undefined,
  ): string {
    const resolvedArea = this.resolveMecEcosystemAreaKm2(areaKm2, cellCount);
    if (resolvedArea !== null) {
      return this.formatCustomMecAreaKm2(resolvedArea);
    }
    if (totalInAoi !== null && totalInAoi !== undefined) {
      return this.formatMecCellCount(cellCount ?? null, totalInAoi);
    }
    return this.formatMecPlanningCellAmount(cellCount ?? null);
  }

  protected formatMecCoveragePercent(value: number | null | undefined): string {
    if (value === null || value === undefined) {
      return this.isCustomMecState()
        ? this.translate.instant('analysis.common.valueUnavailable')
        : '--';
    }
    return this.appendUnit(this.formatNumber(value, this.metricNumberFormatMode(), 0, 1), '%');
  }

  protected clampMecBarPercent(value: number): number {
    return Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0;
  }

  protected formatCustomMecAreaKm2(value: number): string {
    return this.appendUnit(this.formatNumber(value, this.metricNumberFormatMode(), 0, 1), 'km²');
  }

  protected getCustomMecBarAriaLabel(
    metricLabelKey: string,
    ecosystemLabel: string,
    percent: number,
    areaKm2: number | null,
    heldInAoi: number | null = null,
    totalInAoi: number | null = null,
  ): string {
    const resolvedArea = this.resolveMecEcosystemAreaKm2(areaKm2, heldInAoi);
    const amount =
      resolvedArea !== null
        ? this.formatCustomMecAreaKm2(resolvedArea)
        : this.formatMecCellCount(heldInAoi, totalInAoi);
    return [
      this.translate.instant(metricLabelKey),
      ecosystemLabel,
      this.formatMecCoveragePercent(percent),
      amount,
    ].join(', ');
  }

  protected formatMecCellCount(heldInAoi: number | null, totalInAoi: number | null): string {
    if (heldInAoi === null || totalInAoi === null) {
      return this.translate.instant('analysis.common.valueUnavailable');
    }
    return `${this.formatCustomMecAreaKm2(heldInAoi)} / ${this.formatCustomMecAreaKm2(totalInAoi)}`;
  }

  protected formatMecPlanningCellAmount(value: number | null): string {
    if (value === null) {
      return this.translate.instant('analysis.common.valueUnavailable');
    }
    return this.formatCustomMecAreaKm2(value);
  }

  protected getMecCoverageTotal(row: MecCoverageRow): number {
    if (this.isCustomMecState()) {
      return row.solutionCoveragePercent ?? -1;
    }
    return (row.preExistingPercent ?? 0) + (row.newPrioritizrPercent ?? 0);
  }

  protected getMecCategoryCount(config: MecBreakdownConfig): number {
    if (this.hasMecDataFor(config)) {
      return this.getRealMecCoverageRows(config).length;
    }
    return this.canUseMecDummyData() ? config.count : this.getClassificationLabels(config).length;
  }

  protected readonly mecExistingColor = computed(() => this.existingProtectedColor() || '#2563eb');
  protected readonly mecAdditionalColor = computed(() => this.solutionColor() || '#16a34a');

  protected aoiVal(dummyValue: string): string {
    return this.fillDummyAoiMetrics() ? dummyValue : '--';
  }

  protected getAoiMetricValue(metricId: string, fallbackWhenMissing = '--'): string {
    const metric = this.aoiMetricsById().get(metricId);
    if (isDisplayableMetricValue(metric)) {
      return this.formatMetricForPanel(metric);
    }
    if (this.fillDummyAoiMetrics()) {
      return fallbackWhenMissing;
    }
    return '--';
  }

  protected hasDisplayableAoiMetric(metricId: string): boolean {
    return isDisplayableMetricValue(this.aoiMetricsById().get(metricId));
  }

  protected shouldShowAoiCarbonMetric(metricId: CustomPolygonMetricId): boolean {
    if (!this.isSirapScopedSolution()) {
      return true;
    }
    if (SIRAP_CUSTOM_AOI_EXCLUDED_METRIC_IDS.has(metricId)) {
      return false;
    }
    return this.aoiMetricsById().get(metricId)?.status !== 'not_applicable';
  }

  protected getAoiUnitFallback(value: number, unit: string): string {
    return this.appendUnit(this.formatNumber(value, this.metricNumberFormatMode(), 0, 1), unit);
  }

  protected getAoiMetricFullValue(metricId: string): string | null {
    const metric = this.aoiMetricsById().get(metricId);
    if (isDisplayableMetricValue(metric)) {
      const compactValue = this.formatMetricForPanel(metric);
      const fullValue = this.formatMetricForPanel(metric, 'full');
      return compactValue === fullValue ? null : fullValue;
    }
    return null;
  }

  protected getAoiMetricStatus(metricId: string): string {
    const metric = this.aoiMetricsById().get(metricId);
    if (!isDisplayableMetricValue(metric)) {
      return '--';
    }
    return this.metricPartialNote(metric);
  }

  protected getAoiMetricPercent(metricId: string, fallbackWhenMissing = 0): number {
    const percent = displayableMetricValue(this.aoiMetricsById().get(metricId));
    if (percent !== null) {
      return Math.max(0, Math.min(100, percent));
    }
    return this.fillDummyAoiMetrics() ? fallbackWhenMissing : 0;
  }

  private buildAoiLandUseBars(
    mode: 'live' | 'dummy',
    metricsById: Map<string, MetricValue> = this.aoiMetricsById(),
    metricKind: 'selectedShare' | 'ofAoi' = 'selectedShare',
  ): AoiLandUseBar[] {
    return this.aoiLandUseBaseBars.map((bar) => {
      const metricId = metricKind === 'ofAoi' ? bar.ofAoiMetricId : bar.metricId;
      if (mode === 'dummy') {
        return {
          id: bar.id,
          metricId,
          label: this.localizedText(bar.labelKey),
          percent: bar.dummyPercent,
          displayValue: `${bar.dummyPercent}%`,
          color: bar.color,
        };
      }

      const metric = metricsById.get(metricId);
      const livePercent = displayableMetricValue(metric);
      return {
        id: bar.id,
        metricId,
        label: this.localizedText(bar.labelKey),
        percent: livePercent === null ? 0 : Math.max(0, Math.min(100, livePercent)),
        displayValue: isDisplayableMetricValue(metric) ? this.formatMetricForPanel(metric) : '--',
        color: bar.color,
      };
    });
  }

  private getAoiOverlapPercent(metricId: string): number | null {
    const metricsById = this.aoiMetricsById();
    return calculateOverlapPercent(
      displayableMetricValue(metricsById.get(metricId)),
      displayableMetricValue(metricsById.get('priority_area_in_region')),
    );
  }

  protected getAoiPriorityAreaPercentBarWidth(): number {
    const percent = this.calculateAoiPriorityAreaPercent();
    if (percent !== null) {
      return percent;
    }
    return this.fillDummyAoiMetrics() ? 45 : 0;
  }

  protected getAoiPriorityAreaPercentValue(): string {
    const percent = this.calculateAoiPriorityAreaPercent();
    if (percent !== null) {
      return this.appendUnit(this.formatNumber(percent, this.metricNumberFormatMode(), 0, 1), '%');
    }
    return this.fillDummyAoiMetrics() ? '45%' : '--';
  }

  protected getAoiPriorityAreaPercentFullValue(): string | null {
    const percent = this.calculateAoiPriorityAreaPercent();
    if (percent === null) {
      return null;
    }

    const compactValue = this.getAoiPriorityAreaPercentValue();
    const fullValue = this.appendUnit(this.formatNumber(percent, 'full', 0, 1), '%');
    return compactValue === fullValue ? null : fullValue;
  }

  protected getAoiEcosystemLegendValue(segmentId: string, fallbackWhenMissing = '--'): string {
    const metricIdBySegmentId: Record<string, string> = {
      ecosystems: 'ecosystem_coverage',
      paramo: 'ecosystem_coverage_paramo',
      'dry-forest': 'ecosystem_coverage_dry_forest',
      wetlands: 'ecosystem_coverage_wetlands',
      mangroves: 'mangrove_coverage',
    };
    const metricId = metricIdBySegmentId[segmentId];
    if (!metricId) {
      return this.fillDummyAoiMetrics() ? fallbackWhenMissing : '--';
    }
    return this.getAoiMetricValue(metricId, fallbackWhenMissing);
  }

  protected aoiSpeciesBarWidth(count: number | null): number {
    if (count === null) {
      return 0;
    }

    const maxCount = this.aoiBiodiversityMaxCount();
    if (maxCount <= 0) {
      return 0;
    }

    // Keep headroom so the largest bar reads as "relative max", not "100% complete".
    const maxVisualFillPercent = 85;
    return (count / maxCount) * maxVisualFillPercent;
  }

  protected aoiSpeciesBarColor(speciesId: string): string {
    const paletteId = this.chartPaletteId();
    const palette = this.chartPalette().colors;
    const fallbackColor = palette[0] ?? '#64748b';
    const slot = this.aoiSpeciesColorSlotByPalette[paletteId]?.[speciesId];
    if (slot === undefined) {
      return fallbackColor;
    }
    return palette[slot] ?? fallbackColor;
  }

  protected isComparisonSectionExpanded(sectionId: ComparisonSectionId): boolean {
    return this.comparisonSectionExpanded()[sectionId];
  }

  protected toggleComparisonSection(sectionId: ComparisonSectionId): void {
    this.comparisonSectionExpanded.update((state) => ({
      ...state,
      [sectionId]: !state[sectionId],
    }));
  }

  @HostListener('document:keydown.escape')
  protected closeComparisonCandidateEditMenuOnEscape(): void {
    this.closeComparisonCandidateEditMenu();
  }

  @HostListener('document:click', ['$event'])
  protected closeComparisonCandidateEditMenuOnOutsideClick(event: MouseEvent): void {
    if (!this.isComparisonCandidateEditMenuOpen()) {
      return;
    }

    const target = event.target;
    if (!(target instanceof Node)) {
      return;
    }

    const editWrap = document.getElementById('right-sidebar-comparison-candidate-edit-wrap');
    if (editWrap?.contains(target)) {
      return;
    }

    this.closeComparisonCandidateEditMenu();
  }

  protected openComparisonSolutionFinder(): void {
    this.closeComparisonCandidateEditMenu();
    this.isComparisonCandidateNameEditing.set(false);
    this.appState.openSolutionFinder('comparison-candidate');
    this.appState.setRightSidebarMode('comparison');
  }

  protected selectComparisonCandidateFromCard(): void {
    if (!this.comparisonSolution()) {
      this.openComparisonSolutionFinder();
    }
  }

  protected toggleComparisonCandidateEditMenu(event: MouseEvent): void {
    event.stopPropagation();
    this.isComparisonCandidateEditMenuOpen.update((open) => !open);
  }

  protected closeComparisonCandidateEditMenu(): void {
    this.isComparisonCandidateEditMenuOpen.set(false);
  }

  protected chooseComparisonCandidateChange(): void {
    this.closeComparisonCandidateEditMenu();
    this.openComparisonSolutionFinder();
  }

  protected chooseComparisonCandidateCustomName(): void {
    this.closeComparisonCandidateEditMenu();
    this.startComparisonCandidateNaming();
  }

  protected startComparisonCandidateNaming(): void {
    this.comparisonCandidateNameDraft.set(this.appState.comparisonSolutionLabel$() ?? '');
    this.isComparisonCandidateNameEditing.set(true);
  }

  protected setComparisonCandidateNameDraft(value: string): void {
    this.comparisonCandidateNameDraft.set(value);
  }

  protected saveComparisonCandidateName(): void {
    this.appState.labelComparisonSolution(this.comparisonCandidateNameDraft());
    this.isComparisonCandidateNameEditing.set(false);
  }

  protected cancelComparisonCandidateNaming(): void {
    this.isComparisonCandidateNameEditing.set(false);
  }

  protected getComparisonActionLabelKey(): string {
    return this.comparisonSolution()
      ? 'analysis.comparison.actions.change'
      : 'analysis.comparison.actions.select';
  }

  protected isComparisonVisualizationModeSelected(mode: ComparisonVisualizationMode): boolean {
    return this.comparisonVisualizationMode() === mode;
  }

  protected selectComparisonVisualizationMode(mode: ComparisonVisualizationMode): void {
    this.appState.setComparisonVisualizationMode(mode);
  }

  private formatNumber(
    value: number,
    mode: MetricNumberFormatMode,
    minimumFractionDigits: number,
    maximumFractionDigits: number,
  ): string {
    return formatPresentedNumber(
      value,
      this.metricFormatOptions(mode),
      minimumFractionDigits,
      maximumFractionDigits,
    );
  }

  private appendUnit(value: string, unit: string | null): string {
    return appendMetricUnit(value, unit);
  }

  private formatAreaValue(
    valueKm2: number,
    mode: MetricNumberFormatMode = this.metricNumberFormatMode(),
  ): string {
    return formatAreaMetricValue(valueKm2, this.metricFormatOptions(mode));
  }

  private formatAreaWithContextShare(
    areaKm2: number,
    contextAreaKm2: number | null,
    mode: MetricNumberFormatMode = this.metricNumberFormatMode(),
  ): string {
    const area = this.formatAreaValue(areaKm2, mode);
    if (contextAreaKm2 === null || contextAreaKm2 <= 0) {
      return area;
    }

    const percent = Math.max(0, Math.min(100, (areaKm2 / contextAreaKm2) * 100));
    const maxFractionDigits = mode === 'full' ? 2 : 1;
    return `${area} (${this.appendUnit(
      this.formatNumber(percent, mode, 0, maxFractionDigits),
      '%',
    )})`;
  }

  private areaUnitLabel(unit: AreaDisplayUnit): string {
    return areaUnitLabel(unit);
  }

  private formatMetricForPanel(
    metric: MetricValue,
    mode: MetricNumberFormatMode = this.metricNumberFormatMode(),
  ): string {
    return formatPanelMetric(metric, this.metricFormatOptions(mode));
  }

  private formatOverviewMetricForPanel(
    metric: MetricValue,
    mode: MetricNumberFormatMode = this.metricNumberFormatMode(),
  ): string {
    const referenceValue = formatSpeciesReferenceValue(metric, this.metricFormatOptions(mode));
    if (referenceValue) {
      return referenceValue;
    }
    return metric.metricId === 'species_groups_protected'
      ? formatSpeciesGroupsProtectedValue(metric, this.metricFormatOptions(mode))
      : this.formatMetricForPanel(metric, mode);
  }

  private formatOverviewMetricUnitForPanel(metric: MetricValue): string {
    return (
      formatSpeciesReferenceUnit(metric, (key, params) => this.translate.instant(key, params)) ?? ''
    );
  }

  private formatOverviewMetricReferenceSplit(metric: MetricValue): SpeciesReferenceSplit | null {
    return formatSpeciesReferenceSplit(
      metric,
      this.metricFormatOptions('compact'),
      this.metricFormatOptions('full'),
    );
  }

  private metricFormatOptions(mode: MetricNumberFormatMode): MetricFormatOptions {
    return {
      areaUnit: this.areaDisplayUnit(),
      locale: this.appLocale.locale(),
      mode,
    };
  }

  private getAoiBiodiversityScale(aoiId: string): number {
    const mod = aoiId.length % 4;
    return [0.9, 1, 1.1, 1.2][mod] ?? 1;
  }

  private calculateAoiPriorityAreaPercent(): number | null {
    const selectedAoiAreaKm2 = this.resolveSelectedAoiAreaKm2();
    const priorityAreaKm2 = displayableMetricValue(
      this.aoiMetricsById().get('priority_area_in_region'),
    );
    if (selectedAoiAreaKm2 === null || priorityAreaKm2 === null) {
      return null;
    }

    const percent = (priorityAreaKm2 / selectedAoiAreaKm2) * 100;
    return Math.max(0, Math.min(100, percent));
  }

  private resolveSelectedAoiAreaKm2(): number | null {
    const selectedAoiAreaKm2 = this.selectedAoi()?.areaKm2;
    if (
      selectedAoiAreaKm2 !== undefined &&
      Number.isFinite(selectedAoiAreaKm2) &&
      selectedAoiAreaKm2 > 0
    ) {
      return selectedAoiAreaKm2;
    }

    const customAreaKm2 = displayableMetricValue(this.aoiMetricsById().get('area'));
    return customAreaKm2 !== null && customAreaKm2 > 0 ? customAreaKm2 : null;
  }

  private resolveMecCandidateAreaKm2(): number | null {
    if (this.isCustomAoiSelected()) {
      return null;
    }

    const areaKm2 = displayableMetricValue(this.aoiMetricsById().get('priority_area_in_region'));
    return areaKm2 !== null && areaKm2 >= 0 ? areaKm2 : null;
  }

  private buildMecRequest(
    solution: Solution | null,
    aoi: AOI | null,
    customGeometry: CustomPolygonMetricsGeometry | null,
  ): MecRequest {
    if (!aoi) {
      return { key: 'unavailable:no-selection', kind: 'unavailable', reason: 'no-selection' };
    }

    const catalogSolution = solution ? this.findActiveCatalogSolution(solution) : null;
    const metadataDomain = solution?.metadata?.['domain'];
    if (solution && (catalogSolution?.domain === 'marine' || metadataDomain === 'marine')) {
      return {
        key: `unavailable:marine-solution:${solution.id}`,
        kind: 'unavailable',
        reason: 'marine-solution',
      };
    }

    if (aoi.type === 'custom') {
      if (!customGeometry) {
        return {
          key: `unavailable:custom-aoi:${aoi.id}`,
          kind: 'unavailable',
          reason: 'custom-aoi',
        };
      }
      const solutionId = solution ? this.resolveMetricsSolutionId(solution) : null;
      if (solution && !solutionId) {
        return { key: 'unavailable:no-url', kind: 'unavailable', reason: 'no-url' };
      }
      return {
        key: `${solutionId ?? 'no-solution'}|custom|${JSON.stringify(customGeometry)}`,
        kind: 'custom-load',
        ...(solutionId ? { solutionId } : {}),
        geometry: customGeometry,
      };
    }

    if (!solution) {
      return { key: 'unavailable:no-selection', kind: 'unavailable', reason: 'no-selection' };
    }
    const solutionId = this.resolveMetricsSolutionId(solution);
    const boundaryProvenanceKey = [
      aoi.boundarySourceLayerKey ?? 'missing-layer',
      aoi.boundarySourceId ?? 'missing-source',
      aoi.boundaryGeometrySelection ?? 'missing-selection',
    ].join(':');
    if (aoi.type === 'sirap' && !isWholeMetricCompatibleSirapAoi(aoi)) {
      return {
        key: `unavailable:partial-sirap:${aoi.id}:${boundaryProvenanceKey}`,
        kind: 'unavailable',
        reason: 'partial-sirap',
      };
    }

    const geographyLevel = aoiTypeToGeographyLevel(aoi.type);
    if (!solutionId || !geographyLevel) {
      return { key: 'unavailable:no-url', kind: 'unavailable', reason: 'no-url' };
    }

    return {
      key: [solutionId, geographyLevel, aoi.id, aoi.name, boundaryProvenanceKey].join('|'),
      kind: 'load',
      solutionId,
      geographyLevel,
      aoi,
    };
  }

  private loadKnownAoiMesaDocument(request: Extract<MecRequest, { kind: 'load' }>): void {
    this.mesaEcosystemCoverage
      .load(request.solutionId, request.geographyLevel)
      .pipe(take(1), takeUntilDestroyed(this.destroyRef))
      .subscribe((result) => {
        const current = this.buildMecRequest(
          this.activeSolution(),
          this.selectedAoi(),
          this.customAoiGeometry(),
        );
        if (current.kind !== 'load' || current.key !== request.key) {
          return;
        }
        this.knownAoiMesaEcosystemDocument.set(result.status === 'loaded' ? result.document : null);
        this.loadKnownAoiMesaRegionDocument(request);
      });
  }

  private loadKnownAoiMesaRegionDocument(request: Extract<MecRequest, { kind: 'load' }>): void {
    if (!this.knownAoiMesaEcosystemDocument()?.planningCellAreaKm2) {
      return;
    }
    this.mesaEcosystemCoverage
      .load(request.solutionId, 'siraps')
      .pipe(take(1), takeUntilDestroyed(this.destroyRef))
      .subscribe((result) => {
        if (this.knownAoiMesaEcosystemDocument()?.solutionId === request.solutionId) {
          this.knownAoiMesaRegionDocument.set(result.status === 'loaded' ? result.document : null);
        }
      });
  }

  private loadKnownAoiMecDocuments(request: Extract<MecRequest, { kind: 'load' }>): Observable<{
    selected: MecMetricsLoadResult;
    national: MecCompactDocument | null;
  }> {
    const selected = this.mecMetrics.loadMecMetrics(request.solutionId, request.geographyLevel);
    if (!this.knownAoiCoverageMetricsV2()) {
      return selected.pipe(map((result) => ({ selected: result, national: null })));
    }

    const referenceGeography: GeographyLevel = this.isSirapScopedSolution() ? 'siraps' : 'national';
    return forkJoin({
      selected,
      national: this.mecMetrics
        .loadMecMetrics(request.solutionId, referenceGeography)
        .pipe(map((result) => (result.status === 'loaded' ? result.document : null))),
    }).pipe(map(({ selected: result, national }) => ({ selected: result, national })));
  }

  private toMecPanelState(
    result: MecMetricsLoadResult,
    aoi: AOI,
    nationalDocument: MecCompactDocument | null,
  ): MecPanelState {
    if (result.status === 'unavailable') {
      return { status: 'unavailable', reason: 'no-url' };
    }
    if (result.status === 'error') {
      return { status: 'error', error: result.error };
    }

    const scopeIndex = resolveMecScopeIndex(result.document, aoi);
    const sirapId = this.findActiveCatalogSolution(this.activeSolution())?.sirapId;
    const referenceScopeIndex =
      this.isSirapScopedSolution() && nationalDocument && sirapId
        ? nationalDocument.scopeCatalog.findIndex(([scopeId]) => scopeId === sirapId)
        : 0;
    return scopeIndex === null
      ? { status: 'scope-missing', document: result.document }
      : {
          status: 'loaded',
          document: result.document,
          scopeIndex,
          nationalDocument,
          referenceScopeIndex: referenceScopeIndex >= 0 ? referenceScopeIndex : 0,
        };
  }

  private getRealMecCoverageRows(config: MecBreakdownConfig): MecCoverageRow[] {
    return this.mecCoverageRowsByView().get(config.view as MecViewId) ?? [];
  }

  private getClassificationLabels(config: MecBreakdownConfig): string[] {
    const summarySection = this.ecosystemClassificationSummary()?.classifications.find(
      (section) => section.view === config.view,
    );
    if (summarySection) {
      return summarySection.values.map((value) => value.label);
    }
    return this.fillDummyAoiMetrics() ? config.dummyItems.map((item) => item.label) : [];
  }

  private compareMecCoverageRows(a: MecCoverageRow, b: MecCoverageRow): number {
    switch (this.mecSortId()) {
      case 'name':
        return a.label.localeCompare(b.label, this.appLocale.locale());
      case 'composition':
        return (b.ecosystemAreaKm2 ?? -1) - (a.ecosystemAreaKm2 ?? -1);
      case 'national':
        return (b.nationalClassPercent ?? -1) - (a.nationalClassPercent ?? -1);
      case 'existing':
        return (b.preExistingPercent ?? -1) - (a.preExistingPercent ?? -1);
      case 'additional':
        return (b.newPrioritizrPercent ?? -1) - (a.newPrioritizrPercent ?? -1);
      default:
        return this.getMecCoverageTotal(b) - this.getMecCoverageTotal(a);
    }
  }

  private isLoadedMecV2(): boolean {
    const state = this.mecPanelState();
    return state.status === 'loaded' && isMecCompactV2Document(state.document);
  }

  private canUseMecDummyData(): boolean {
    return this.fillDummyAoiMetrics() && !this.isCustomAoiSelected();
  }

  private loadEcosystemClassificationSummary(): void {
    if (!this.http) {
      this.ecosystemClassificationSummaryError.set(true);
      return;
    }
    this.ecosystemClassificationSummaryLoading.set(true);
    this.http
      .get<EcosystemClassificationSummary>(ECOSYSTEM_CLASSIFICATION_SUMMARY_URL)
      .pipe(
        catchError(() => {
          this.ecosystemClassificationSummaryError.set(true);
          return of(null);
        }),
        finalize(() => this.ecosystemClassificationSummaryLoading.set(false)),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((summary) => this.ecosystemClassificationSummary.set(summary));
  }

  private buildDonutGradient(): string {
    const legend = this.aoiEcosystemLegend();
    const slices: string[] = [];
    let start = 0;

    for (const segment of legend) {
      const end = start + segment.percent;
      slices.push(`${segment.color} ${start}% ${end}%`);
      start = end;
    }

    return `conic-gradient(${slices.join(', ')})`;
  }

  private getGreenPaletteSlot(): number {
    return this.aoiSpeciesColorSlotByPalette[this.chartPaletteId()]?.['plants'] ?? 0;
  }

  private static readonly BIODIVERSITY_TAXA_LABEL_KEYS: Record<string, string> = {
    mammals: 'analysis.aoi.biodiversityTaxa.mammals',
    birds: 'analysis.aoi.biodiversityTaxa.birds',
    amphibians: 'analysis.aoi.biodiversityTaxa.amphibians',
    reptiles: 'analysis.aoi.biodiversityTaxa.reptiles',
    plants: 'analysis.aoi.biodiversityTaxa.plants',
  };

  protected localizedTaxonGroupLabel(value: string | null | undefined, fallback?: string): string {
    if (!value) {
      return fallback ?? '';
    }

    const labelKey = PanelSwitcherComponent.BIODIVERSITY_TAXA_LABEL_KEYS[value.toLowerCase()];
    return labelKey ? this.localizedText(labelKey, fallback ?? value) : (fallback ?? value);
  }

  private buildSpeciesSecondaryLabel(
    taxonGroup: string | null,
    iucnStatus: string | null,
  ): string | null {
    const parts = [
      taxonGroup ? this.localizedTaxonGroupLabel(taxonGroup) : null,
      iucnStatus,
    ].filter(Boolean);
    return parts.length > 0 ? parts.join(' \u00b7 ') : null;
  }

  private getAoiEcosystemLabel(segmentId: string, fallback: string): string {
    const keyById: Record<string, string> = {
      ecosystems: 'analysis.aoi.ecosystemLegend.ecosystems',
      paramo: 'analysis.aoi.ecosystemLegend.paramo',
      'dry-forest': 'analysis.aoi.ecosystemLegend.dryForest',
      wetlands: 'analysis.aoi.ecosystemLegend.wetlands',
      mangroves: 'analysis.aoi.ecosystemLegend.mangroves',
    };
    const key = keyById[segmentId];
    return key ? this.localizedText(key, fallback) : fallback;
  }

  private localizedText(key: string, fallback = key): string {
    this.appLocale.locale();
    return this.translate.instant(key) || fallback;
  }

  private buildOverviewMetricsCsvRows(): MetricsCsvRow[] {
    const solutionName =
      this.activeScenarioName() ?? this.localizedText('analysis.exports.context.currentScenario');

    const buildRows = (
      sectionKey: string,
      entries: OverviewMetricDisplayEntry[],
    ): MetricsCsvRow[] => {
      const section = this.localizedText(sectionKey);
      return entries.map((entry) =>
        this.buildMetricsCsvRow({
          context: solutionName,
          section,
          metricId: entry.id,
          metric: this.localizedText(entry.labelKey),
          description: this.localizedText(entry.descriptionKey),
          value: entry.fullValue && entry.fullValue !== entry.value ? entry.fullValue : entry.value,
          unit: entry.unit === '--' ? '' : entry.unit,
          status: entry.unavailable
            ? this.localizedText('analysis.common.valueUnavailable')
            : this.localizedText('analysis.status.ready'),
        }),
      );
    };

    return [
      ...buildRows('analysis.overview.sections.conservationGains', this.overviewGainMetrics()),
      ...buildRows(
        'analysis.overview.sections.ecosystemServices',
        this.overviewEcosystemServicesMetrics(),
      ),
      ...buildRows('analysis.overview.sections.costsAndTradeoffs', this.overviewCostMetrics()),
    ];
  }

  private buildAoiMetricsCsvRows(): MetricsCsvRow[] {
    const aoi = this.selectedAoi();
    const context = aoi?.name ?? this.localizedText('analysis.exports.context.selectedAoi');
    const section = this.localizedText('analysis.modes.aoi');
    const realRows = this.aoiMetrics().map((metric) =>
      this.buildMetricValueCsvRow(metric, context, section),
    );

    return realRows;
  }

  private buildComparisonMetricsCsvRows(): MetricsCsvRow[] {
    const baselineName = this.comparisonBaselineName();
    const candidateName = this.comparisonCandidateName();
    const context = `${baselineName} ${this.localizedText('analysis.exports.context.versus')} ${candidateName}`;
    const readyStatus = this.localizedText('analysis.status.ready');
    const unavailableStatus = this.localizedText('analysis.common.valueUnavailable');
    const spatialRows = this.spatialOverlapEntries().map((entry) =>
      this.buildMetricsCsvRow({
        context,
        section: this.localizedText('analysis.comparison.spatialOverlapKicker'),
        metricId: entry.id,
        metric: this.localizedText(entry.labelKey),
        description: this.localizedText(entry.descriptionKey),
        value: entry.fullValue && entry.fullValue !== entry.value ? entry.fullValue : entry.value,
        status: readyStatus,
      }),
    );
    const tableRows = this.comparisonSections().flatMap((section) =>
      section.metrics.map((metric) =>
        this.buildMetricsCsvRow({
          context,
          section: this.localizedText(section.titleKey),
          metricId: metric.id,
          metric: this.localizedText(metric.labelKey),
          description: this.localizedText(metric.descriptionKey),
          baselineValue:
            metric.baselineFull && metric.baselineFull !== metric.baseline
              ? metric.baselineFull
              : metric.baseline,
          candidateValue:
            metric.candidateFull && metric.candidateFull !== metric.candidate
              ? metric.candidateFull
              : metric.candidate,
          difference:
            metric.deltaFull && metric.deltaFull !== metric.delta ? metric.deltaFull : metric.delta,
          status: metric.unavailable ? unavailableStatus : readyStatus,
        }),
      ),
    );

    return [...spatialRows, ...tableRows];
  }

  private buildMetricValueCsvRow(
    metric: MetricValue,
    context: string,
    section: string,
  ): MetricsCsvRow {
    const value = isDisplayableMetricValue(metric)
      ? this.formatMetricForPanel(metric, 'full')
      : this.localizedText('analysis.common.valueUnavailable');

    return this.buildMetricsCsvRow({
      context,
      section,
      metricId: metric.metricId,
      metric: this.localizedText(metric.labelKey, metric.metricId),
      value,
      unit: getMetricDisplayUnit(metric, this.areaDisplayUnit()) ?? '',
      status: this.localizedText(this.getStatusKey(metric.status), metric.status),
      source: metric.source,
      notes: metric.notes ?? '',
    });
  }

  private buildMetricsCsvRow(values: {
    context?: string;
    section?: string;
    metricId?: string;
    metric?: string;
    description?: string;
    value?: string;
    unit?: string;
    baselineValue?: string;
    candidateValue?: string;
    difference?: string;
    status?: string;
    source?: string;
    notes?: string;
  }): MetricsCsvRow {
    return [
      values.metric ?? '',
      values.description ?? '',
      values.value ?? '',
      values.unit ?? '',
      values.baselineValue ?? '',
      values.candidateValue ?? '',
      values.difference ?? '',
    ];
  }

  private buildOverviewCsvMetadata(): MetricsCsvPreamble {
    const preamble = this.buildBaseCsvPreamble('overview');

    this.appendSolutionInputsMetadata(preamble, this.activeSolution(), {
      scenario: 'analysis.exports.metadata.scenarioName',
    });

    return preamble;
  }

  private buildAoiCsvMetadata(): MetricsCsvPreamble {
    const aoi = this.selectedAoi();
    const preamble = this.buildBaseCsvPreamble('aoi');

    this.appendSolutionInputsMetadata(preamble, this.activeSolution(), {
      scenario: 'analysis.exports.metadata.scenarioName',
    });

    if (aoi) {
      preamble.exportDetails.push([
        this.localizedText('analysis.exports.metadata.aoiName'),
        aoi.name,
      ]);
      preamble.exportDetails.push([
        this.localizedText('analysis.exports.metadata.aoiType'),
        aoi.subtype || this.localizedText(`analysis.aoi.types.${aoi.type}`, aoi.type),
      ]);

      if (aoi.type === 'sirap') {
        preamble.exportDetails.push([
          this.localizedText('analysis.exports.metadata.sirapScope'),
          this.localizedText('analysis.aoi.scopeFull'),
        ]);
      }
    }

    return preamble;
  }

  private buildComparisonCsvMetadata(): MetricsCsvPreamble {
    const preamble = this.buildBaseCsvPreamble('comparison');

    this.appendSolutionInputsMetadata(preamble, this.activeSolution(), {
      scenario: 'analysis.exports.metadata.baselineScenario',
      stepPrefix: 'analysis.exports.metadata.baselinePrefix',
    });
    this.appendSolutionInputsMetadata(preamble, this.comparisonSolution(), {
      scenario: 'analysis.exports.metadata.candidateScenario',
      stepPrefix: 'analysis.exports.metadata.candidatePrefix',
    });

    return preamble;
  }

  private buildCsvMetadataEntry(labelKey: string, value: string): CsvMetadataRow {
    return [this.localizedText(labelKey), value];
  }

  private buildCsvMetadataExportTypeEntry(exportType: MetricsCsvExportScope): CsvMetadataRow {
    return this.buildCsvMetadataEntry(
      'analysis.exports.metadata.exportType',
      this.localizedText(`analysis.exports.metadata.exportTypes.${exportType}`),
    );
  }

  private buildBaseCsvPreamble(exportType: MetricsCsvExportScope): MetricsCsvPreamble {
    return {
      exportDetails: [
        this.buildCsvMetadataExportTypeEntry(exportType),
        this.buildCsvMetadataEntry(
          'analysis.exports.metadata.exportedAt',
          new Date().toISOString(),
        ),
        this.buildCsvMetadataEntry(
          'analysis.exports.metadata.areaUnit',
          this.getAreaDisplayUnitLabel(this.areaDisplayUnit()),
        ),
      ],
      scenarioInputs: [],
    };
  }

  private appendSolutionInputsMetadata(
    preamble: MetricsCsvPreamble,
    solution: Solution | null,
    labelKeys: {
      scenario: string;
      stepPrefix?: string;
    },
  ): void {
    if (!solution) {
      return;
    }

    preamble.exportDetails.push([this.localizedText(labelKeys.scenario), solution.name]);

    const scenario = this.getScenarioFromSolution(solution);
    if (!scenario) {
      return;
    }

    const stepPrefix = labelKeys.stepPrefix ? `${this.localizedText(labelKeys.stepPrefix)}: ` : '';

    for (const target of this.buildScenarioTargetMetadata(scenario)) {
      preamble.scenarioInputs.push([
        `${stepPrefix}${this.localizedText('analysis.exports.metadata.whatToProtect')}`,
        target.label,
        `${target.coveragePercent}%`,
      ]);
    }

    const includes = this.buildScenarioIncludedAreaSelections(scenario);
    for (const include of includes) {
      preamble.scenarioInputs.push([
        `${stepPrefix}${this.localizedText('analysis.exports.metadata.includedAreas')}`,
        include.label,
        include.selection,
      ]);
    }

    preamble.scenarioInputs.push([
      `${stepPrefix}${this.localizedText('analysis.exports.metadata.costs')}`,
      this.getScenarioCostLabel(scenario),
      this.localizedText('analysis.exports.metadata.selected'),
    ]);
  }

  private buildScenarioTargetMetadata(
    scenario: CatalogSolution,
  ): { label: string; coveragePercent: number }[] {
    const targets = new Map<string, { label: string; coveragePercent: number }>();
    const targetFeatureSet = this.normalizeManifestToken(
      scenario.finderInputs.targetFeatureSet ?? '',
    );
    const targetTypes = getSolutionTargetTypes(scenario, { inferFromName: true });

    if (targetTypes.has('ecosystems')) {
      targets.set('ecosystems', {
        label: this.localizedText('solutionControls.finder.step1.ecosystemsLabel'),
        coveragePercent:
          getSolutionTargetLevel(scenario, 'ecosystems') ?? scenario.ecosystemTargets,
      });
    }

    if (targetTypes.has('strategic-ecosystems')) {
      targets.set('strategic-ecosystems', {
        label: this.localizedText('solutionControls.finder.step1.strategicEcosystemsLabel'),
        coveragePercent:
          getSolutionTargetLevel(scenario, 'strategic-ecosystems') ?? scenario.ecosystemTargets,
      });
    }

    if (targetTypes.has('species-richness')) {
      targets.set('species-richness', {
        label: this.localizedText('solutionControls.finder.step1.speciesRichnessLabel'),
        coveragePercent:
          getSolutionTargetLevel(scenario, 'species-richness') ?? scenario.ecosystemTargets,
      });
    }

    for (const rawTargetId of scenario.finderInputs.targetFeatureIds) {
      const normalizedTargetId = this.normalizeManifestToken(rawTargetId);
      if (
        normalizedTargetId === 'ecosistemas' ||
        normalizedTargetId === 'strategic-ecosystems' ||
        normalizedTargetId === 'species-richness' ||
        ['paramos', 'bosque-seco', 'wetlands', 'mangroves'].includes(normalizedTargetId)
      ) {
        continue;
      }

      targets.set(normalizedTargetId, {
        label: this.getLayerLabel(rawTargetId) ?? this.humanizeManifestToken(rawTargetId),
        coveragePercent: scenario.ecosystemTargets,
      });
    }

    if (targets.size === 0 && targetFeatureSet) {
      targets.set(targetFeatureSet, {
        label: this.humanizeManifestToken(targetFeatureSet),
        coveragePercent: scenario.ecosystemTargets,
      });
    }

    return [...targets.values()];
  }

  private buildScenarioIncludedAreaSelections(
    scenario: CatalogSolution,
  ): { label: string; selection: string }[] {
    const includes = getSolutionIncludeFlags(scenario, scenario.constraints);
    const selections = [
      {
        key: 'runap',
        label: this.localizedText('solutionControls.finder.step2a.alwaysRunapLabel'),
        selected: true,
        selection: this.localizedText('analysis.exports.metadata.alwaysApplied'),
      },
      {
        key: 'omec',
        label: this.localizedText('analysis.exports.metadata.omecs'),
        selected: includes.omecs,
        selection: this.localizedText('analysis.exports.metadata.selected'),
      },
      {
        key: 'comunidades',
        label: this.localizedText('analysis.exports.metadata.afroColombianTerritories'),
        selected: includes.comunidades,
        selection: this.localizedText('analysis.exports.metadata.selected'),
      },
      {
        key: 'resguardos',
        label: this.localizedText('analysis.exports.metadata.indigenousReserves'),
        selected: includes.resguardos,
        selection: this.localizedText('analysis.exports.metadata.selected'),
      },
    ];

    return selections
      .filter((selection) => selection.selected)
      .map(({ label, selection }) => ({ label, selection }));
  }

  private getScenarioSelectionLabel(id: string): string {
    const layerLabel = this.getLayerLabel(id);
    if (layerLabel) {
      return layerLabel;
    }

    const normalizedId = this.normalizeManifestToken(id);
    if (normalizedId.includes('runap')) {
      return this.localizedText('solutionControls.finder.step2a.alwaysRunapLabel');
    }
    if (normalizedId.includes('omec')) {
      return this.localizedText('solutionControls.finder.step2a.includeOmecsLabel');
    }
    if (normalizedId.includes('comunidades') || normalizedId === 'com') {
      return this.localizedText('solutionControls.finder.step2a.includeComunidadesLabel');
    }
    if (normalizedId.includes('resguardos') || normalizedId === 'res') {
      return this.localizedText('solutionControls.finder.step2a.includeResguardosLabel');
    }

    return this.humanizeManifestToken(id);
  }

  private getScenarioCostLabel(scenario: CatalogSolution): string {
    const costLayerId = scenario.finderInputs.costLayerId ?? scenario.inputLayerIds.cost;
    const layerLabel = costLayerId ? this.getLayerLabel(costLayerId) : null;
    if (layerLabel) {
      return layerLabel;
    }

    if (solutionCostMatchesChoice(scenario, 'carbon-opportunity')) {
      return this.localizedText('solutionControls.finder.step2b.carbonOpportunityLabel');
    }

    return this.localizedText('solutionControls.finder.step2b.humanFootprintLabel');
  }

  private getLayerLabel(layerId: string): string | null {
    const layer = this.solutionCatalog.getLayerById(layerId);
    if (!layer) {
      return null;
    }

    return resolveLayerLabel(layer.englishLabel, layer.spanishLabel, this.getLayerLocale());
  }

  private getLayerLocale(): LayerLocale {
    return this.appLocale.locale() === 'es' ? 'es' : 'en';
  }

  private normalizeManifestToken(value: string): string {
    return normalizeSolutionToken(value, { stripDiacritics: true });
  }

  private humanizeManifestToken(value: string): string {
    return value
      .replace(/[_-]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .replace(/\b\w/g, (character) => character.toUpperCase());
  }

  private downloadMetricsCsv(
    rows: MetricsCsvRow[],
    filename: string,
    preamble: MetricsCsvPreamble | null = null,
  ): void {
    const csvRows: string[][] = [];

    if (preamble) {
      csvRows.push([this.localizedText('analysis.exports.metadata.exportDetailsTitle')]);
      csvRows.push([
        this.localizedText('analysis.exports.metadata.field'),
        this.localizedText('analysis.exports.metadata.value'),
      ]);
      csvRows.push(...preamble.exportDetails);
      csvRows.push([]);

      if (preamble.scenarioInputs.length > 0) {
        csvRows.push([this.localizedText('analysis.exports.metadata.scenarioInputsTitle')]);
        csvRows.push([
          this.localizedText('analysis.exports.metadata.stepColumn'),
          this.localizedText('analysis.exports.metadata.selectionTypeColumn'),
          this.localizedText('analysis.exports.metadata.selectionColumn'),
        ]);
        csvRows.push(...preamble.scenarioInputs);
        csvRows.push([]);
      }
    }

    csvRows.push([this.localizedText('analysis.exports.metadata.metricsTitle')]);
    csvRows.push(this.getMetricsCsvColumns(), ...rows);
    const csvContent =
      '\uFEFF' +
      csvRows.map((row) => row.map((value) => this.escapeCsvValue(value)).join(',')).join('\r\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8' });
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = objectUrl;
    anchor.download = filename;
    anchor.click();
    URL.revokeObjectURL(objectUrl);
  }

  private getMetricsCsvColumns(): MetricsCsvRow {
    return [
      'analysis.exports.csvColumns.metric',
      'analysis.exports.csvColumns.description',
      'analysis.exports.csvColumns.value',
      'analysis.exports.csvColumns.unit',
      'analysis.exports.csvColumns.baselineValue',
      'analysis.exports.csvColumns.candidateValue',
      'analysis.exports.csvColumns.difference',
    ].map((key) => this.localizedText(key));
  }

  private escapeCsvValue(value: string): string {
    const escapedValue = value.replace(/"/g, '""');
    return /[",\r\n]/.test(escapedValue) ? `"${escapedValue}"` : escapedValue;
  }

  private buildCsvFilename(prefix: string, descriptor: string): string {
    const date = new Date().toISOString().slice(0, 10);
    const slug = this.slugifyFilename(descriptor);
    return `${prefix}-${slug}-${date}.csv`;
  }

  private slugifyFilename(value: string): string {
    const slug = value
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/[^a-z0-9]+/gi, '-')
      .replace(/^-+|-+$/g, '')
      .toLowerCase();

    return slug || 'metrics';
  }

  private getPaletteColorBySlot(slot: number): string {
    const palette = this.chartPalette().colors;
    return palette[slot] ?? palette[0] ?? '#64748b';
  }

  private withAlpha(hexColor: string, alpha: number): string {
    const normalized = hexColor.trim();
    if (!normalized.startsWith('#')) {
      return hexColor;
    }

    let hex = normalized.slice(1);
    if (hex.length === 3) {
      hex = hex
        .split('')
        .map((char) => `${char}${char}`)
        .join('');
    }

    if (hex.length !== 6) {
      return hexColor;
    }

    const red = Number.parseInt(hex.slice(0, 2), 16);
    const green = Number.parseInt(hex.slice(2, 4), 16);
    const blue = Number.parseInt(hex.slice(4, 6), 16);
    return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
  }

  private findActiveCatalogSolution(solution: Solution | null): CatalogSolution | null {
    const metadataSolutionId = solution?.metadata?.['solutionId'];
    const solutionId = typeof metadataSolutionId === 'string' ? metadataSolutionId : solution?.id;
    return solutionId ? this.solutionCatalog.getById(solutionId) : null;
  }

  private hasSpeciesGoalsArtifacts(aoi: AOI): boolean {
    const geographyLevel = aoiTypeToGeographyLevel(aoi.type);
    const urls = this.findActiveCatalogSolution(this.activeSolution())?.precomputedMetricUrls;
    return Boolean(
      geographyLevel && urls?.speciesGoalsCatalog && urls.speciesGoalsByGeography?.[geographyLevel],
    );
  }

  protected hasSirapMecCoverageBreakdown(): boolean {
    const urls = this.findActiveCatalogSolution(this.activeSolution())?.precomputedMetricUrls;
    return Boolean(this.isSirapScopedSolution() && urls?.mecV2ByGeography?.siraps);
  }

  private getScenarioFromSolution(solution: Solution | null): CatalogSolution | null {
    return this.findActiveCatalogSolution(solution);
  }

  private loadCustomAoiMetricBatch(
    geometry: CustomPolygonMetricsGeometry,
    metrics: CustomPolygonMetricId[],
    mode: CustomAoiMetricRequestMode,
    requestId: number,
  ): Observable<MetricValue[]> {
    const startedAt = Date.now();
    this.logCustomAoiRequestStart(requestId, mode, metrics);

    const requestPayload = {
      geometry,
      metrics,
      ...(this.activeSolutionId() ? { solution_id: this.activeSolutionId()! } : {}),
    };

    return this.api.getCustomPolygonMetrics(requestPayload).pipe(
      catchError((error: unknown) => {
        const fallbackMetrics = this.customAoiMetricsWithoutUnsupportedEndemic(
          mode,
          metrics,
          error,
        );
        if (!fallbackMetrics) {
          return throwError(() => error);
        }
        this.logCustomAoiRequestError(requestId, mode, startedAt, error);
        this.logCustomAoiRequestStart(requestId, mode, fallbackMetrics);
        return this.api.getCustomPolygonMetrics({
          ...requestPayload,
          metrics: fallbackMetrics,
        });
      }),
      map((response) => {
        const responseMetricKeys = Object.keys(response.metrics ?? {});
        this.logCustomAoiRequestSuccess(requestId, mode, startedAt, response, responseMetricKeys);

        if (response.status !== 'ok') {
          throw new Error(
            response.message ||
              this.translate.instant('analysis.aoi.customMetrics.statusReturned', {
                status: response.status,
              }),
          );
        }

        return this.mapCustomPolygonMetrics(response, mode);
      }),
      tap({
        error: (error: unknown) => this.logCustomAoiRequestError(requestId, mode, startedAt, error),
      }),
      finalize(() => this.logCustomAoiRequestFinalize(requestId, mode, startedAt)),
    );
  }

  private customAoiMetricsWithoutUnsupportedEndemic(
    mode: CustomAoiMetricRequestMode,
    metrics: CustomPolygonMetricId[],
    error: unknown,
  ): CustomPolygonMetricId[] | null {
    if (mode !== 'species' || this.getHttpErrorStatus(error) !== 422) {
      return null;
    }
    if (!metrics.includes('endemic_species_count')) {
      return null;
    }
    return metrics.filter((metricId) => metricId !== 'endemic_species_count');
  }

  private mapCustomPolygonMetrics(
    response: CustomPolygonMetricsResponse,
    mode: CustomAoiMetricRequestMode,
  ): MetricValue[] {
    if (response.status !== 'ok') {
      this.customAoiMetricsLoadFailed.set(true);
      this.customAoiMetricsMessage.set(
        response.message || this.translate.instant('analysis.aoi.customMetrics.unavailable'),
      );
      return [];
    }

    this.customAoiMetricsLoadFailed.set(false);
    this.customAoiMetricsMessage.set(response.message || null);
    const metrics = Object.entries(response.metrics ?? {}).map(([metricId, value]) =>
      this.buildCustomAoiMetricValue(metricId, value, `custom-polygon-api:${mode}`),
    );

    const selectedAoiAreaKm2 = this.selectedAoi()?.areaKm2;
    if (
      mode === 'fast' &&
      selectedAoiAreaKm2 !== undefined &&
      Number.isFinite(selectedAoiAreaKm2)
    ) {
      metrics.unshift(
        this.buildCustomAoiMetricValue('area', selectedAoiAreaKm2, 'custom-aoi-geometry'),
      );
    }

    return metrics;
  }

  private mergeCustomAoiMetricValues(
    baseMetrics: MetricValue[],
    nextMetrics: MetricValue[],
  ): MetricValue[] {
    const metricsById = new Map(baseMetrics.map((metric) => [metric.metricId, metric]));
    for (const metric of nextMetrics) {
      metricsById.set(metric.metricId, metric);
    }
    return Array.from(metricsById.values());
  }

  protected getCustomAoiSpeciesLoadingKey(): string {
    return resolveCustomAoiSpeciesLoadingKey(
      this.customAoiSpeciesLoadingStage(),
      this.customAoiBiodiversityEstimateBand(),
    );
  }

  protected retryCustomAoiSpeciesMetrics(): void {
    const geometry = this.customAoiGeometry();
    if (!geometry || this.isCustomAoiSpeciesMetricsLoading()) {
      return;
    }

    const requestId = this.customAoiMetricsRequestSequence;
    this.customAoiSpeciesMetricsLoadFailed.set(false);
    this.customAoiSpeciesMetricsMessage.set(null);
    this.isCustomAoiSpeciesMetricsLoading.set(true);
    this.startCustomAoiSpeciesLoadingStages();

    this.loadCustomAoiMetricBatch(
      geometry,
      this.resolveCustomAoiMetricIds('species'),
      'species',
      requestId,
    )
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (speciesMetrics) => {
          if (requestId === this.customAoiMetricsRequestSequence) {
            this.customAoiMetrics.set(
              this.mergeCustomAoiMetricValues(this.customAoiMetrics(), speciesMetrics),
            );
          }
        },
        error: (error: unknown) => {
          if (requestId === this.customAoiMetricsRequestSequence) {
            this.customAoiSpeciesMetricsLoadFailed.set(true);
            this.customAoiSpeciesMetricsMessage.set(this.getCustomAoiErrorMessage(error));
            this.finishCustomAoiSpeciesRetry();
          }
        },
        complete: () => {
          if (requestId === this.customAoiMetricsRequestSequence) {
            this.finishCustomAoiSpeciesRetry();
          }
        },
      });
  }

  private classifyCustomAoiBiodiversityEstimate(): CustomAoiBiodiversityEstimateBand {
    return classifyCustomAoiBiodiversityEstimate(this.resolveSelectedAoiAreaKm2());
  }

  private startCustomAoiSpeciesLoadingStages(): void {
    this.stopCustomAoiSpeciesLoadingStages();
    this.customAoiSpeciesLoadingStage.set('initial');
    this.customAoiSpeciesStageTimeouts = [
      setTimeout(
        () => this.customAoiSpeciesLoadingStage.set('delayed'),
        CUSTOM_AOI_SPECIES_DELAYED_STAGE_MS,
      ),
      setTimeout(
        () => this.customAoiSpeciesLoadingStage.set('extended'),
        CUSTOM_AOI_SPECIES_EXTENDED_STAGE_MS,
      ),
    ];
  }

  private stopCustomAoiSpeciesLoadingStages(): void {
    for (const timeoutId of this.customAoiSpeciesStageTimeouts) {
      clearTimeout(timeoutId);
    }
    this.customAoiSpeciesStageTimeouts = [];
    this.customAoiSpeciesLoadingStage.set('initial');
  }

  private finishCustomAoiSpeciesRetry(): void {
    this.isCustomAoiSpeciesMetricsLoading.set(false);
    this.stopCustomAoiSpeciesLoadingStages();
  }

  private areCustomAoiGeometriesEqual(
    previous: CustomPolygonMetricsGeometry | null,
    current: CustomPolygonMetricsGeometry | null,
  ): boolean {
    if (previous === current) {
      return true;
    }
    if (!previous || !current || previous.type !== current.type) {
      return false;
    }
    return JSON.stringify(previous.coordinates) === JSON.stringify(current.coordinates);
  }

  private buildCustomAoiMetricValue(
    metricId: CustomPolygonMetricId,
    rawValue: number | null | undefined,
    source: string,
  ): MetricValue {
    const definition = this.getCustomAoiMetricDefinition(metricId);
    const value = typeof rawValue === 'number' && Number.isFinite(rawValue) ? rawValue : null;

    return {
      ...definition,
      value,
      status: value === null ? 'pending' : 'ready',
      source,
      notes: value === null ? 'Backend did not return a value for this metric.' : null,
    };
  }

  private getCustomAoiMetricDefinition(metricId: CustomPolygonMetricId): CustomAoiMetricDefinition {
    const definition = CUSTOM_AOI_METRIC_DEFINITIONS[metricId];
    if (definition) {
      return definition;
    }

    const formatHint: MetricValueFormatHint =
      metricId.includes('_pct') ||
      metricId.endsWith('_percent') ||
      metricId.endsWith('_contribution')
        ? 'percent'
        : 'number';
    return {
      metricId,
      unit: formatHint === 'percent' ? '%' : null,
      labelKey: `metrics.tier1.${metricId}`,
      formatHint,
    };
  }

  private getCustomAoiErrorMessage(error: unknown): string {
    const detail = this.getHttpErrorDetail(error);
    if (detail) {
      return detail;
    }
    return error instanceof Error
      ? error.message
      : this.translate.instant('analysis.aoi.customMetrics.loadError');
  }

  private getHttpErrorDetail(error: unknown): string | null {
    if (!error || typeof error !== 'object' || !('error' in error)) {
      return null;
    }

    const responseBody = (error as { error?: unknown }).error;
    if (!responseBody || typeof responseBody !== 'object' || !('detail' in responseBody)) {
      return null;
    }

    const detail = (responseBody as { detail?: unknown }).detail;
    if (typeof detail === 'string') {
      return detail;
    }
    if (detail && typeof detail === 'object' && 'message' in detail) {
      const message = (detail as { message?: unknown }).message;
      return typeof message === 'string' ? message : null;
    }

    return null;
  }

  private logCustomAoiRequestStart(
    requestId: number,
    mode: CustomAoiMetricRequestMode,
    metrics: CustomPolygonMetricId[],
  ): void {
    console.info('[PanelSwitcher][CustomAOI] request start', {
      requestId,
      mode,
      requestedMetricCount: metrics.length,
      requestedMetrics: metrics,
    });
  }

  private logCustomAoiRequestSuccess(
    requestId: number,
    mode: CustomAoiMetricRequestMode,
    startedAt: number,
    response: CustomPolygonMetricsResponse,
    responseMetricKeys: string[],
  ): void {
    console.info('[PanelSwitcher][CustomAOI] request success', {
      requestId,
      mode,
      elapsedMs: Date.now() - startedAt,
      responseStatus: response.status,
      returnedMetricCount: responseMetricKeys.length,
      responseMetricKeys,
    });
  }

  private logCustomAoiRequestError(
    requestId: number,
    mode: CustomAoiMetricRequestMode,
    startedAt: number,
    error: unknown,
  ): void {
    console.error('[PanelSwitcher][CustomAOI] request error', {
      requestId,
      mode,
      elapsedMs: Date.now() - startedAt,
      responseStatus: this.getHttpErrorStatus(error),
      detail: this.getCustomAoiErrorMessage(error),
      error,
    });
  }

  private logCustomAoiRequestFinalize(
    requestId: number,
    mode: CustomAoiMetricRequestMode,
    startedAt: number,
  ): void {
    console.info('[PanelSwitcher][CustomAOI] request finalize', {
      requestId,
      mode,
      elapsedMs: Date.now() - startedAt,
    });
  }

  private getHttpErrorStatus(error: unknown): number | string | null {
    if (!error || typeof error !== 'object' || !('status' in error)) {
      return null;
    }

    const status = (error as { status?: unknown }).status;
    return typeof status === 'number' || typeof status === 'string' ? status : null;
  }

  private buildOverviewSections(metrics: MetricValue[]): AnalysisMetricSectionFixture[] {
    return buildMetricSections(metrics, OVERVIEW_SECTION_LOOKUP, OVERVIEW_SECTION_ORDER);
  }

  private resolveAoiMetrics(
    document: CachedSolutionMetricsDocument | null,
    aoi: AOI,
  ): MetricValue[] {
    return resolveCachedAoiMetrics(document, aoi);
  }

  private buildOverviewMetricDisplayEntries(
    section: OverviewMetricSection,
  ): OverviewMetricDisplayEntry[] {
    const metricsById = this.overviewMetricsById();
    const shouldFillDummy = this.fillDummyOverviewMetrics();
    const planningDomain = this.isMarineSolution() ? 'marine' : 'land';

    return OVERVIEW_METRIC_BLUEPRINTS.filter(
      (metric) =>
        metric.section === section && overviewBlueprintVisibleForDomain(metric, planningDomain),
    ).map((metric) => {
      if (metric.conditional) {
        return {
          id: metric.id,
          labelKey: metric.labelKey,
          descriptionKey: metric.descriptionKey,
          methodologyKey: metric.methodologyKey,
          sourceLabelKey: metric.sourceLabelKey,
          sourceUrlKey: metric.sourceUrlKey,
          iconClass: metric.iconClass,
          value: '--',
          fullValue: null,
          unit: '--',
          partialNote: '',
          conditional: true,
          unavailable: true,
        };
      }

      const realMetric = metric.realMetricId
        ? this.resolveOverviewMetricForPanel(metricsById, metric.realMetricId, planningDomain)
        : undefined;
      const realValueAvailable =
        isDisplayableMetricValue(realMetric) ||
        Boolean(realMetric && readSpeciesReferenceSummary(realMetric));
      const priorityAreaKm2 =
        metric.realMetricId === 'priority_area_in_region'
          ? displayableMetricValue(realMetric)
          : null;
      if (priorityAreaKm2 !== null) {
        return {
          id: metric.id,
          labelKey: metric.labelKey,
          descriptionKey: metric.descriptionKey,
          methodologyKey: metric.methodologyKey,
          sourceLabelKey: metric.sourceLabelKey,
          sourceUrlKey: metric.sourceUrlKey,
          iconClass: metric.iconClass,
          value: this.formatOverviewPriorityAreaValue(priorityAreaKm2, metricsById),
          fullValue: this.formatOverviewPriorityAreaValue(priorityAreaKm2, metricsById, 'full'),
          unit: '',
          partialNote: this.metricPartialNote(realMetric),
          conditional: Boolean(metric.conditional),
          unavailable: false,
        };
      }

      if (realMetric && realValueAvailable) {
        return {
          id: metric.id,
          labelKey: metric.labelKey,
          descriptionKey: metric.descriptionKey,
          methodologyKey: metric.methodologyKey,
          sourceLabelKey: metric.sourceLabelKey,
          sourceUrlKey: metric.sourceUrlKey,
          iconClass: metric.iconClass,
          value: this.formatOverviewMetricForPanel(realMetric),
          fullValue: this.formatOverviewMetricForPanel(realMetric, 'full'),
          unit: this.formatOverviewMetricUnitForPanel(realMetric),
          partialNote: this.metricPartialNote(realMetric),
          referenceSplit: this.formatOverviewMetricReferenceSplit(realMetric),
          conditional: Boolean(metric.conditional),
          unavailable: false,
        };
      }

      if (shouldFillDummy) {
        return {
          id: metric.id,
          labelKey: metric.labelKey,
          descriptionKey: metric.descriptionKey,
          methodologyKey: metric.methodologyKey,
          sourceLabelKey: metric.sourceLabelKey,
          sourceUrlKey: metric.sourceUrlKey,
          iconClass: metric.iconClass,
          value: this.formatOverviewDummyValue(metric),
          fullValue: null,
          unit: this.localizedText(metric.dummyUnitKey ?? ''),
          partialNote: '',
          conditional: Boolean(metric.conditional),
          unavailable: false,
        };
      }

      return {
        id: metric.id,
        labelKey: metric.labelKey,
        descriptionKey: metric.descriptionKey,
        methodologyKey: metric.methodologyKey,
        sourceLabelKey: metric.sourceLabelKey,
        sourceUrlKey: metric.sourceUrlKey,
        iconClass: metric.iconClass,
        value: '--',
        fullValue: null,
        unit: '--',
        partialNote: '',
        conditional: Boolean(metric.conditional),
        unavailable: true,
      };
    });
  }

  private findOverviewMetric(metricId: string): MetricValue | null {
    const planningDomain = this.isMarineSolution() ? 'marine' : 'land';
    return (
      this.resolveOverviewMetricForPanel(this.overviewMetricsById(), metricId, planningDomain) ??
      null
    );
  }

  private overviewMetricsById(): Map<string, MetricValue> {
    return new Map(
      this.overviewMetrics(this.cachedMetricsDocument()).map(
        (metric) => [metric.metricId, metric] as const,
      ),
    );
  }

  private resolveOverviewMetricForPanel(
    metricsById: ReadonlyMap<string, MetricValue>,
    metricId: string,
    planningDomain: 'land' | 'marine',
  ): MetricValue | undefined {
    const candidateIds =
      this.isSirapScopedSolution() && metricId === 'carbon_storage_biomass'
        ? ['carbon_biomass_total', metricId]
        : overviewMetricCandidateIds(metricId, planningDomain);
    return candidateIds
      .map((candidateId) => metricsById.get(candidateId))
      .find((metric): metric is MetricValue => metric !== undefined);
  }

  private formatOverviewPriorityAreaValue(
    priorityAreaKm2: number,
    metricsById: ReadonlyMap<string, MetricValue>,
    mode: MetricNumberFormatMode = this.metricNumberFormatMode(),
  ): string {
    if (this.isSirapScopedSolution()) {
      const sirapContributionPct = displayableMetricValue(
        metricsById.get('priority_area_pct_of_region'),
      );
      if (sirapContributionPct !== null) {
        const area = this.formatAreaValue(priorityAreaKm2, mode);
        const maxFractionDigits = mode === 'full' ? 2 : 1;
        return `${area} (${this.appendUnit(
          this.formatNumber(sirapContributionPct, mode, 0, maxFractionDigits),
          '%',
        )})`;
      }
      return this.formatAreaValue(priorityAreaKm2, mode);
    }

    return this.formatAreaWithContextShare(priorityAreaKm2, COLOMBIA_REFERENCE_AREA_KM2, mode);
  }

  private resolveCustomAoiMetricIds(mode: CustomAoiMetricRequestMode): CustomPolygonMetricId[] {
    const ids = mode === 'fast' ? CUSTOM_AOI_FAST_METRIC_IDS : CUSTOM_AOI_SPECIES_METRIC_IDS;
    if (!this.isSirapScopedSolution()) {
      return ids;
    }
    return ids.filter((metricId) => !SIRAP_CUSTOM_AOI_EXCLUDED_METRIC_IDS.has(metricId));
  }

  private resolveComparisonSourceMetrics(
    document: CachedSolutionMetricsDocument | null,
    solution: Solution | null,
  ): MetricValue[] {
    const catalogSolution = this.findActiveCatalogSolution(solution);
    const isSirapScoped =
      normalizeSolutionToken(catalogSolution?.scope ?? '') === 'sirap' ||
      normalizeSolutionToken(catalogSolution?.finderInputs?.scope ?? '') === 'sirap';
    if (!isSirapScoped) {
      return nationalMetrics(document);
    }

    const primaryGeography = document?.primaryGeography;
    if (
      primaryGeography?.level !== 'sirap' ||
      !primaryGeography.scopeId ||
      (catalogSolution?.sirapId && primaryGeography.scopeId !== catalogSolution.sirapId)
    ) {
      return [];
    }

    return document?.geographies.sirap?.[primaryGeography.scopeId]?.metrics ?? [];
  }

  private overviewMetrics(document: CachedSolutionMetricsDocument | null): MetricValue[] {
    if (!this.isSirapScopedSolution()) {
      return nationalMetrics(document);
    }
    const catalogSolution = this.findActiveCatalogSolution(this.activeSolution());
    const primaryGeography = document?.primaryGeography;
    if (
      primaryGeography?.level !== 'sirap' ||
      !primaryGeography.scopeId ||
      (catalogSolution?.sirapId && primaryGeography.scopeId !== catalogSolution.sirapId)
    ) {
      return [];
    }
    return document?.geographies.sirap?.[primaryGeography.scopeId]?.metrics ?? [];
  }

  private buildSirapOverviewMetricEntries(
    definitions: readonly (readonly [string, string, string])[],
  ): SirapOverviewMetricEntry[] {
    if (!this.isSirapPacketOverview()) {
      return [];
    }

    return definitions.flatMap(([id, metricId, labelKey]) => {
      const metric = this.findSirapOverviewMetric(metricId);
      if (!isDisplayableMetricValue(metric)) {
        return [];
      }

      return [
        {
          id,
          metricId,
          labelKey,
          value: this.formatSirapOverviewMetricValue(metric),
        },
      ];
    });
  }

  private formatSirapOverviewMetricValue(metric: MetricValue): string {
    const unit = metric.unit?.replace('²', '2').toLowerCase();
    if (unit === 'km2' || metric.metricId === 'ecosystem_coverage') {
      return formatSirapCompactArea(metric.value ?? 0, this.metricFormatOptions('compact'));
    }

    return formatPanelMetric(metric, {
      areaUnit: 'km2',
      locale: this.appLocale.locale(),
      mode: 'full',
    });
  }

  private findSirapOverviewMetric(metricId: string): MetricValue | null {
    return (
      this.overviewMetrics(this.cachedMetricsDocument()).find(
        (metric) => metric.metricId === metricId,
      ) ?? null
    );
  }

  private buildComparisonSections(): ComparisonMetricSection[] {
    const metricsById = new Map(
      this.comparisonMetrics().map((metric) => [metric.metricId, metric] as const),
    );
    const shouldFillDummy = this.fillDummyComparisonMetrics();

    return COMPARISON_SECTION_ORDER.map((sectionId) => {
      const sectionMeta = COMPARISON_SECTION_META[sectionId];
      const metrics = COMPARISON_METRIC_BLUEPRINTS.filter(
        (metric) => metric.section === sectionId,
      ).map((metric) =>
        this.buildComparisonMetricDisplayEntry(metric, metricsById, shouldFillDummy),
      );

      return {
        id: sectionId,
        titleKey: sectionMeta.titleKey,
        toneClass: sectionMeta.toneClass,
        metrics,
      };
    });
  }

  private buildMetricComparisons(
    baselineMetrics: MetricValue[],
    candidateMetrics: MetricValue[],
  ): MetricComparisonValue[] {
    return buildMetricComparisonValues(baselineMetrics, candidateMetrics);
  }

  private buildComparisonMetricDisplayEntry(
    blueprint: ComparisonMetricBlueprint,
    metricsById: Map<string, MetricComparisonValue>,
    shouldFillDummy: boolean,
  ): ComparisonMetricDisplayEntry {
    const realMetric = blueprint.metricId ? metricsById.get(blueprint.metricId) : undefined;
    const liveMetricEntry = this.buildLiveRasterComparisonEntry(blueprint);
    if (liveMetricEntry) {
      return liveMetricEntry;
    }

    if (realMetric && this.isComparisonMetricReady(realMetric)) {
      return {
        id: blueprint.id,
        labelKey: blueprint.labelKey,
        descriptionKey: blueprint.descriptionKey,
        baseline: this.formatMetricValue(realMetric.baseline),
        baselineFull: this.formatMetricValue(realMetric.baseline, 'full'),
        candidate: this.formatMetricValue(realMetric.candidate),
        candidateFull: this.formatMetricValue(realMetric.candidate, 'full'),
        delta: this.formatDelta(realMetric),
        deltaFull: this.formatDelta(realMetric, 'full'),
        conditional: Boolean(blueprint.conditional),
        unavailable: false,
        deltaTone:
          realMetric.delta === null || realMetric.delta === 0
            ? 'neutral'
            : realMetric.delta > 0
              ? 'positive'
              : 'negative',
      };
    }

    if (shouldFillDummy) {
      return {
        id: blueprint.id,
        labelKey: blueprint.labelKey,
        descriptionKey: blueprint.descriptionKey,
        baseline: this.formatComparisonDummyValue(blueprint, 'baseline'),
        baselineFull: null,
        candidate: this.formatComparisonDummyValue(blueprint, 'candidate'),
        candidateFull: null,
        delta: this.formatComparisonDummyValue(blueprint, 'delta'),
        deltaFull: null,
        conditional: Boolean(blueprint.conditional),
        unavailable: false,
        deltaTone: blueprint.deltaTone ?? 'positive',
      };
    }

    if (realMetric) {
      return {
        id: blueprint.id,
        labelKey: blueprint.labelKey,
        descriptionKey: blueprint.descriptionKey,
        baseline: this.formatMetricValue(realMetric.baseline),
        baselineFull: this.formatMetricValue(realMetric.baseline, 'full'),
        candidate: this.formatMetricValue(realMetric.candidate),
        candidateFull: this.formatMetricValue(realMetric.candidate, 'full'),
        delta: this.formatDelta(realMetric),
        deltaFull: this.formatDelta(realMetric, 'full'),
        conditional: Boolean(blueprint.conditional),
        unavailable: true,
        deltaTone: 'neutral',
      };
    }

    return {
      id: blueprint.id,
      labelKey: blueprint.labelKey,
      descriptionKey: blueprint.descriptionKey,
      baseline: '--',
      baselineFull: null,
      candidate: '--',
      candidateFull: null,
      delta: '--',
      deltaFull: null,
      conditional: Boolean(blueprint.conditional),
      unavailable: true,
      deltaTone: 'neutral',
    };
  }

  private formatOverviewDummyValue(metric: OverviewMetricBlueprint): string {
    if (metric.dummyAreaKm2 !== undefined && metric.realMetricId) {
      return this.formatAreaValue(metric.dummyAreaKm2);
    }

    if (metric.id === 'metric-05-carbon-storage-capacity') {
      return this.formatNumber(2_300_000, this.metricNumberFormatMode(), 0, 1);
    }

    return metric.dummyValue;
  }

  private formatComparisonDummyValue(
    blueprint: ComparisonMetricBlueprint,
    field: 'baseline' | 'candidate' | 'delta',
  ): string {
    const areaValueByField = {
      baseline: blueprint.dummyBaselineAreaKm2,
      candidate: blueprint.dummyCandidateAreaKm2,
      delta: blueprint.dummyDeltaAreaKm2,
    } satisfies Record<typeof field, number | undefined>;
    const areaValue = areaValueByField[field];
    if (areaValue !== undefined) {
      const sign = field === 'delta' && areaValue > 0 ? '+' : '';
      return `${sign}${this.formatAreaValue(areaValue)}`;
    }

    if (blueprint.id !== 'comp-carbon') {
      switch (field) {
        case 'baseline':
          return blueprint.dummyBaseline;
        case 'candidate':
          return blueprint.dummyCandidate;
        case 'delta':
          return blueprint.dummyDelta;
      }
    }

    const valueByField = {
      baseline: 69_000,
      candidate: 74_000,
      delta: 5_000,
    } satisfies Record<typeof field, number>;
    const sign = field === 'delta' ? '+' : '';
    return this.appendUnit(
      `${sign}${this.formatNumber(valueByField[field], this.metricNumberFormatMode(), 0, 0)}`,
      'Mg',
    );
  }

  private isComparisonMetricReady(metric: MetricComparisonValue): boolean {
    return (
      isDisplayableMetricValue(metric.baseline) &&
      isDisplayableMetricValue(metric.candidate) &&
      metric.delta !== null
    );
  }

  private buildSpatialOverlapEntries(): SpatialOverlapDisplayEntry[] {
    const liveMetrics = this.solutionLayer.liveComparisonMetrics$();
    if (liveMetrics?.status !== 'ready') {
      return [];
    }

    return [
      this.buildSpatialOverlapEntry(
        'agreement-area',
        'analysis.comparison.metrics.agreementArea',
        'analysis.comparison.metrics.agreementAreaDesc',
        liveMetrics.newAgreementAreaKm2,
        'overlap',
      ),
      this.buildSpatialOverlapEntry(
        'unique-solution-a',
        'analysis.comparison.metrics.uniqueSolutionA',
        'analysis.comparison.metrics.uniqueSolutionADesc',
        liveMetrics.newUniqueToBaselineKm2,
        'baseline',
      ),
      this.buildSpatialOverlapEntry(
        'unique-solution-b',
        'analysis.comparison.metrics.uniqueSolutionB',
        'analysis.comparison.metrics.uniqueSolutionBDesc',
        liveMetrics.newUniqueToCandidateKm2,
        'candidate',
      ),
    ];
  }

  private buildSpatialOverlapEntry(
    id: string,
    labelKey: string,
    descriptionKey: string,
    value: number | null,
    colorClass: SpatialOverlapDisplayEntry['colorClass'],
  ): SpatialOverlapDisplayEntry {
    const compactValue = value === null ? '--' : this.formatLiveAreaMetric(value);
    const fullValue = value === null ? null : this.formatLiveAreaMetric(value, 'full');
    return {
      id,
      labelKey,
      descriptionKey,
      value: compactValue,
      fullValue: compactValue === fullValue ? null : fullValue,
      colorClass,
    };
  }

  private buildLiveRasterComparisonEntry(
    blueprint: ComparisonMetricBlueprint,
  ): ComparisonMetricDisplayEntry | null {
    const liveMetrics = this.solutionLayer.liveComparisonMetrics$();
    if (!blueprint.metricId || liveMetrics?.status !== 'ready') {
      return null;
    }

    if (blueprint.metricId === 'priority_area_in_region') {
      return this.buildLiveRasterDisplayEntry(
        blueprint,
        liveMetrics.baselineTotalSelectedAreaKm2,
        liveMetrics.candidateTotalSelectedAreaKm2,
        (value) => this.formatLiveAreaMetric(value),
        (value) => this.formatLiveAreaMetric(value, 'full'),
      );
    }

    if (blueprint.metricId === 'pre_existing_selected_area') {
      return this.buildLiveRasterDisplayEntry(
        blueprint,
        liveMetrics.baselinePreExistingAreaKm2,
        liveMetrics.candidatePreExistingAreaKm2,
        (value) => this.formatLiveAreaMetric(value),
        (value) => this.formatLiveAreaMetric(value, 'full'),
      );
    }

    if (blueprint.metricId === 'new_selected_area') {
      return this.buildLiveRasterDisplayEntry(
        blueprint,
        liveMetrics.baselineNewAreaKm2,
        liveMetrics.candidateNewAreaKm2,
        (value) => this.formatLiveAreaMetric(value),
        (value) => this.formatLiveAreaMetric(value, 'full'),
      );
    }

    return null;
  }

  private buildLiveRasterDisplayEntry(
    blueprint: ComparisonMetricBlueprint,
    baselineValue: number | null,
    candidateValue: number | null,
    formatCompact: (value: number) => string,
    formatFull: (value: number) => string,
  ): ComparisonMetricDisplayEntry | null {
    if (baselineValue === null || candidateValue === null) {
      return null;
    }

    const baseline = formatCompact(baselineValue);
    const baselineFull = formatFull(baselineValue);
    const candidate = formatCompact(candidateValue);
    const candidateFull = formatFull(candidateValue);
    const deltaValue = Number((candidateValue - baselineValue).toFixed(2));
    const deltaPrefix = deltaValue > 0 ? '+' : '';
    const delta = `${deltaPrefix}${formatCompact(deltaValue)}`;
    const deltaFull = `${deltaPrefix}${formatFull(deltaValue)}`;

    return {
      id: blueprint.id,
      labelKey: blueprint.labelKey,
      descriptionKey: blueprint.descriptionKey,
      baseline,
      baselineFull: baseline === baselineFull ? null : baselineFull,
      candidate,
      candidateFull: candidate === candidateFull ? null : candidateFull,
      delta,
      deltaFull: delta === deltaFull ? null : deltaFull,
      conditional: Boolean(blueprint.conditional),
      unavailable: false,
      deltaTone: deltaValue === 0 ? 'neutral' : deltaValue > 0 ? 'positive' : 'negative',
    };
  }

  private formatLiveAreaMetric(
    value: number,
    mode: MetricNumberFormatMode = this.metricNumberFormatMode(),
  ): string {
    return this.formatAreaValue(value, mode);
  }
}
