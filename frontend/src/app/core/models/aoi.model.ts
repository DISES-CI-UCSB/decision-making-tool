import type { CustomPolygonMetricsGeometry } from './metric-value.model';

export type AoiType = 'municipality' | 'department' | 'sirap' | 'omec' | 'runap' | 'custom';
export type BoundaryGeometrySelection = 'whole-feature' | 'component';

export const PRODUCTION_SIRAP_BOUNDARY_SOURCE = {
  layerKey: 'siraps',
  sourceId: 'aoi-siraps-combined-colombia',
  pathname: 'inputs/boundaries/sirap/siraps_merged_polygon_v2.geojson',
  sha256: '2a44a7a4726448959432924a11703250a444fe9e06be3324563e7b89d14912de',
  featureCount: 10,
} as const;

export const UPDATED_TERRITORIAL_SIRAP_BOUNDARY_SOURCE = {
  layerKey: 'siraps_territorial_updated',
  sourceId: 'aoi-siraps-territorial-updated-colombia',
  pathname: 'inputs/boundaries/sirap/siraps_territorial_authoritative_v3.geojson',
  sha256: '7826e6cc0c34eb69446bb410427d8023415d6886339b624a2c0a6b990000db5d',
  featureCount: 6,
} as const;

export const MARINE_SIRAP_BOUNDARY_SOURCE = {
  layerKey: 'siraps_marine',
  sourceId: 'aoi-siraps-marine-colombia',
  localPathname: 'data/boundaries/siraps_marine_caribe_pacifico_v1.geojson',
  pathname:
    'inputs/boundaries/sirap/v1/sha256-183dce77b1695649926c91d2fd1f6ed4b973cc336c3816035b4c91dccd9e6149/siraps_marine_caribe_pacifico_v1.geojson',
  sha256: '183dce77b1695649926c91d2fd1f6ed4b973cc336c3816035b4c91dccd9e6149',
  featureCount: 2,
} as const;

export const METRIC_COMPATIBLE_SIRAP_BOUNDARY_SOURCES = [
  {
    layerKey: UPDATED_TERRITORIAL_SIRAP_BOUNDARY_SOURCE.layerKey,
    sourceId: UPDATED_TERRITORIAL_SIRAP_BOUNDARY_SOURCE.sourceId,
  },
  {
    layerKey: 'siraps_thematic',
    sourceId: 'aoi-siraps-thematic-colombia',
  },
  {
    layerKey: MARINE_SIRAP_BOUNDARY_SOURCE.layerKey,
    sourceId: MARINE_SIRAP_BOUNDARY_SOURCE.sourceId,
  },
] as const;

export interface AOI {
  id: string;
  name: string;
  type: AoiType;
  /**
   * Optional secondary label (e.g. RUNAP management category like "Parque
   * Nacional Natural"). When present, the AOI panel surfaces this above the
   * name instead of the generic `type` label.
   */
  subtype?: string;
  geometryUrl: string;
  /** Canonical application layer key for a boundary-backed AOI. */
  boundarySourceLayerKey?: string;
  /** Canonical source/configuration ID for a boundary-backed AOI. */
  boundarySourceId?: string;
  /** Actual geometry selected from the source feature, independent of UI toggle state. */
  boundaryGeometrySelection?: BoundaryGeometrySelection;
  /** Browser-computed selected AOI area, used for local percentage metrics. */
  areaKm2?: number;
}

/** A custom area read from a user's shapefile, on its way from the sidebar to the map. */
export interface CustomAoiUpload {
  /** File name without extension; becomes the area's name. */
  name: string;
  geometry: CustomPolygonMetricsGeometry;
  /** The same shape as ArcGIS rings (clockwise outers) in WGS84, for drawing on the map. */
  rings: number[][][];
  simplified: boolean;
  /** True when no .prj came with the file, so its coordinates were taken to be lon/lat. */
  assumedLonLat: boolean;
}
