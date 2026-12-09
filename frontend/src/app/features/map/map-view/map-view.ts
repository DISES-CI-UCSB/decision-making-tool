import {
  AfterViewInit,
  ChangeDetectorRef,
  Component,
  computed,
  ElementRef,
  Input,
  OnDestroy,
  ViewChild,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import Basemap from '@arcgis/core/Basemap';
import Graphic from '@arcgis/core/Graphic';
import ArcGISMap from '@arcgis/core/Map';
import ArcGISMapView from '@arcgis/core/views/MapView';
import Extent from '@arcgis/core/geometry/Extent';
import Geometry from '@arcgis/core/geometry/Geometry';
import Point from '@arcgis/core/geometry/Point';
import Polygon from '@arcgis/core/geometry/Polygon';
import * as geometryEngine from '@arcgis/core/geometry/geometryEngine';
import GeoJSONLayer from '@arcgis/core/layers/GeoJSONLayer';
import GraphicsLayer from '@arcgis/core/layers/GraphicsLayer';
import type Layer from '@arcgis/core/layers/Layer';
import Attribution from '@arcgis/core/widgets/Attribution';
import CoordinateConversion from '@arcgis/core/widgets/CoordinateConversion';
import ScaleBar from '@arcgis/core/widgets/ScaleBar';
import SketchViewModel from '@arcgis/core/widgets/Sketch/SketchViewModel';
import type Widget from '@arcgis/core/widgets/Widget';
import { PUBLIC_BLOB_HOST } from '@core/config/runtime-manifest.constants';
import type { Solution } from '@core/models';
import { AppStateService } from '@core/services/app-state.service';
import { AdminBoundaryService } from '@features/map/services/admin-boundary.service';
import { LayerRendererService } from '@features/map/services/layer-renderer.service';
import {
  ManifestRasterLayerService,
  OMEC_VECTOR_OVERLAY_ARCGIS_LAYER_ID,
  OMEC_OVERLAY_LAYER_ID,
  RUNAP_NATIONAL_PARKS_VECTOR_OVERLAY_ARCGIS_LAYER_ID,
  RUNAP_NATIONAL_PARKS_OVERLAY_LAYER_ID,
  RUNAP_VECTOR_OVERLAY_ARCGIS_LAYER_ID,
  RUNAP_OVERLAY_LAYER_ID,
  type VectorOverlayBorderStyle,
  type VectorOverlayFillStyle,
  type VectorOverlayState,
} from '@features/map/services/manifest-raster-layer.service';
import {
  MapBasemapService,
  type SupportedBasemap,
} from '@features/map/services/map-basemap.service';
import { SolutionLayerService } from '@features/map/services/solution-layer.service';
import { polygonToCustomAoiGeometry } from '@features/map/utils/custom-aoi-geometry';
import { MasterLegendComponent } from '@features/map/components/master-legend/master-legend';
import { TranslatePipe } from '@ngx-translate/core';

const COLOMBIA_CENTER = new Point({ longitude: -74.0, latitude: 4.5 });
const COLOMBIA_ZOOM = 6;
const DEFAULT_VECTOR_OVERLAY_OPACITY = 0.8;
const OPAQUE_SYMBOL_ALPHA = 1;

function getBasemapThumbnailUrl(id: SupportedBasemap): string {
  return Basemap.fromId(id)?.thumbnailUrl ?? '';
}

const BASEMAP_OPTIONS: readonly {
  id: SupportedBasemap;
  labelI18nKey: string;
  thumbnailUrl: string;
}[] = [
  {
    id: 'topo-vector',
    labelI18nKey: 'mapView.basemaps.topographic',
    thumbnailUrl: getBasemapThumbnailUrl('topo-vector'),
  },
  {
    id: 'streets-vector',
    labelI18nKey: 'mapView.basemaps.streets',
    thumbnailUrl: getBasemapThumbnailUrl('streets-vector'),
  },
  {
    id: 'satellite',
    labelI18nKey: 'mapView.basemaps.satellite',
    thumbnailUrl: getBasemapThumbnailUrl('satellite'),
  },
  {
    id: 'hybrid',
    labelI18nKey: 'mapView.basemaps.hybrid',
    thumbnailUrl: getBasemapThumbnailUrl('hybrid'),
  },
];

/**
 * Configuration for one vector-rendered overlay (OMEC, RUNAP, …).
 *
 * For each sidebar overlay row that displays as smooth GeoJSON instead of a
 * 1 km raster, MapView creates a corresponding `GeoJSONLayer`, applies the
 * sidebar color/opacity/visibility from `ManifestRasterLayerService`, and
 * routes click events through `handleVectorOverlayMapClick` so the AOI
 * panel can populate with per-polygon metrics.
 *
 * The OMEC pattern (commit fde6d0a) is the template; RUNAP joins via a
 * second entry so the dispatch logic is identical for both.
 */
interface VectorOverlayConfig {
  readonly overlayId: string;
  readonly arcgisLayerId: string;
  readonly geojsonUrl: string;
  readonly definitionExpression?: string;
  readonly outFields: readonly string[];
  readonly aoiType: 'omec' | 'runap';
  readonly idField: string;
  readonly nameField: string;
  /** Field surfaced as the AOI kicker (e.g. RUNAP management category). */
  readonly subtypeField?: string;
  /** Field name → human label, for popup body lines (renders if value present). */
  readonly popupFields: readonly { field: string; label?: string }[];
  /** Fallback name when a polygon has no `nameField` value. */
  readonly fallbackName: string;
  /** i18n key for the loading-indicator banner while this layer is fetching. */
  readonly loadingI18nKey: string;
}

const VECTOR_OVERLAY_CONFIGS: readonly VectorOverlayConfig[] = [
  {
    overlayId: OMEC_OVERLAY_LAYER_ID,
    arcgisLayerId: OMEC_VECTOR_OVERLAY_ARCGIS_LAYER_ID,
    geojsonUrl: `${PUBLIC_BLOB_HOST}/inputs/includes/omecs_identify.geojson`,
    outFields: ['SITE_ID', 'NAME', 'DESIG', 'STATUS'],
    aoiType: 'omec',
    idField: 'SITE_ID',
    nameField: 'NAME',
    popupFields: [
      { field: 'DESIG' },
      { field: 'STATUS', label: 'Status' },
      { field: 'SITE_ID', label: 'ID' },
    ],
    fallbackName: 'OMEC',
    loadingI18nKey: 'mapView.loadingOmecs',
  },
  {
    overlayId: RUNAP_OVERLAY_LAYER_ID,
    arcgisLayerId: RUNAP_VECTOR_OVERLAY_ARCGIS_LAYER_ID,
    geojsonUrl: `${PUBLIC_BLOB_HOST}/inputs/includes/runap_identify.geojson`,
    outFields: [
      'runap_id',
      'runap_name',
      'runap_category',
      'runap_status',
      'runap_area_ha',
      'runap_url',
      'runap_sirap',
      'runap_dt',
    ],
    aoiType: 'runap',
    idField: 'runap_id',
    nameField: 'runap_name',
    subtypeField: 'runap_category',
    popupFields: [
      { field: 'runap_category' },
      { field: 'runap_status', label: 'Status' },
      { field: 'runap_area_ha', label: 'Area (ha)' },
      { field: 'runap_dt', label: 'Territorial' },
    ],
    fallbackName: 'RUNAP',
    loadingI18nKey: 'mapView.loadingRunap',
  },
  {
    overlayId: RUNAP_NATIONAL_PARKS_OVERLAY_LAYER_ID,
    arcgisLayerId: RUNAP_NATIONAL_PARKS_VECTOR_OVERLAY_ARCGIS_LAYER_ID,
    geojsonUrl: `${PUBLIC_BLOB_HOST}/inputs/includes/runap_identify.geojson`,
    definitionExpression: "runap_category = 'Parque Nacional Natural'",
    outFields: [
      'runap_id',
      'runap_name',
      'runap_category',
      'runap_status',
      'runap_area_ha',
      'runap_url',
      'runap_sirap',
      'runap_dt',
    ],
    aoiType: 'runap',
    idField: 'runap_id',
    nameField: 'runap_name',
    subtypeField: 'runap_category',
    popupFields: [
      { field: 'runap_category' },
      { field: 'runap_status', label: 'Status' },
      { field: 'runap_area_ha', label: 'Area (ha)' },
      { field: 'runap_dt', label: 'Territorial' },
    ],
    fallbackName: 'National Natural Park',
    loadingI18nKey: 'mapView.loadingRunap',
  },
];
const COLOMBIA_EXTENT = new Extent({
  xmin: -79.1,
  ymin: -4.3,
  xmax: -66.8,
  ymax: 13.7,
  spatialReference: { wkid: 4326 },
});
type SwipeLayerCollection = {
  removeAll: () => void;
  add: (layer: unknown) => void;
};
type SwipeInstance = {
  destroy: () => void;
  leadingLayers?: SwipeLayerCollection;
  trailingLayers?: SwipeLayerCollection;
} & Widget;
type SwipeConstructor = new (properties: Record<string, unknown>) => SwipeInstance;
interface SketchCreateEvent {
  state: 'start' | 'active' | 'complete' | 'cancel';
  graphic?: InstanceType<typeof Graphic> | null;
}

@Component({
  selector: 'app-map-view',
  standalone: true,
  imports: [MasterLegendComponent, TranslatePipe],
  templateUrl: './map-view.html',
  styleUrl: './map-view.scss',
  host: {
    class: 'block h-full w-full min-w-0',
  },
})
export class MapViewComponent implements AfterViewInit, OnDestroy {
  @ViewChild('mapRootContainer')
  private mapRootContainerRef!: ElementRef<HTMLElement>;
  @ViewChild('mapViewContainer')
  private mapViewContainerRef!: ElementRef<HTMLDivElement>;
  @ViewChild('comparisonSwipeContainer')
  private comparisonSwipeContainerRef!: ElementRef<HTMLDivElement>;

  private map: InstanceType<typeof ArcGISMap> | null = null;
  private view: InstanceType<typeof ArcGISMapView> | null = null;
  private scaleBarWidget: InstanceType<typeof ScaleBar> | null = null;
  private attributionWidget: InstanceType<typeof Attribution> | null = null;
  private coordinateConversionWidget: InstanceType<typeof CoordinateConversion> | null = null;
  private comparisonSwipeWidget: SwipeInstance | null = null;
  private comparisonSwipeHostEl: HTMLDivElement | null = null;
  private swipeConstructor: SwipeConstructor | null = null;
  private customAoiGraphicsLayer: InstanceType<typeof GraphicsLayer> | null = null;
  private customAoiSketchViewModel: InstanceType<typeof SketchViewModel> | null = null;
  private customAoiSketchCreateHandle: { remove: () => void } | null = null;
  private mapClickHandle: { remove: () => void } | null = null;
  private hasVectorOverlayPopup = false;
  private readonly vectorOverlayLayers = new Map<string, InstanceType<typeof GeoJSONLayer>>();
  private readonly vectorOverlayLoadStatusHandles = new Map<string, { remove: () => void }>();
  private readonly vectorOverlayLayerViewHandles = new Map<string, { remove: () => void }>();
  private readonly vectorOverlayLayerViewRequestIds = new Map<string, number>();
  private readonly operationalLayersById = new Map<string, Layer>();
  private readonly operationalLayerViewHandles = new Map<string, { remove: () => void }>();
  private readonly operationalLayerViewRequestIds = new Map<string, number>();
  private readonly operationalLayerRenderingSignals = new Map<
    string,
    ReturnType<typeof signal<boolean>>
  >();
  /** Per-overlay loading flag (overlayId → is fetching GeoJSON). */
  private readonly vectorOverlayLoadingSignals = new Map<
    string,
    ReturnType<typeof signal<boolean>>
  >();
  /** Per-overlay rendering flag (overlayId → ArcGIS layer view is drawing). */
  private readonly vectorOverlayRenderingSignals = new Map<
    string,
    ReturnType<typeof signal<boolean>>
  >();
  private comparisonSyncRequestId = 0;
  private lastComparisonKey = '';
  private isCoordinateToolEnabled = false;
  private readonly basemapService = inject(MapBasemapService);
  private readonly adminBoundaries = inject(AdminBoundaryService);
  private readonly layerRenderer = inject(LayerRendererService);
  private readonly manifestRasterLayerService = inject(ManifestRasterLayerService);
  private readonly solutionLayer = inject(SolutionLayerService);
  private readonly appState = inject(AppStateService);
  private readonly cdr = inject(ChangeDetectorRef);
  private readonly debugMarker = 'UCS-40-layer-infra-v1';
  protected mapErrorMessage = '';
  protected isExportInProgress = false;
  protected readonly isCustomAoiDrawActive = signal(false);
  protected readonly hasCustomAoiDrawing = signal(false);
  protected readonly activeSolution = this.appState.activeSolution$;
  protected readonly comparisonVisualizationMode = this.appState.comparisonVisualizationMode$;
  protected readonly isSolutionLoading = computed(() => this.solutionLayer.isLoading$());
  protected readonly activeBasemap = this.basemapService.basemap;
  protected readonly basemapOptions = BASEMAP_OPTIONS;
  protected readonly isBasemapPickerOpen = signal(false);
  protected readonly activeBasemapOption = computed(
    () =>
      BASEMAP_OPTIONS.find((option) => option.id === this.activeBasemap()) ?? BASEMAP_OPTIONS[0],
  );
  protected readonly isLayerLoadingIndicatorVisible = computed(
    () =>
      this.isSolutionLoading() || this.isAnyVectorOverlayLoading() || this.isRasterLayerLoading(),
  );
  protected readonly layerLoadingI18nKey = computed(() => this.activeLayerLoadingKey());

  @Input()
  set coordinateToolEnabled(value: boolean) {
    this.isCoordinateToolEnabled = value;
    this.syncCoordinateToolVisibility();
  }

  constructor() {
    console.info(`[MapView][${this.debugMarker}] constructor`);

    effect(() => {
      const activeBasemap = this.basemapService.basemap();
      console.info(`[MapView][${this.debugMarker}] basemap signal -> ${activeBasemap}`);
      if (this.map) {
        this.map.basemap = activeBasemap as never;
      }
    });

    effect(() => {
      const layers = this.appState.visibleLayers$();
      console.info(`[MapView][${this.debugMarker}] visibleLayers$ -> ${layers.length} layer(s)`);
      this.layerRenderer.syncLayers(layers);
    });

    effect(() => {
      this.appState.activeSolution$();
      this.appState.comparisonSolution$();
      this.appState.rightSidebarMode$();
      this.appState.comparisonVisualizationMode$();
      this.solutionLayer.loadedSolution$();
      this.solutionLayer.isLoading$();
      this.manifestRasterLayerService.renderedLayerRevision$();
      this.manifestRasterLayerService.isLayerRendering$();
      untracked(() => {
        void this.syncComparisonMode();
      });
    });

    effect(() => {
      const requestCount = this.appState.customAoiDrawRequest$();
      if (requestCount === 0) {
        return;
      }
      untracked(() => this.startCustomAoiDraw());
    });

    effect(() => {
      if (this.activeSolution()) {
        return;
      }
      untracked(() => this.cancelCustomAoiDraw());
    });

    effect(() => {
      const requestCount = this.appState.customAoiDrawCancelRequest$();
      if (requestCount === 0) {
        return;
      }
      untracked(() => this.cancelCustomAoiDraw());
    });

    effect(() => {
      const requestCount = this.appState.customAoiDrawClearRequest$();
      if (requestCount === 0) {
        return;
      }
      untracked(() => this.clearCustomAoiDrawing());
    });

    // Mirror every vector-overlay sidebar state (visibility, opacity, color)
    // onto its GeoJSON display layer. We display these overlays from vector
    // sources instead of the 1 km raster so polygon edges look smooth and
    // match the AOI highlight.
    effect(() => {
      const states = this.manifestRasterLayerService.vectorOverlayStates$();
      untracked(() => {
        for (const config of VECTOR_OVERLAY_CONFIGS) {
          this.applyVectorOverlayState(config, states[config.overlayId] ?? null);
        }
      });
    });
  }

  ngAfterViewInit(): void {
    console.info(`[MapView][${this.debugMarker}] ngAfterViewInit`);
    this.initMapWhenReady();
  }

  ngOnDestroy(): void {
    console.info(`[MapView][${this.debugMarker}] ngOnDestroy`);
    this.mapClickHandle?.remove();
    this.mapClickHandle = null;
    for (const handle of this.vectorOverlayLoadStatusHandles.values()) {
      handle.remove();
    }
    this.vectorOverlayLoadStatusHandles.clear();
    for (const handle of this.vectorOverlayLayerViewHandles.values()) {
      handle.remove();
    }
    this.vectorOverlayLayerViewHandles.clear();
    this.vectorOverlayLayerViewRequestIds.clear();
    for (const handle of this.operationalLayerViewHandles.values()) {
      handle.remove();
    }
    this.operationalLayerViewHandles.clear();
    this.operationalLayerViewRequestIds.clear();
    this.operationalLayersById.clear();
    this.operationalLayerRenderingSignals.clear();
    this.teardownComparisonSwipeWidget();
    this.teardownCustomAoiDrawing();
    this.removeMapWidgets();
    this.adminBoundaries.destroy(this.map);
    this.view?.destroy();
    this.view = null;
    this.map = null;
  }

  protected zoomIn(): void {
    void this.animateZoomBy(1);
  }

  protected zoomOut(): void {
    void this.animateZoomBy(-1);
  }

  protected toggleBasemapPicker(): void {
    this.isBasemapPickerOpen.update((isOpen) => !isOpen);
  }

  protected closeBasemapPicker(): void {
    this.isBasemapPickerOpen.set(false);
  }

  protected selectBasemap(basemap: SupportedBasemap): void {
    this.basemapService.setBasemap(basemap);
    this.closeBasemapPicker();
  }

  protected zoomToCountry(): void {
    void this.animateZoomToCountry();
  }

  protected exportCurrentView(): void {
    void this.downloadCurrentMapViewAsPng();
  }

  protected toggleCustomAoiDraw(): void {
    if (!this.activeSolution()) {
      return;
    }

    this.appState.setRightSidebarMode('aoi');

    if (this.isCustomAoiDrawActive()) {
      this.appState.requestCustomAoiDrawCancel();
      return;
    }

    this.appState.requestCustomAoiDraw();
  }

  protected startCustomAoiDraw(): void {
    if (!this.activeSolution() || !this.customAoiSketchViewModel || !this.customAoiGraphicsLayer) {
      return;
    }

    this.closeBasemapPicker();
    this.customAoiSketchViewModel.cancel();
    this.customAoiGraphicsLayer.removeAll();
    this.hasCustomAoiDrawing.set(false);
    this.isCustomAoiDrawActive.set(true);
    this.appState.setCustomAoiDrawStatus('drawing');
    this.customAoiSketchViewModel.create('polygon');
  }

  protected cancelCustomAoiDraw(): void {
    this.customAoiSketchViewModel?.cancel();
    this.isCustomAoiDrawActive.set(false);
    this.appState.setCustomAoiDrawStatus(this.hasCustomAoiDrawing() ? 'selected' : 'idle');
  }

  protected clearCustomAoiDrawing(): void {
    this.cancelCustomAoiDraw();
    this.customAoiGraphicsLayer?.removeAll();
    this.hasCustomAoiDrawing.set(false);
    this.appState.setCustomAoiDrawStatus('idle');

    if (this.appState.selectedAOI$()?.type === 'custom') {
      this.appState.clearAOI();
      this.appState.setRightSidebarMode(this.appState.hasActiveSolution() ? 'overview' : 'welcome');
      this.adminBoundaries.highlightAoiGeometry(null);
    }
  }

  private async animateZoomBy(delta: number): Promise<void> {
    if (!this.view) {
      return;
    }

    const currentScale = this.view.scale;
    const target =
      Number.isFinite(currentScale) && currentScale > 0
        ? { scale: this.getZoomDeltaScale(currentScale, delta) }
        : this.getZoomDeltaFallbackTarget(delta);

    if (!target) {
      return;
    }

    try {
      await this.view.goTo(target, {
        animate: true,
        duration: 250,
        easing: 'ease-in-out',
      });
    } catch (error: unknown) {
      if (error instanceof Error && error.name === 'AbortError') {
        return;
      }

      console.error(`[MapView][${this.debugMarker}] zoom animation failed:`, error);
    }
  }

  private getZoomDeltaScale(currentScale: number, delta: number): number {
    const scaleFactor = 2 ** Math.abs(delta);
    return delta > 0 ? currentScale / scaleFactor : currentScale * scaleFactor;
  }

  private getZoomDeltaFallbackTarget(delta: number): { zoom: number } | null {
    const currentZoom = this.view?.zoom ?? COLOMBIA_ZOOM;
    if (!Number.isFinite(currentZoom) || currentZoom < 0) {
      return null;
    }

    const minZoom = this.view?.constraints.minZoom ?? 0;
    const maxZoom = this.view?.constraints.maxZoom ?? 24;
    const targetZoom = Math.max(minZoom, Math.min(maxZoom, currentZoom + delta));
    return targetZoom === currentZoom ? null : { zoom: targetZoom };
  }

  private async animateZoomToCountry(): Promise<void> {
    if (!this.view) {
      return;
    }

    try {
      await this.view.goTo(
        {
          target: COLOMBIA_EXTENT,
        },
        {
          animate: true,
          duration: 300,
          easing: 'ease-in-out',
        },
      );
    } catch (error: unknown) {
      if (error instanceof Error && error.name === 'AbortError') {
        return;
      }

      console.error(`[MapView][${this.debugMarker}] country zoom reset failed:`, error);
    }
  }

  private async downloadCurrentMapViewAsPng(): Promise<void> {
    if (!this.view || this.isExportInProgress) {
      return;
    }

    this.isExportInProgress = true;
    try {
      const screenshot = await this.view.takeScreenshot({
        format: 'png',
      });
      const exportDataUrl = await this.composeExportImageDataUrl(screenshot.dataUrl);
      const link = document.createElement('a');
      link.href = exportDataUrl;
      link.download = this.buildScreenshotFilename();
      link.click();
    } catch (error: unknown) {
      console.error(`[MapView][${this.debugMarker}] export screenshot failed:`, error);
    } finally {
      this.isExportInProgress = false;
    }
  }

  private buildScreenshotFilename(): string {
    const timestamp = new Date().toISOString().replace(/[:.]/g, '-');
    return `solution-view-${timestamp}.png`;
  }

  private async composeExportImageDataUrl(baseMapDataUrl: string): Promise<string> {
    const baseImage = await this.loadImage(baseMapDataUrl);
    const canvas = document.createElement('canvas');
    canvas.width = baseImage.width;
    canvas.height = baseImage.height;
    const context = canvas.getContext('2d');
    if (!context) {
      return baseMapDataUrl;
    }

    context.drawImage(baseImage, 0, 0);
    await this.drawLegendOverlay(context, canvas.width, canvas.height);
    return canvas.toDataURL('image/png');
  }

  private async drawLegendOverlay(
    context: CanvasRenderingContext2D,
    targetWidth: number,
    targetHeight: number,
  ): Promise<void> {
    const mapRoot = this.mapRootContainerRef?.nativeElement;
    const legendHost = document.getElementById('map-view-master-legend') as HTMLElement | null;
    if (!mapRoot || !legendHost || legendHost.offsetParent === null) {
      return;
    }

    const legendToggle = document.getElementById('master-legend-toggle');
    if (legendToggle?.getAttribute('aria-expanded') === 'false') {
      return;
    }

    const mapBounds = mapRoot.getBoundingClientRect();
    const legendBounds = legendHost.getBoundingClientRect();
    if (legendBounds.width <= 0 || legendBounds.height <= 0) {
      return;
    }

    const scaleX = targetWidth / mapBounds.width;
    const scaleY = targetHeight / mapBounds.height;
    const legendX = (legendBounds.left - mapBounds.left) * scaleX;
    const legendY = (legendBounds.top - mapBounds.top) * scaleY;
    const legendWidth = legendBounds.width * scaleX;
    const legendHeight = legendBounds.height * scaleY;

    try {
      const legendDataUrl = this.buildLegendDataUrl(
        legendHost,
        legendBounds.width,
        legendBounds.height,
      );
      const legendImage = await this.loadImage(legendDataUrl);
      context.drawImage(legendImage, legendX, legendY, legendWidth, legendHeight);
    } catch (error: unknown) {
      console.warn(`[MapView][${this.debugMarker}] legend overlay capture failed:`, error);
    }
  }

  private buildLegendDataUrl(legendHost: HTMLElement, width: number, height: number): string {
    const legendClone = this.cloneElementWithInlineStyles(legendHost);
    const serializer = new XMLSerializer();
    const legendMarkup = serializer.serializeToString(legendClone);
    const svgMarkup = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><foreignObject width="100%" height="100%"><div xmlns="http://www.w3.org/1999/xhtml">${legendMarkup}</div></foreignObject></svg>`;
    return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgMarkup)}`;
  }

  private cloneElementWithInlineStyles(sourceElement: Element): Element {
    const clonedElement = sourceElement.cloneNode(false) as Element;
    clonedElement.setAttribute('style', this.serializeComputedStyle(sourceElement));

    sourceElement.childNodes.forEach((childNode) => {
      if (childNode.nodeType === Node.ELEMENT_NODE && childNode instanceof Element) {
        if (childNode.getAttribute('data-export-ignore') === 'true') {
          return;
        }
        clonedElement.appendChild(this.cloneElementWithInlineStyles(childNode));
        return;
      }

      clonedElement.appendChild(childNode.cloneNode(true));
    });

    return clonedElement;
  }

  private serializeComputedStyle(element: Element): string {
    const computedStyle = window.getComputedStyle(element);
    return Array.from(computedStyle)
      .map((propertyName) => `${propertyName}:${computedStyle.getPropertyValue(propertyName)};`)
      .join('');
  }

  private async loadImage(dataUrl: string): Promise<HTMLImageElement> {
    return await new Promise<HTMLImageElement>((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error('Failed to load image'));
      image.src = dataUrl;
    });
  }

  private initMapWhenReady(retries = 15): void {
    const el = this.mapViewContainerRef?.nativeElement;
    if (retries === 15 && el) {
      this.logContainerHierarchy(el);
    }

    console.info(
      `[MapView][${this.debugMarker}] initMapWhenReady retries=${retries} size=${el?.clientWidth ?? 0}x${el?.clientHeight ?? 0}`,
    );
    if (!el || (el.clientWidth === 0 && retries > 0)) {
      setTimeout(() => this.initMapWhenReady(retries - 1), 100);
      return;
    }

    if (el.clientWidth === 0) {
      // Last-resort fallback for debugging layout: force a measurable box.
      el.style.minWidth = '320px';
      el.style.minHeight = '320px';
      el.style.width = '100%';
      el.style.height = '100%';

      const forcedWidth = el.clientWidth;
      const forcedHeight = el.clientHeight;
      console.error(
        `[MapView][${this.debugMarker}] container width is zero (forced size=${forcedWidth}x${forcedHeight})`,
      );
      this.logContainerHierarchy(el);

      if (forcedWidth > 0 && forcedHeight > 0) {
        console.warn(`[MapView][${this.debugMarker}] continuing with forced container dimensions`);
        this.createMapView(el);
        return;
      }

      this.mapErrorMessage = 'Map container has zero width — check layout.';
      this.cdr.detectChanges();
      return;
    }

    this.createMapView(el);
  }

  private createMapView(el: HTMLDivElement): void {
    try {
      console.info(`[MapView][${this.debugMarker}] creating ArcGISMap + ArcGISMapView`);
      this.map = new ArcGISMap({ basemap: this.activeBasemap() });
      this.layerRenderer.initialize(this.map);
      this.manifestRasterLayerService.initialize(this.map);
      this.solutionLayer.initialize(this.map);
      this.setupVectorOverlayLayers();
      this.layerRenderer.syncLayers(this.appState.visibleLayers$());

      this.view = new ArcGISMapView({
        container: el,
        map: this.map,
        center: COLOMBIA_CENTER,
        zoom: COLOMBIA_ZOOM,
        constraints: { minZoom: 4 },
        ui: { components: [] },
      });

      this.addMapWidgets();
      this.setupCustomAoiDrawing();
      this.adminBoundaries.initialize(this.map, this.view);
      this.adminBoundaries.setSupplementalHoverLayers([...this.vectorOverlayLayers.values()]);
      this.registerMapClickHandler();
      void this.syncComparisonMode();

      this.view.when(
        () => console.info(`[MapView][${this.debugMarker}] ready`),
        (err: unknown) => {
          console.error(`[MapView][${this.debugMarker}] failed:`, err);
          this.mapErrorMessage = 'Map failed to initialise — see console.';
          this.cdr.detectChanges();
        },
      );
    } catch (err) {
      console.error(`[MapView][${this.debugMarker}] constructor threw:`, err);
      this.mapErrorMessage = `Map creation error: ${err}`;
      this.cdr.detectChanges();
    }
  }

  private addMapWidgets(): void {
    if (!this.view) {
      return;
    }

    this.scaleBarWidget = new ScaleBar({
      id: 'map-view-scale-bar-widget',
      unit: 'metric',
      view: this.view,
    });

    this.attributionWidget = new Attribution({
      id: 'map-view-attribution-widget',
      view: this.view,
    });

    this.coordinateConversionWidget = new CoordinateConversion({
      id: 'map-view-coordinate-conversion-widget',
      view: this.view,
      multipleConversions: false,
    });

    this.view.ui.add(this.scaleBarWidget, 'bottom-left');
    this.syncCoordinateToolVisibility();
    this.view.ui.add(this.attributionWidget, 'bottom-right');
  }

  private setupCustomAoiDrawing(): void {
    if (!this.map || !this.view) {
      return;
    }

    this.customAoiGraphicsLayer = new GraphicsLayer({
      id: 'map-view-custom-aoi-drawing-layer',
      listMode: 'hide',
    });
    this.map.add(this.customAoiGraphicsLayer);

    this.customAoiSketchViewModel = new SketchViewModel({
      view: this.view,
      layer: this.customAoiGraphicsLayer,
      polygonSymbol: {
        type: 'simple-fill',
        color: [14, 165, 233, 45],
        outline: {
          color: [2, 132, 199, 255],
          width: 2,
        },
      } as never,
      updateOnGraphicClick: false,
    });
    this.customAoiSketchCreateHandle = this.customAoiSketchViewModel.on('create', (event) =>
      this.handleCustomAoiSketchCreate(event as SketchCreateEvent),
    );
  }

  private teardownCustomAoiDrawing(): void {
    this.customAoiSketchCreateHandle?.remove();
    this.customAoiSketchCreateHandle = null;
    this.customAoiSketchViewModel?.destroy();
    this.customAoiSketchViewModel = null;
    this.customAoiGraphicsLayer?.removeAll();
    this.customAoiGraphicsLayer = null;
    this.isCustomAoiDrawActive.set(false);
    this.hasCustomAoiDrawing.set(false);
    this.appState.setCustomAoiDrawStatus('idle');
  }

  private handleCustomAoiSketchCreate(event: SketchCreateEvent): void {
    if (event.state === 'cancel') {
      this.isCustomAoiDrawActive.set(false);
      this.appState.setCustomAoiDrawStatus(this.hasCustomAoiDrawing() ? 'selected' : 'idle');
      return;
    }

    if (event.state !== 'complete') {
      return;
    }

    this.isCustomAoiDrawActive.set(false);
    const polygon = event.graphic?.geometry;
    if (!polygon || polygon.type !== 'polygon') {
      this.appState.setCustomAoiDrawStatus('invalid');
      return;
    }

    const customGeometry = polygonToCustomAoiGeometry(polygon as Polygon);
    if (!customGeometry) {
      this.customAoiGraphicsLayer?.removeAll();
      this.appState.setCustomAoiDrawStatus('invalid');
      return;
    }

    this.hasCustomAoiDrawing.set(true);
    this.appState.selectCustomAOI(customGeometry, {
      name: 'Custom drawn AOI',
      areaKm2: this.calculateAreaKm2(polygon as Polygon),
    });
    this.appState.setRightSidebarMode('aoi');
    this.adminBoundaries.highlightAoiGeometry(polygon);
  }

  private removeMapWidgets(): void {
    if (!this.view) {
      return;
    }

    if (this.scaleBarWidget) {
      this.view.ui.remove(this.scaleBarWidget);
      this.scaleBarWidget.destroy();
      this.scaleBarWidget = null;
    }

    if (this.attributionWidget) {
      this.view.ui.remove(this.attributionWidget);
      this.attributionWidget.destroy();
      this.attributionWidget = null;
    }

    if (this.coordinateConversionWidget) {
      this.view.ui.remove(this.coordinateConversionWidget);
      this.coordinateConversionWidget.destroy();
      this.coordinateConversionWidget = null;
    }
  }

  /**
   * Build one GeoJSONLayer per registered vector overlay (OMEC, RUNAP, …),
   * add it to the map, and start watching its load status so we can show
   * the per-overlay loading banner. We seed each layer's visible/opacity/color
   * from the latest sidebar state in case the row was synced before the map
   * finished initializing.
   */
  private setupVectorOverlayLayers(): void {
    if (!this.map) {
      return;
    }
    for (const config of VECTOR_OVERLAY_CONFIGS) {
      if (this.vectorOverlayLayers.has(config.overlayId)) {
        continue;
      }
      const layer = new GeoJSONLayer({
        id: config.arcgisLayerId,
        url: config.geojsonUrl,
        definitionExpression: config.definitionExpression,
        visible: false,
        opacity: DEFAULT_VECTOR_OVERLAY_OPACITY,
        listMode: 'hide',
        popupEnabled: false,
        outFields: [...config.outFields],
        renderer: this.buildVectorOverlayRenderer({
          fillColor: '#7c3aed',
          fillStyle: 'solid',
          fillDensity: 3,
          borderColor: '#7c3aed',
          borderStyle: 'solid',
          borderWidth: 1,
        }) as never,
      });
      this.map.add(layer);
      this.vectorOverlayLayers.set(config.overlayId, layer);
      this.watchVectorOverlayLoadStatus(config, layer);
      this.applyVectorOverlayState(
        config,
        this.manifestRasterLayerService.getVectorOverlayState(config.overlayId),
      );
    }
  }

  private buildVectorOverlayRenderer(input: {
    fillColor: string;
    fillStyle: VectorOverlayFillStyle;
    fillDensity: number;
    borderColor: string;
    borderStyle: VectorOverlayBorderStyle;
    borderWidth: number;
  }): Record<string, unknown> {
    const [r, g, b] = this.hexToRgb(input.fillColor);
    const [borderR, borderG, borderB] = this.hexToRgb(input.borderColor);
    const fillStyle = this.toArcGisVectorFillStyle(input.fillStyle);
    const fillAlpha = this.toArcGisVectorFillAlpha(input.fillStyle, input.fillDensity);
    const outlineStyle = this.toArcGisVectorOutlineStyle(input.borderStyle);
    const outline = {
      color: [borderR, borderG, borderB, OPAQUE_SYMBOL_ALPHA],
      style: outlineStyle,
      width: input.borderStyle === 'none' ? 0 : input.borderWidth,
    };

    if (input.fillStyle !== 'solid') {
      const patternSize = this.toArcGisFillPatternSize(input.fillDensity);

      return {
        type: 'simple',
        symbol: {
          type: 'picture-fill',
          url: this.buildArcGisFillPatternUrl({
            fillStyle: input.fillStyle,
            r,
            g,
            b,
            alpha: fillAlpha,
            patternSize,
          }),
          width: patternSize,
          height: patternSize,
          outline,
        },
      };
    }

    return {
      type: 'simple',
      symbol: {
        type: 'simple-fill',
        style: fillStyle,
        color: [r, g, b, fillAlpha],
        outline,
      },
    };
  }

  private toArcGisVectorFillStyle(
    fillStyle: VectorOverlayFillStyle,
  ): 'solid' | 'backward-diagonal' | 'diagonal-cross' {
    if (fillStyle === 'hatch') {
      return 'backward-diagonal';
    }
    if (fillStyle === 'mesh') {
      return 'diagonal-cross';
    }
    return 'solid';
  }

  private toArcGisFillPatternSize(fillDensity: number): number {
    const clampedDensity = Math.max(1, Math.min(5, Math.round(fillDensity)));
    return 18 - clampedDensity * 2;
  }

  private buildArcGisFillPatternUrl(input: {
    fillStyle: Exclude<VectorOverlayFillStyle, 'solid'>;
    r: number;
    g: number;
    b: number;
    alpha: number;
    patternSize: number;
  }): string {
    const opacity = input.alpha.toFixed(2);
    if (input.fillStyle === 'dots') {
      return `data:image/svg+xml,${encodeURIComponent(this.buildArcGisDotFillPatternSvg(input, opacity))}`;
    }

    const fillStyle = input.fillStyle === 'hatch' ? 'hatch' : 'mesh';
    const svg = this.buildArcGisLineFillPatternSvg({ ...input, fillStyle }, opacity);
    return `data:image/svg+xml,${encodeURIComponent(svg)}`;
  }

  private buildArcGisDotFillPatternSvg(
    input: {
      r: number;
      g: number;
      b: number;
      patternSize: number;
    },
    opacity: string,
  ): string {
    const dotRadius = 1.25;
    const firstDot = 2;
    const secondDot = input.patternSize / 2 + 2;
    return `
      <svg xmlns="http://www.w3.org/2000/svg" width="${input.patternSize}" height="${input.patternSize}" viewBox="0 0 ${input.patternSize} ${input.patternSize}">
        <circle cx="${firstDot}" cy="${firstDot}" r="${dotRadius}" fill="rgb(${input.r}, ${input.g}, ${input.b})" fill-opacity="${opacity}"/>
        <circle cx="${secondDot}" cy="${secondDot}" r="${dotRadius}" fill="rgb(${input.r}, ${input.g}, ${input.b})" fill-opacity="${opacity}"/>
      </svg>
    `;
  }

  private buildArcGisLineFillPatternSvg(
    input: {
      fillStyle: 'hatch' | 'mesh';
      r: number;
      g: number;
      b: number;
      patternSize: number;
    },
    opacity: string,
  ): string {
    const line = `stroke="rgb(${input.r}, ${input.g}, ${input.b})" stroke-opacity="${opacity}" stroke-width="${input.fillStyle === 'hatch' ? 2 : 1.5}"`;
    const hatchLine = `<line x1="0" y1="0" x2="${input.patternSize}" y2="${input.patternSize}" ${line}/>`;
    const meshLine = `<line x1="0" y1="${input.patternSize}" x2="${input.patternSize}" y2="0" ${line}/>`;
    return `
      <svg xmlns="http://www.w3.org/2000/svg" width="${input.patternSize}" height="${input.patternSize}" viewBox="0 0 ${input.patternSize} ${input.patternSize}">
        ${hatchLine}
        ${input.fillStyle === 'mesh' ? meshLine : ''}
      </svg>
    `;
  }

  private toArcGisVectorFillAlpha(fillStyle: VectorOverlayFillStyle, fillDensity: number): number {
    if (fillStyle === 'solid') {
      return OPAQUE_SYMBOL_ALPHA;
    }
    // Pattern opacity reinforces the density change from the SVG tile spacing.
    const clampedDensity = Math.max(1, Math.min(5, Math.round(fillDensity)));
    return 0.35 + clampedDensity * 0.13;
  }

  private toArcGisVectorOutlineStyle(
    borderStyle: VectorOverlayBorderStyle,
  ): 'none' | 'solid' | 'long-dash' | 'dot' {
    if (borderStyle === 'none') {
      return 'none';
    }
    if (borderStyle === 'dashed') {
      return 'long-dash';
    }
    if (borderStyle === 'dotted') {
      return 'dot';
    }
    return 'solid';
  }

  private hexToRgb(hex: string): [number, number, number] {
    const normalized = hex.replace('#', '');
    if (normalized.length !== 6) {
      return [124, 58, 237];
    }
    const value = Number.parseInt(normalized, 16);
    return [(value >> 16) & 255, (value >> 8) & 255, value & 255];
  }

  private applyVectorOverlayState(
    config: VectorOverlayConfig,
    state: VectorOverlayState | null,
  ): void {
    const layer = this.vectorOverlayLayers.get(config.overlayId);
    if (!layer || !state) {
      return;
    }
    layer.visible = state.visible;
    layer.opacity = state.opacity;
    layer.renderer = this.buildVectorOverlayRenderer({
      fillColor: state.color,
      fillStyle: state.fillStyle,
      fillDensity: state.fillDensity,
      borderColor: state.borderColor,
      borderStyle: state.borderStyle,
      borderWidth: state.borderWidth,
    }) as never;
  }

  private watchVectorOverlayLoadStatus(
    config: VectorOverlayConfig,
    layer: InstanceType<typeof GeoJSONLayer>,
  ): void {
    const existing = this.vectorOverlayLoadStatusHandles.get(config.overlayId);
    existing?.remove();
    const loadingSignal = this.getOrCreateLoadingSignal(config.overlayId);
    const sync = () => {
      loadingSignal.set(layer.loadStatus === 'loading');
    };
    sync();
    const handle = layer.watch('loadStatus', sync);
    this.vectorOverlayLoadStatusHandles.set(config.overlayId, handle);
  }

  private syncVectorOverlayLayerViews(): void {
    for (const config of VECTOR_OVERLAY_CONFIGS) {
      const layer = this.vectorOverlayLayers.get(config.overlayId);
      const state = this.manifestRasterLayerService.getVectorOverlayState(config.overlayId);
      if (layer && state?.visible) {
        this.watchVectorOverlayLayerView(config, layer);
      }
    }
  }

  private watchVectorOverlayLayerView(
    config: VectorOverlayConfig,
    layer: InstanceType<typeof GeoJSONLayer>,
  ): void {
    if (!this.view) {
      return;
    }

    this.vectorOverlayLayerViewHandles.get(config.overlayId)?.remove();
    this.setVectorOverlayRendering(config.overlayId, true);
    const requestId = this.bumpVectorOverlayLayerViewRequest(config.overlayId);

    void this.view
      .whenLayerView(layer)
      .then((layerView) => {
        if (requestId !== this.vectorOverlayLayerViewRequestIds.get(config.overlayId)) {
          return;
        }
        if (!this.manifestRasterLayerService.isLayerVisible(config.overlayId)) {
          this.setVectorOverlayRendering(config.overlayId, false);
          return;
        }

        const sync = () => {
          const isRendering =
            this.manifestRasterLayerService.isLayerVisible(config.overlayId) && layerView.updating;
          this.setVectorOverlayRendering(config.overlayId, isRendering);
        };
        sync();
        const handle = layerView.watch('updating', sync);
        this.vectorOverlayLayerViewHandles.set(config.overlayId, handle);
      })
      .catch((error: unknown) => {
        if (requestId !== this.vectorOverlayLayerViewRequestIds.get(config.overlayId)) {
          return;
        }
        this.setVectorOverlayRendering(config.overlayId, false);
        console.warn(
          `[MapView][${this.debugMarker}] layer view watch failed for "${config.overlayId}"`,
          error,
        );
      });
  }

  private bumpVectorOverlayLayerViewRequest(overlayId: string): number {
    const nextRequestId = (this.vectorOverlayLayerViewRequestIds.get(overlayId) ?? 0) + 1;
    this.vectorOverlayLayerViewRequestIds.set(overlayId, nextRequestId);
    return nextRequestId;
  }

  private getOrCreateLoadingSignal(overlayId: string): ReturnType<typeof signal<boolean>> {
    let existing = this.vectorOverlayLoadingSignals.get(overlayId);
    if (!existing) {
      existing = signal(false);
      this.vectorOverlayLoadingSignals.set(overlayId, existing);
    }
    return existing;
  }

  private getOrCreateRenderingSignal(overlayId: string): ReturnType<typeof signal<boolean>> {
    let existing = this.vectorOverlayRenderingSignals.get(overlayId);
    if (!existing) {
      existing = signal(false);
      this.vectorOverlayRenderingSignals.set(overlayId, existing);
    }
    return existing;
  }

  private setVectorOverlayRendering(overlayId: string, isRendering: boolean): void {
    this.getOrCreateRenderingSignal(overlayId).set(isRendering);
  }

  private syncOperationalLayerViewTracking(): void {
    if (!this.map || !this.view) {
      return;
    }

    const activeLayers = this.map.layers
      .filter((layer) => this.shouldTrackOperationalLayerRendering(layer as Layer))
      .toArray() as Layer[];
    const activeLayerIds = new Set(activeLayers.map((layer) => layer.id));

    for (const layerId of this.operationalLayersById.keys()) {
      if (!activeLayerIds.has(layerId)) {
        this.stopTrackingOperationalLayer(layerId);
      }
    }

    for (const layer of activeLayers) {
      if (this.operationalLayersById.get(layer.id) === layer) {
        continue;
      }
      this.watchOperationalLayerView(layer);
    }
  }

  private shouldTrackOperationalLayerRendering(layer: Layer): boolean {
    if (!layer.id || !layer.visible) {
      return false;
    }
    if (VECTOR_OVERLAY_CONFIGS.some((config) => config.arcgisLayerId === layer.id)) {
      return false;
    }

    const layerWithMetadata = layer as Layer & { listMode?: string; type?: string };
    return layerWithMetadata.listMode !== 'hide' && layerWithMetadata.type !== 'graphics';
  }

  private watchOperationalLayerView(layer: Layer): void {
    if (!this.view) {
      return;
    }

    const layerId = layer.id;
    this.stopTrackingOperationalLayer(layerId);
    this.operationalLayersById.set(layerId, layer);
    this.setOperationalLayerRendering(layerId, true);
    const requestId = this.bumpOperationalLayerViewRequest(layerId);

    void this.view
      .whenLayerView(layer)
      .then((layerView) => {
        if (requestId !== this.operationalLayerViewRequestIds.get(layerId)) {
          return;
        }

        const sync = () => {
          this.setOperationalLayerRendering(layerId, layer.visible && layerView.updating);
        };
        sync();
        const handle = layerView.watch('updating', sync);
        this.operationalLayerViewHandles.set(layerId, handle);
      })
      .catch((error: unknown) => {
        if (requestId !== this.operationalLayerViewRequestIds.get(layerId)) {
          return;
        }
        this.setOperationalLayerRendering(layerId, false);
        console.warn(
          `[MapView][${this.debugMarker}] operational layer view watch failed for "${layerId}"`,
          error,
        );
      });
  }

  private stopTrackingOperationalLayer(layerId: string): void {
    this.operationalLayerViewHandles.get(layerId)?.remove();
    this.operationalLayerViewHandles.delete(layerId);
    this.bumpOperationalLayerViewRequest(layerId);
    this.operationalLayersById.delete(layerId);
    this.setOperationalLayerRendering(layerId, false);
  }

  private bumpOperationalLayerViewRequest(layerId: string): number {
    const nextRequestId = (this.operationalLayerViewRequestIds.get(layerId) ?? 0) + 1;
    this.operationalLayerViewRequestIds.set(layerId, nextRequestId);
    return nextRequestId;
  }

  private getOrCreateOperationalRenderingSignal(
    layerId: string,
  ): ReturnType<typeof signal<boolean>> {
    let existing = this.operationalLayerRenderingSignals.get(layerId);
    if (!existing) {
      existing = signal(false);
      this.operationalLayerRenderingSignals.set(layerId, existing);
    }
    return existing;
  }

  private setOperationalLayerRendering(layerId: string, isRendering: boolean): void {
    this.getOrCreateOperationalRenderingSignal(layerId).set(isRendering);
  }

  private isAnyOperationalLayerRendering(): boolean {
    for (const isRendering of this.operationalLayerRenderingSignals.values()) {
      if (isRendering()) {
        return true;
      }
    }
    return false;
  }

  private isAnyVectorOverlayLoading(): boolean {
    for (const config of VECTOR_OVERLAY_CONFIGS) {
      if (this.getOrCreateLoadingSignal(config.overlayId)()) {
        return true;
      }
    }
    return false;
  }

  private isRasterLayerLoading(): boolean {
    return this.manifestRasterLayerService.isLayerRendering$();
  }

  private activeLoadingOverlayKey(): string {
    for (const config of VECTOR_OVERLAY_CONFIGS) {
      if (this.getOrCreateLoadingSignal(config.overlayId)()) {
        return config.loadingI18nKey;
      }
    }
    // Default to OMEC label when nothing is loading (banner is hidden anyway).
    return VECTOR_OVERLAY_CONFIGS[0]?.loadingI18nKey ?? 'mapView.loadingOmecs';
  }

  private activeLayerLoadingKey(): string {
    if (this.isSolutionLoading()) {
      return 'mapView.loadingSolution';
    }
    if (this.isAnyVectorOverlayLoading()) {
      return this.activeLoadingOverlayKey();
    }
    return 'mapView.loadingLayer';
  }

  private registerMapClickHandler(): void {
    if (!this.view) {
      return;
    }
    this.mapClickHandle?.remove();
    // immediate-click fires before click, so the boundary click handler can wait
    // for this result and act only when no vector overlay was under the pointer.
    let overlayHit = Promise.resolve(false);
    this.adminBoundaries.setClickClaim(() => overlayHit);
    this.mapClickHandle = this.view.on('immediate-click', (event) => {
      overlayHit = this.handleVectorOverlayMapClick(event);
    });
  }

  private async handleVectorOverlayMapClick(event: {
    x: number;
    y: number;
    mapPoint?: Point | null;
  }): Promise<boolean> {
    const overlays = this.visibleInteractiveVectorOverlays();
    // The layer drawn on top gets the click: a boundary above these overlays keeps it.
    const boundaryOnTop =
      overlays.length > 0 && (await this.adminBoundaries.isBoundaryOnTopAt(event.x, event.y));
    for (const config of boundaryOnTop ? [] : overlays) {
      const didHit = await this.showVectorOverlayPopupIfHit(
        config,
        event.mapPoint ?? null,
        event.x,
        event.y,
      );
      if (didHit) {
        return true;
      }
    }
    // The click left the previous overlay area, so its popup no longer applies.
    if (this.hasVectorOverlayPopup) {
      this.hasVectorOverlayPopup = false;
      this.view?.closePopup();
    }
    return false;
  }

  /**
   * Return visible vector overlays in the user's selected-layer order when
   * available. Boundary rows can cover broad areas (or all of Colombia), so the
   * actual ArcGIS hit test is the source of truth for whether RUNAP/OMEC wins.
   */
  private visibleInteractiveVectorOverlays(): VectorOverlayConfig[] {
    const visibleByOverlayId = new Map(
      VECTOR_OVERLAY_CONFIGS.filter((config) =>
        this.manifestRasterLayerService.isLayerVisible(config.overlayId),
      ).map((config) => [config.overlayId, config]),
    );
    if (visibleByOverlayId.size === 0) {
      return [];
    }

    const entries = this.appState.selectedLegendLayers$();
    const orderedConfigs: VectorOverlayConfig[] = [];
    for (const entry of entries) {
      const config = visibleByOverlayId.get(entry.id);
      if (config) {
        orderedConfigs.push(config);
        visibleByOverlayId.delete(entry.id);
      }
    }

    return [
      ...orderedConfigs,
      ...VECTOR_OVERLAY_CONFIGS.filter((config) => visibleByOverlayId.has(config.overlayId)),
    ];
  }

  private async showVectorOverlayPopupIfHit(
    config: VectorOverlayConfig,
    mapPoint: Point | null,
    screenX: number,
    screenY: number,
  ): Promise<boolean> {
    const layer = this.vectorOverlayLayers.get(config.overlayId);
    if (!this.view || !mapPoint || !layer) {
      return false;
    }
    const view = this.view;
    if (!this.manifestRasterLayerService.isLayerVisible(config.overlayId)) {
      return false;
    }

    try {
      if (layer.loadStatus === 'not-loaded') {
        await layer.load();
      }
      const cachedHit = this.adminBoundaries.getRecentHoverGraphic(layer, screenX, screenY);
      const hitTest = cachedHit
        ? null
        : await view.hitTest({ x: screenX, y: screenY }, { include: [layer] });
      const firstGraphicHit = hitTest?.results.find((result) => result.type === 'graphic');
      const hit =
        cachedHit ?? (firstGraphicHit?.type === 'graphic' ? firstGraphicHit.graphic : null);
      if (!hit) {
        return false;
      }
      // Draw the click feedback before popup/state work so selection feels immediate.
      const highlightGeometry = (hit.geometry as Geometry | null) ?? mapPoint;
      this.adminBoundaries.highlightAoiGeometry(highlightGeometry);

      const attributes = hit.attributes as Record<string, unknown>;
      const rawName = `${attributes[config.nameField] ?? ''}`.trim();
      const rawId = `${attributes[config.idField] ?? ''}`.trim();
      const subtype = config.subtypeField ? `${attributes[config.subtypeField] ?? ''}`.trim() : '';
      const detailLines = config.popupFields
        .map(({ field, label }) => {
          const raw = attributes[field];
          const value = raw === null || raw === undefined ? '' : `${raw}`.trim();
          if (!value) {
            return '';
          }
          return label ? `${label}: ${value}` : value;
        })
        .filter((line) => line.length > 0)
        .join('<br/>');
      const aoiName = rawName || (rawId ? `${config.fallbackName} ${rawId}` : config.fallbackName);
      const aoiId = rawId || aoiName;

      try {
        await view.openPopup({
          location: mapPoint,
          title: aoiName,
          content: detailLines || config.fallbackName,
        });
        this.hasVectorOverlayPopup = true;
      } catch (popupError) {
        console.warn(
          `[MapView][${this.debugMarker}] ${config.aoiType} popup open failed:`,
          popupError,
        );
      }
      this.appState.selectAOI({
        id: `${config.aoiType}:${aoiId}`,
        name: aoiName,
        type: config.aoiType,
        subtype: subtype || undefined,
        geometryUrl: config.geojsonUrl,
        areaKm2: this.calculateAreaKm2(hit.geometry as Geometry | null),
      });
      this.appState.setRightSidebarMode('aoi');
      return true;
    } catch (error) {
      console.warn(
        `[MapView][${this.debugMarker}] ${config.aoiType} identify query failed:`,
        error,
      );
      return false;
    }
  }

  private calculateAreaKm2(geometry: Geometry | null): number | undefined {
    if (!geometry || geometry.type !== 'polygon') {
      return undefined;
    }

    const area = geometryEngine.geodesicArea(geometry as Polygon, 'square-kilometers');
    return Number.isFinite(area) ? Math.abs(area) : undefined;
  }

  private async syncComparisonMode(): Promise<void> {
    if (!this.map || !this.view) {
      return;
    }

    const activeSolutionId = this.getSolutionId(this.appState.activeSolution$());
    const comparisonSolutionId = this.getSolutionId(this.appState.comparisonSolution$());
    const shouldShowComparison =
      this.appState.rightSidebarMode$() === 'comparison' &&
      !!activeSolutionId &&
      !!comparisonSolutionId;
    const visualizationMode = this.appState.comparisonVisualizationMode$();
    console.info(
      `[MapView][${this.debugMarker}] comparison check mode=${this.appState.rightSidebarMode$()} viz=${visualizationMode} active=${activeSolutionId ?? 'none'} candidate=${comparisonSolutionId ?? 'none'} enabled=${shouldShowComparison}`,
    );
    // Ignore stale async layer loads when users switch solutions quickly.
    const requestId = ++this.comparisonSyncRequestId;

    if (!shouldShowComparison) {
      this.teardownComparisonSwipeWidget();
      this.adminBoundaries.setAoiHighlightVisible(true);
      if (activeSolutionId && this.solutionLayer.isComparisonModeActive()) {
        await this.solutionLayer.showSolution(activeSolutionId, { syncAppState: false });
        if (requestId !== this.comparisonSyncRequestId) {
          return;
        }
      } else {
        this.solutionLayer.exitComparisonMode();
      }
      return;
    }

    const previousPosition =
      this.comparisonSwipeWidget && 'position' in this.comparisonSwipeWidget
        ? (this.comparisonSwipeWidget as unknown as { position: number }).position
        : 50;
    const comparisonKey = `${activeSolutionId}::${comparisonSolutionId}::${visualizationMode}`;
    const swipeNeedsRebuild =
      visualizationMode === 'swipe' && this.comparisonSwipeWidget === null;
    if (
      comparisonKey === this.lastComparisonKey &&
      this.solutionLayer.hasExclusiveComparisonLayers(activeSolutionId, comparisonSolutionId) &&
      !swipeNeedsRebuild
    ) {
      return;
    }

    this.teardownComparisonSwipeWidget();
    this.hideComparisonAoiOverlays();
    if (!this.solutionLayer.hasExclusiveComparisonLayers(activeSolutionId, comparisonSolutionId)) {
      await this.solutionLayer.showComparison(activeSolutionId, comparisonSolutionId);
      if (requestId !== this.comparisonSyncRequestId) {
        return;
      }
      if (!this.solutionLayer.hasComparisonSolutions(activeSolutionId, comparisonSolutionId)) {
        // Comparison load failed (or was interrupted): keep key unset so future attempts can retry.
        this.lastComparisonKey = '';
        console.error(
          `[MapView][${this.debugMarker}] comparison layers unavailable after load attempt`,
        );
        return;
      }
    }
    this.solutionLayer.applyComparisonVisualizationMode(visualizationMode);
    if (requestId !== this.comparisonSyncRequestId) {
      return;
    }

    if (visualizationMode === 'swipe') {
      const exclusiveLayers = this.solutionLayer.prepareExclusiveSwipeLayers();
      if (!exclusiveLayers) {
        this.lastComparisonKey = '';
        return;
      }
      try {
        await this.setupComparisonSwipeWidget(requestId, previousPosition, exclusiveLayers);
        if (this.comparisonSwipeWidget && this.isCurrentComparisonSync(requestId)) {
          this.lastComparisonKey = comparisonKey;
        }
      } catch (error) {
        this.lastComparisonKey = '';
        console.error(`[MapView][${this.debugMarker}] failed to attach Swipe widget:`, error);
      }
      return;
    }

    this.lastComparisonKey = comparisonKey;
  }

  private async setupComparisonSwipeWidget(
    requestId: number,
    position = 50,
    comparisonLayers: {
      baselineLayer: unknown;
      candidateLayer: unknown;
    },
  ): Promise<void> {
    if (!this.isCurrentComparisonSync(requestId)) {
      return;
    }

    const Swipe = await this.getSwipeConstructor();
    if (!this.isCurrentComparisonSync(requestId)) {
      return;
    }

    const parentEl = this.comparisonSwipeContainerRef?.nativeElement;
    if (!this.view || !parentEl) {
      return;
    }

    const hostEl = document.createElement('div');
    hostEl.id = 'map-view-comparison-swipe-host';
    hostEl.style.cssText = 'position:absolute;inset:0;width:100%;height:100%';
    parentEl.appendChild(hostEl);
    this.comparisonSwipeHostEl = hostEl;

    this.comparisonSwipeWidget = new Swipe({
      id: 'map-view-comparison-swipe-widget',
      container: hostEl,
      view: this.view,
      leadingLayers: [comparisonLayers.baselineLayer],
      trailingLayers: [comparisonLayers.candidateLayer],
      direction: 'horizontal',
      position,
    });
    this.comparisonSwipeWidget.leadingLayers?.removeAll();
    this.comparisonSwipeWidget.leadingLayers?.add(comparisonLayers.baselineLayer);
    this.comparisonSwipeWidget.trailingLayers?.removeAll();
    this.comparisonSwipeWidget.trailingLayers?.add(comparisonLayers.candidateLayer);
    console.info(`[MapView][${this.debugMarker}] Swipe widget created (position=${position})`);
  }

  private hideComparisonAoiOverlays(): void {
    this.adminBoundaries.setAoiHighlightVisible(false);
    if (this.customAoiGraphicsLayer) {
      this.customAoiGraphicsLayer.removeAll();
      this.hasCustomAoiDrawing.set(false);
    }
  }

  private isCurrentComparisonSync(requestId: number): boolean {
    return requestId === this.comparisonSyncRequestId;
  }

  private teardownComparisonSwipeWidget(): void {
    if (this.comparisonSwipeWidget) {
      this.comparisonSwipeWidget.destroy();
      this.comparisonSwipeWidget = null;
    }
    if (this.comparisonSwipeHostEl) {
      this.comparisonSwipeHostEl.remove();
      this.comparisonSwipeHostEl = null;
    }
    this.lastComparisonKey = '';
  }

  private async getSwipeConstructor(): Promise<SwipeConstructor> {
    if (this.swipeConstructor) {
      return this.swipeConstructor;
    }

    // Lazy import prevents ArcGIS CSS side-effects during unit-test bootstrap.
    const swipeModule = await import('@arcgis/core/widgets/Swipe');
    this.swipeConstructor = swipeModule.default as unknown as SwipeConstructor;
    return this.swipeConstructor;
  }

  private getSolutionId(solution: Solution | null): string | null {
    const metadata = solution?.metadata;
    const solutionId = metadata ? metadata['solutionId'] : null;
    return typeof solutionId === 'string' && solutionId.length > 0 ? solutionId : null;
  }

  private logContainerHierarchy(el: HTMLDivElement): void {
    const debugNodes: (HTMLElement | null)[] = [
      el,
      el.parentElement,
      el.parentElement?.parentElement ?? null,
      el.parentElement?.parentElement?.parentElement ?? null,
      el.parentElement?.parentElement?.parentElement?.parentElement ?? null,
    ];

    debugNodes.forEach((node, index) => {
      if (!node) {
        return;
      }

      const rect = node.getBoundingClientRect();
      const computedStyle = window.getComputedStyle(node);
      console.info(
        `[MapView][${this.debugMarker}] hierarchy[${index}] id=${node.id || '(none)'} tag=${node.tagName.toLowerCase()} display=${computedStyle.display} size=${Math.round(rect.width)}x${Math.round(rect.height)}`,
      );
    });
  }

  private syncCoordinateToolVisibility(): void {
    if (!this.view || !this.coordinateConversionWidget) {
      return;
    }

    if (this.isCoordinateToolEnabled) {
      this.view.ui.remove(this.coordinateConversionWidget);
      this.view.ui.add(this.coordinateConversionWidget, { position: 'top-left', index: 0 });
      return;
    }

    this.view.ui.remove(this.coordinateConversionWidget);
  }
}
