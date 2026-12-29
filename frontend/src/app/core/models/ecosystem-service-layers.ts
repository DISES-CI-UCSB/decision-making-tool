import type { RuntimeLayerManifest, RuntimeLayerManifestLayer } from './layer-manifest.model';

/** Feature ids the solver uses for the two ecosystem services (goals `features.other`). */
export const ECOSYSTEM_SERVICE_FEATURE_IDS = ['carbono', 'agua_dulce'] as const;

export type EcosystemServiceFeatureId = (typeof ECOSYSTEM_SERVICE_FEATURE_IDS)[number];

export function isEcosystemServiceFeatureId(id: string): id is EcosystemServiceFeatureId {
  return (ECOSYSTEM_SERVICE_FEATURE_IDS as readonly string[]).includes(id);
}

const CATEGORY_ID = 'environmental_services';

type SupplementalLayer = Omit<RuntimeLayerManifestLayer, 'displayUrl'> & {
  id: EcosystemServiceFeatureId;
  /** Key in `hydrationPackage.metricLayers` that holds the public source raster. */
  hydrationKey: string;
};

const SHARED_LAYER_FIELDS = {
  tooltip: null,
  dataRole: 'feature_layer',
  category: CATEGORY_ID,
  roleInMetricCalculation: 'none',
  metadataUrl: null,
  compressedDataForLiveMetricsUrl: null,
  precomputedMetricUrls: {},
} as const;

const SUPPLEMENTAL_LAYERS: readonly SupplementalLayer[] = [
  {
    ...SHARED_LAYER_FIELDS,
    id: 'carbono',
    hydrationKey: 'biomasa',
    englishLabel: 'Carbon storage',
    spanishLabel: 'Almacenamiento de carbono',
    description: 'Above- and belowground biomass carbon (Spawn et al. 2020).',
    rendering: {
      valueType: 'continuous',
      renderMode: 'gradient',
      minValue: 0,
      maxValue: 280,
      // The source GeoTIFF's NoData is the float32 minimum.
      noDataValue: -3.4028234663852886e38,
      startColor: '#ccfbf1',
      endColor: '#0f766e',
    },
  },
  {
    ...SHARED_LAYER_FIELDS,
    id: 'agua_dulce',
    hydrationKey: 'recarga_agua',
    englishLabel: 'Groundwater recharge',
    spanishLabel: 'Recarga de aguas subterráneas',
    description: 'Areas with moderate to high groundwater recharge potential (IDEAM).',
    rendering: {
      valueType: 'binary',
      renderMode: 'mask',
      selectedValue: 1,
      selectedColor: '#0369a1',
      noDataValue: 255,
    },
  },
];

/**
 * The published layer manifest has no display layers for the two ecosystem services yet, so
 * they are added here from the source rasters its hydration package already points at. A
 * manifest release that ships a layer with the same id takes precedence.
 */
export function withEcosystemServiceLayers(manifest: RuntimeLayerManifest): RuntimeLayerManifest {
  const metricLayers = (
    manifest as { hydrationPackage?: { metricLayers?: Record<string, { url?: string }> } }
  ).hydrationPackage?.metricLayers;
  const existingIds = new Set(manifest.layers?.map((layer) => layer.id));
  const added = SUPPLEMENTAL_LAYERS.flatMap(({ hydrationKey, ...layer }) => {
    const displayUrl = metricLayers?.[hydrationKey]?.url;
    return displayUrl && !existingIds.has(layer.id) ? [{ ...layer, displayUrl }] : [];
  });
  if (added.length === 0) {
    return manifest;
  }

  const addedIds = added.map((layer) => layer.id);
  const categories = manifest.categories.some((category) => category.id === CATEGORY_ID)
    ? manifest.categories.map((category) =>
        category.id === CATEGORY_ID
          ? { ...category, layerIds: [...category.layerIds, ...addedIds] }
          : category,
      )
    : [
        ...manifest.categories,
        {
          id: CATEGORY_ID,
          englishLabel: 'Environmental Services',
          spanishLabel: 'Servicios ecosistémicos',
          layerIds: addedIds,
        },
      ];

  return { ...manifest, categories, layers: [...manifest.layers, ...added] };
}
