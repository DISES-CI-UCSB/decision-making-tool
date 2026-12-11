"""Tier 1 metric catalog.

Stable IDs, labels, units, format hints, and source notes for all Tier 1
metrics emitted by this batch. Metric numbers reference rows in
docs/design/DISES Metrics - Finalized Metrics.csv.

T2 metrics (9 single-solution, computed in this MVP):
  4, 17, 18, 30, 31, 32, 36, 59, 60

Marine ecosystem metrics:
  35, 36, 37       (categorical classes from marine_ecosystems.tif)

T6 metrics added (17 additional):
  Carbon:             5, 39, 41, 43
  Water:              6, 44
  Protected areas:    63, 64, 66
  AOI percentage:     19
  Land cover:         9, 51, 52, 54, 55, 56  (coberturas.tif — class IDs 1=forest/semi-natural, 2=agri, 3=wetland, 4=water, 5=artificial)
  Comparison:         70, 71, 72  (deferred pairwise)

Cultural & ethnic territories percent/area breakdown (UCS-239, 3 additional):
  78 — % overlap with 'comunidades' (community councils) alone
  79 — % overlap with the union of 'resguardos' + 'comunidades' (combined)
  80 — km² area of that same union (combined)
  These use the new `layer_ids` field (multiple layers, unioned) instead of `layer_id`.

T10 metrics added (9 additional, species):
  Richness:           21, 22, 23, 24, 25  (per-class species counts)
  Threatened:         26, 3                (CR/EN/VU non-fish; secured @ solution target %)
  Endemic:            27                   (Colombia-endemic non-fish with solution coverage)
  Country share:      28                   (selected species count / solution summary-CSV species total × 100)

Edit METRIC_CATALOG below if the Tier 1 scope changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from public_data_host import public_data_host
from solution_domain import SolutionDomain

# Off-manifest fallback sources; DMT_PUBLIC_DATA_HOST moves them off Vercel Blob (UCS-410).
_PUBLIC_BLOB_HOST = public_data_host()

MetricFormatHint = Literal["number", "percent", "currency", "ratio", "index"]
MetricKind = Literal[
    "metadata_summary",
    "metadata_coverage",
    "selected_area",
    "national_percent",
    # Percentage of the current boundary (or nation) that is selected.
    # Not_applicable at national scope (overlaps #17); computable at sub-national.
    "aoi_percent",
    "binary_overlap_area",
    "binary_overlap_percent_of_selected",
    # Percentage of planning-valid AOI cells (boundary / nation), not solution-selected cells.
    "binary_overlap_percent_of_aoi",
    # Categorical layer: selected area whose class ID belongs to the metric's class set.
    "categorical_overlap_area",
    # Continuous layer: sum(pixel_value × pixel_area_km²) for selected cells.
    "weighted_sum",
    # Continuous layer: (selected weighted_sum / valid weighted_sum) × 100.
    "weighted_percent_of_national",
    # Species range overlap (computed by the species accumulator, not per-scope rasters).
    # Distinct kinds let the frontend label/format each consistently with its number.
    "species_group_coverage",             # #2: species meeting target by taxonomic group/IUCN
    "species_richness",                  # #21–#25: count of species in a class bucket
    "species_threatened_count",          # #26: count of CR/EN/VU non-fish present
    "species_endemic_count",             # #27: count of Colombia-endemic non-fish present
    "species_threatened_secured",        # #3:  threatened species with coverage >= solution target %
    "species_pct_of_national",           # #28: present species / summary-CSV species total × 100
    # Metric defined but required data layer not yet available.
    "blocked_no_data",
    "deferred_pairwise",
]

# Class-bucket discriminator for the five richness metrics (#21–#25).
# Aligned with species_data.CLASS_BUCKETS.  Values are the keys main.py uses
# to look up SpeciesScopeMetrics fields.
SpeciesBucket = Literal["mammals", "birds", "amphibians", "reptiles", "plants"]


@dataclass(frozen=True)
class MetricDefinition:
    metric_id: str
    metric_number: int
    label_key: str
    english_label: str
    spanish_label: str
    unit: str | None
    format_hint: MetricFormatHint
    source_note: str
    kind: MetricKind
    layer_id: str | None = None
    # For metrics that depend on more than one manifest layer, unioned together
    # (e.g. "overlap with either of two territory layers"). Mutually exclusive
    # with layer_id — set at most one of the two. See calculator_registry's
    # *_UNION_BY_METRIC_ID dicts and main.py's union-aware dispatch branches.
    layer_ids: tuple[str, ...] | None = None
    # URL used when the layer is NOT registered in the Vercel manifest.
    off_manifest_url: str | None = None
    # Rendering hint for off-manifest layers (e.g. {"valueType":"binary","selectedValue":3}).
    # Falls back to manifest rendering when the layer IS in the manifest.
    off_manifest_rendering: dict[str, Any] | None = field(default=None, compare=False)
    # For species_richness metrics (#21–#25): which class bucket this entry counts.
    # Ignored for all other kinds.
    species_bucket: SpeciesBucket | None = None
    # Domains where this metric may be computed. Existing metrics default to land.
    applicable_domains: frozenset[SolutionDomain] = frozenset({"land"})


# Current national coberturas.tif encoding. Classic IDEAM CLC Level 1 was
# 1=artificial … 5=water; this raster is remapped and class 2 stayed agri.
COBERTURAS_SELECTED_VALUE_BY_LAYER_ID: dict[str, int] = {
    "coberturas_forests_and_semi_natural_areas": 1,
    "coberturas_agricultural_areas": 2,
    "coberturas_agriculture": 2,
    "coberturas_wetlands": 3,
    "coberturas_water_bodies": 4,
    "coberturas_artificial_surfaces": 5,
}
NATIONAL_COBERTURAS_BLOB_PATH = "boundaries/coberturas.tif"


def coberturas_binary_rendering(layer_id: str) -> dict[str, Any]:
    return {
        "valueType": "binary",
        "selectedValue": COBERTURAS_SELECTED_VALUE_BY_LAYER_ID[layer_id],
    }


# Order here is the order written into the per-solution JSON output.
METRIC_CATALOG: tuple[MetricDefinition, ...] = (
    # --- T2: originally ported metrics ---
    MetricDefinition(
        metric_id="conservation_goals_met",
        metric_number=1,
        label_key="metrics.tier1.conservation_goals_met",
        english_label="Conservation Goals Met",
        spanish_label="Metas de conservación cumplidas",
        unit="%",
        format_hint="percent",
        source_note="Reads pctTargetsMet from solution summaryMetrics in the manifest.",
        kind="metadata_summary",
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="species_groups_protected",
        metric_number=2,
        label_key="metrics.tier1.species_groups_protected",
        english_label="Species Groups Protected",
        spanish_label="Grupos de especies protegidos",
        unit="count",
        format_hint="number",
        source_note=(
            "Counts modeled non-fish species with usable range rasters whose "
            "solution coverage meets the solution target, grouped by taxonomic "
            "bucket and IUCN status in metric.details."
        ),
        kind="species_group_coverage",
    ),
    MetricDefinition(
        metric_id="ecosystem_coverage",
        metric_number=4,
        label_key="metrics.tier1.ecosystem_coverage",
        english_label="Ecosystem Coverage",
        spanish_label="Cobertura de ecosistemas",
        unit="km2",
        format_hint="number",
        source_note=(
            "Selected area intersected with valid biome_id classes 1–430 in the "
            "authoritative IAvH 2024 ecosystem raster."
        ),
        kind="categorical_overlap_area",
        layer_id="ecosistemas_IAVH_2024",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/ecosystems/"
            "ecosistemas_IAVH_2024.tif"
        ),
    ),
    # --- T10: species (#3 grouped with the other threatened-species metric) ---
    MetricDefinition(
        metric_id="threatened_species_secured",
        metric_number=3,
        label_key="metrics.tier1.threatened_species_secured",
        english_label="Threatened Species Secured",
        spanish_label="Especies amenazadas aseguradas",
        unit="count",
        format_hint="number",
        source_note=(
            "Count of CR/EN/VU non-fish species (Actinopteri excluded) where "
            "(species range ∩ priority area within scope) / (species range within scope) "
            "× 100 ≥ the solution target percent (structured species metadata is "
            "authoritative, with legacy solution-token fallback).  Pool of 213 threatened "
            "species from biomod_spp_ranges_updatedIUCN.csv.  Per-scope denominator "
            "means a species is 'secured in this region' when ≥ target % of its "
            "range *within this region* falls inside the priority area."
        ),
        kind="species_threatened_secured",
    ),
    # --- T6: additional metrics ---
    MetricDefinition(
        metric_id="carbon_storage_biomass",
        metric_number=5,
        label_key="metrics.tier1.carbon_storage_biomass",
        english_label="Carbon Storage Capacity",
        spanish_label="Capacidad de almacenamiento de carbono",
        unit="Mg·km²",
        format_hint="number",
        source_note=(
            "Weighted sum: pixel_value × pixel_area_km² for selected cells. "
            "Layer: biomasa_areara+subterranea_1km.tif (above + below-ground biomass). "
            "Unit is native raster units (assumed Mg/ha) × km² per pixel; "
            "multiply by 100 to convert to total Mg if layer is in Mg/ha."
        ),
        kind="weighted_sum",
        layer_id="biomasa",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/biomass/"
            "biomasa_areara+subterranea_1km.tif"
        ),
    ),
    MetricDefinition(
        metric_id="water_regulation_area",
        metric_number=6,
        label_key="metrics.tier1.water_regulation_area",
        english_label="Water Regulation Services Area",
        spanish_label="Área con regulación hídrica",
        unit="km2",
        format_hint="number",
        source_note=(
            "km² of selected area overlapping the moderate-to-high groundwater recharge "
            "zone (recarga_agua_subterranea_moderado_alto.tif). Binary presence/absence "
            "layer — not a continuous capacity index."
        ),
        kind="binary_overlap_area",
        layer_id="recarga_agua",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/ground_water_recharge/"
            "recarga_agua_subterranea_moderado_alto.tif"
        ),
    ),
    MetricDefinition(
        metric_id="agricultural_area",
        metric_number=9,
        label_key="metrics.tier1.agricultural_area",
        english_label="Conservation Area on Agricultural Land",
        spanish_label="Área de conservación en terrenos agrícolas",
        unit="km2",
        format_hint="number",
        source_note=(
            "km² of selected area classified as Territorios Agrícolas (class 2) in coberturas.tif. "
            "CORINE Land Cover Level 1 adapted for Colombia. "
            "Class 2 = agriculture (pasture + crops combined at Level 1 resolution)."
        ),
        kind="binary_overlap_area",
        layer_id="coberturas_agriculture",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_agriculture"),
    ),
    # --- T2 (continued) ---
    MetricDefinition(
        metric_id="national_contribution",
        metric_number=17,
        label_key="metrics.tier1.national_contribution",
        english_label="National Contribution",
        spanish_label="Contribución nacional",
        unit="%",
        format_hint="percent",
        source_note="Selected km² divided by total valid km² in the solution raster.",
        kind="national_percent",
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="priority_area_in_region",
        metric_number=18,
        label_key="metrics.tier1.priority_area_total",
        english_label="Priority Area (Selected)",
        spanish_label="Área prioritaria seleccionada",
        unit="km2",
        format_hint="number",
        source_note="Total selected km² from the solution raster (national scope).",
        kind="selected_area",
        applicable_domains=frozenset({"land", "marine"}),
    ),
    # --- T6 (continued) ---
    MetricDefinition(
        metric_id="priority_area_pct_of_region",
        metric_number=19,
        label_key="metrics.tier1.priority_area_pct_of_region",
        english_label="Priority Area % of Region",
        spanish_label="Área prioritaria como % de la región",
        unit="%",
        format_hint="percent",
        source_note=(
            "Selected area / valid area in the current scope × 100. "
            "Meaningful only at sub-national boundary scope (departments, municipalities, SIRAPs); "
            "marked not_applicable at national scope where #17 already provides this value."
        ),
        kind="aoi_percent",
        applicable_domains=frozenset({"land", "marine"}),
    ),
    # --- T2 (continued) ---
    MetricDefinition(
        metric_id="ecosystem_coverage_paramo",
        metric_number=30,
        label_key="metrics.tier1.ecosystem_paramo",
        english_label="Ecosystem Coverage - Páramo",
        spanish_label="Cobertura de páramo",
        unit="km2",
        format_hint="number",
        source_note="Selected area intersected with the manifest 'paramos' layer.",
        kind="binary_overlap_area",
        layer_id="paramos",
    ),
    MetricDefinition(
        metric_id="ecosystem_coverage_dry_forest",
        metric_number=31,
        label_key="metrics.tier1.ecosystem_dry_forest",
        english_label="Ecosystem Coverage - Dry Forest",
        spanish_label="Cobertura de bosque seco",
        unit="km2",
        format_hint="number",
        source_note="Selected area intersected with the manifest 'bosque_seco' layer.",
        kind="binary_overlap_area",
        layer_id="bosque_seco",
    ),
    MetricDefinition(
        metric_id="ecosystem_coverage_wetlands",
        metric_number=32,
        label_key="metrics.tier1.ecosystem_wetlands",
        english_label="Ecosystem Coverage - Wetlands",
        spanish_label="Cobertura de humedales",
        unit="km2",
        format_hint="number",
        source_note="Selected area intersected with the manifest 'wetlands' layer.",
        kind="binary_overlap_area",
        layer_id="wetlands",
    ),
    MetricDefinition(
        metric_id="coral_reef_coverage",
        metric_number=35,
        label_key="metrics.tier1.coral_reef_coverage",
        english_label="Coral Reef Coverage",
        spanish_label="Cobertura de arrecifes coralinos",
        unit="km2",
        format_hint="number",
        source_note=(
            "Selected area classified as coral formations (class IDs "
            "23, 32, 89, 108, 118, 140) in marine_ecosystems.tif."
        ),
        kind="categorical_overlap_area",
        layer_id="marine_ecosystems",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/marine/marine_ecosystems.tif"
        ),
        applicable_domains=frozenset({"marine"}),
    ),
    MetricDefinition(
        metric_id="mangrove_coverage",
        metric_number=36,
        label_key="metrics.tier1.ecosystem_mangroves",
        english_label="Mangrove Coverage",
        spanish_label="Cobertura de manglares",
        unit="km2",
        format_hint="number",
        source_note="Selected area intersected with the manifest 'mangroves' layer.",
        kind="binary_overlap_area",
        layer_id="mangroves",
    ),
    MetricDefinition(
        metric_id="marine_mangrove_coverage",
        metric_number=36,
        label_key="metrics.tier1.marine_mangrove_coverage",
        english_label="Marine Mangrove Coverage",
        spanish_label="Cobertura de manglares marinos",
        unit="km2",
        format_hint="number",
        source_note=(
            "Selected area classified as mangroves (class IDs 55, 56, 72, 80) "
            "in marine_ecosystems.tif. This is separate from the strategic "
            "binary-layer mangrove_coverage metric."
        ),
        kind="categorical_overlap_area",
        layer_id="marine_ecosystems",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/marine/marine_ecosystems.tif"
        ),
        applicable_domains=frozenset({"marine"}),
    ),
    MetricDefinition(
        metric_id="seagrass_coverage",
        metric_number=37,
        label_key="metrics.tier1.seagrass_coverage",
        english_label="Seagrass Bed Coverage",
        spanish_label="Cobertura de pastos marinos",
        unit="km2",
        format_hint="number",
        source_note=(
            "Selected area classified as seagrass beds (class IDs 86, 88, 117) "
            "in marine_ecosystems.tif."
        ),
        kind="categorical_overlap_area",
        layer_id="marine_ecosystems",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/marine/marine_ecosystems.tif"
        ),
        applicable_domains=frozenset({"marine"}),
    ),
    # --- T10: species richness (#21–#25) ---
    # Each entry counts how many species of one taxonomic class have any range
    # pixel inside the priority area within the current geography scope. Pool
    # sizes match biomod_spp_ranges_updatedIUCN.csv (Actinopteri excluded).
    MetricDefinition(
        metric_id="species_richness_mammals",
        metric_number=21,
        label_key="metrics.tier1.species_richness_mammals",
        english_label="Species Richness — Mammals",
        spanish_label="Riqueza de especies — Mamíferos",
        unit="count",
        format_hint="number",
        source_note=(
            "Count of Mammalia species whose modelled range raster overlaps the "
            "priority area within the current scope. Pool of 256 species from "
            "biomod_spp_ranges_updatedIUCN.csv (class == 'Mammalia')."
        ),
        kind="species_richness",
        species_bucket="mammals",
    ),
    MetricDefinition(
        metric_id="species_richness_birds",
        metric_number=22,
        label_key="metrics.tier1.species_richness_birds",
        english_label="Species Richness — Birds",
        spanish_label="Riqueza de especies — Aves",
        unit="count",
        format_hint="number",
        source_note=(
            "Count of Aves species whose modelled range raster overlaps the priority "
            "area within the current scope. Pool of 1,552 species from "
            "biomod_spp_ranges_updatedIUCN.csv (class == 'Aves')."
        ),
        kind="species_richness",
        species_bucket="birds",
    ),
    MetricDefinition(
        metric_id="species_richness_amphibians",
        metric_number=23,
        label_key="metrics.tier1.species_richness_amphibians",
        english_label="Species Richness — Amphibians",
        spanish_label="Riqueza de especies — Anfibios",
        unit="count",
        format_hint="number",
        source_note=(
            "Count of Amphibia species whose modelled range raster overlaps the "
            "priority area within the current scope. Pool of 184 species from "
            "biomod_spp_ranges_updatedIUCN.csv (class == 'Amphibia')."
        ),
        kind="species_richness",
        species_bucket="amphibians",
    ),
    MetricDefinition(
        metric_id="species_richness_reptiles",
        metric_number=24,
        label_key="metrics.tier1.species_richness_reptiles",
        english_label="Species Richness — Reptiles",
        spanish_label="Riqueza de especies — Reptiles",
        unit="count",
        format_hint="number",
        source_note=(
            "Count of reptile species (class IN ('Squamata', 'Crocodylia')) whose "
            "modelled range overlaps the priority area within the current scope. "
            "Pool of 160 species from biomod_spp_ranges_updatedIUCN.csv (155 "
            "Squamata + 5 Crocodylia)."
        ),
        kind="species_richness",
        species_bucket="reptiles",
    ),
    MetricDefinition(
        metric_id="species_richness_plants",
        metric_number=25,
        label_key="metrics.tier1.species_richness_plants",
        english_label="Species Richness — Plants",
        spanish_label="Riqueza de especies — Plantas",
        unit="count",
        format_hint="number",
        source_note=(
            "Count of Magnoliopsida species whose modelled range overlaps the "
            "priority area within the current scope. Pool of 6,148 species from "
            "biomod_spp_ranges_updatedIUCN.csv (class == 'Magnoliopsida')."
        ),
        kind="species_richness",
        species_bucket="plants",
    ),
    # --- T10: threatened species count (#26) ---
    MetricDefinition(
        metric_id="threatened_species_count",
        metric_number=26,
        label_key="metrics.tier1.threatened_species_count",
        english_label="Threatened Species Count",
        spanish_label="Conteo de especies amenazadas",
        unit="count",
        format_hint="number",
        source_note=(
            "Count of CR/EN/VU non-fish species (Actinopteri excluded) whose "
            "modelled range overlaps the priority area within the current scope. "
            "Pool of 213 threatened species from biomod_spp_ranges_updatedIUCN.csv."
        ),
        kind="species_threatened_count",
    ),
    # --- T10: endemic species count (#27) ---
    MetricDefinition(
        metric_id="endemic_species_count",
        metric_number=27,
        label_key="metrics.tier1.endemic_species_count",
        english_label="Endemic Species",
        spanish_label="Especies endémicas",
        unit="count",
        format_hint="number",
        source_note=(
            "Count of Colombia-endemic non-fish species with solution-covered range "
            "area > 0 in scope. Endemic flag from biomod_spp_responsibilidad_national.csv "
            "(0/1); missing names treated as non-endemic."
        ),
        kind="species_endemic_count",
    ),
    # --- T10: % of national species total (#28) ---
    MetricDefinition(
        metric_id="species_pct_of_national",
        metric_number=28,
        label_key="metrics.tier1.species_pct_of_national",
        english_label="% of National Species Total",
        spanish_label="% del total nacional de especies",
        unit="%",
        format_hint="percent",
        source_note=(
            "Number of species from the solution's summary CSV whose modelled range "
            "overlaps the priority area within the current scope, divided by the "
            "number of species in that summary CSV with a modelled range (the "
            "pinned species universe for solutions whose summary CSV lists no "
            "species) × 100. The denominator is the same at every scope. Excludes "
            "Actinopteri."
        ),
        kind="species_pct_of_national",
    ),
    # --- T6 ---
    MetricDefinition(
        metric_id="carbon_biomass_total",
        metric_number=39,
        label_key="metrics.tier1.carbon_biomass_total",
        english_label="Total Carbon Biomass Conserved",
        spanish_label="Biomasa total de carbono conservada",
        unit="Mg·km²",
        format_hint="number",
        source_note=(
            "Weighted sum of above+below-ground biomass layer × pixel area. "
            "Uses the same combined biomass-carbon source and aggregation convention "
            "as #5; SIRAP reporting emits this metric as the sole carbon outcome."
        ),
        kind="weighted_sum",
        layer_id="biomasa",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/biomass/"
            "biomasa_areara+subterranea_1km.tif"
        ),
    ),
    MetricDefinition(
        metric_id="soil_organic_carbon",
        metric_number=41,
        label_key="metrics.tier1.soil_organic_carbon",
        english_label="Soil Organic Carbon",
        spanish_label="Carbono orgánico del suelo",
        unit="Mg·km²",
        format_hint="number",
        source_note=(
            "Weighted sum: pixel_value × pixel_area_km² for selected cells. "
            "Layer: carbono_organico.tif. Unit is native raster units × km²."
        ),
        kind="weighted_sum",
        layer_id="carbono_organico",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/inputs/features/carbon/carbono_organico.tif",
    ),
    MetricDefinition(
        metric_id="carbon_pct_of_national",
        metric_number=43,
        label_key="metrics.tier1.carbon_pct_of_national",
        english_label="% of National Carbon",
        spanish_label="% del carbono nacional",
        unit="%",
        format_hint="percent",
        source_note=(
            "(selected weighted_sum) / (all valid weighted_sum) × 100 "
            "on the biomasa layer. Denominator is the national total across all finite "
            "biomasa layer cells."
        ),
        kind="weighted_percent_of_national",
        layer_id="biomasa",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/biomass/"
            "biomasa_areara+subterranea_1km.tif"
        ),
    ),
    MetricDefinition(
        metric_id="water_regulation_pct",
        metric_number=44,
        label_key="metrics.tier1.water_regulation_pct",
        english_label="Water Regulation Capacity",
        spanish_label="Capacidad de regulación hídrica",
        unit="%",
        format_hint="percent",
        source_note=(
            "% of selected area that overlaps the moderate-to-high groundwater recharge zone. "
            "Binary layer — reflects spatial coverage, not a volumetric capacity estimate."
        ),
        kind="binary_overlap_percent_of_selected",
        layer_id="recarga_agua",
        off_manifest_url=(
            f"{_PUBLIC_BLOB_HOST}/inputs/features/ground_water_recharge/"
            "recarga_agua_subterranea_moderado_alto.tif"
        ),
    ),
    MetricDefinition(
        metric_id="land_use_artificial_surfaces_pct",
        metric_number=54,
        label_key="metrics.tier1.land_use_artificial_surfaces_pct",
        english_label="Artificial Surfaces",
        spanish_label="Territorios Artificializados",
        unit="%",
        format_hint="percent",
        source_note="% of selected area in coberturas.tif value 5: Territorios Artificializados.",
        kind="binary_overlap_percent_of_selected",
        layer_id="coberturas_artificial_surfaces",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_artificial_surfaces"),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="land_use_agricultural_areas_pct",
        metric_number=52,
        label_key="metrics.tier1.land_use_agricultural_areas_pct",
        english_label="Agricultural Areas",
        spanish_label="Territorios Agrícolas",
        unit="%",
        format_hint="percent",
        source_note="% of selected area in coberturas.tif value 2: Territorios Agrícolas.",
        kind="binary_overlap_percent_of_selected",
        layer_id="coberturas_agricultural_areas",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_agricultural_areas"),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="land_use_forests_and_semi_natural_areas_pct",
        metric_number=51,
        label_key="metrics.tier1.land_use_forests_and_semi_natural_areas_pct",
        english_label="Forests and Semi-natural Areas",
        spanish_label="Bosques y Áreas Seminaturales",
        unit="%",
        format_hint="percent",
        source_note="% of selected area in coberturas.tif value 1: Bosques y Áreas Seminaturales.",
        kind="binary_overlap_percent_of_selected",
        layer_id="coberturas_forests_and_semi_natural_areas",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering(
            "coberturas_forests_and_semi_natural_areas"
        ),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="land_use_wetlands_pct",
        metric_number=55,
        label_key="metrics.tier1.land_use_wetlands_pct",
        english_label="Wetlands",
        spanish_label="Áreas Húmedas",
        unit="%",
        format_hint="percent",
        source_note="% of selected area in coberturas.tif value 3: Áreas Húmedas.",
        kind="binary_overlap_percent_of_selected",
        layer_id="coberturas_wetlands",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_wetlands"),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="land_use_water_bodies_pct",
        metric_number=56,
        label_key="metrics.tier1.land_use_water_bodies_pct",
        english_label="Water Bodies",
        spanish_label="Superficies de Agua",
        unit="%",
        format_hint="percent",
        source_note="% of selected area in coberturas.tif value 4: Superficies de Agua.",
        kind="binary_overlap_percent_of_selected",
        layer_id="coberturas_water_bodies",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_water_bodies"),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    # --- T2 (continued) ---
    MetricDefinition(
        metric_id="indigenous_reservations_area",
        metric_number=59,
        label_key="metrics.tier1.indigenous_reservations_area",
        english_label="Indigenous Reserves Area",
        spanish_label="Área de resguardos indígenas",
        unit="km2",
        format_hint="number",
        source_note="Selected area intersected with the manifest 'resguardos' layer.",
        kind="binary_overlap_area",
        layer_id="resguardos",
    ),
    MetricDefinition(
        metric_id="community_councils_area",
        metric_number=60,
        label_key="metrics.tier1.community_councils_area",
        english_label="Community Councils with Land Titles Area",
        spanish_label="Área de consejos comunitarios titulados",
        unit="km2",
        format_hint="number",
        source_note="Selected area intersected with the manifest 'comunidades' layer.",
        kind="binary_overlap_area",
        layer_id="comunidades",
    ),
    # --- T6 ---
    MetricDefinition(
        metric_id="protected_area_runap_km2",
        metric_number=63,
        label_key="metrics.tier1.protected_area_runap_km2",
        english_label="Total Protected Area in AOI (RUNAP)",
        spanish_label="Área protegida total en AOI (RUNAP)",
        unit="km2",
        format_hint="number",
        source_note=(
            "km² of selected area overlapping any RUNAP category. "
            "Uses runap_protected_areas.tif (RUNAP_23_mode); "
            "all non-nodata cells treated as 'protected' regardless of category. "
            "See inputs/includes/runap_categories.csv for the full category legend."
        ),
        kind="binary_overlap_area",
        layer_id="runap_protegidas",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/inputs/includes/runap_protected_areas.tif",
    ),
    MetricDefinition(
        metric_id="national_parks_pct",
        metric_number=64,
        label_key="metrics.tier1.national_parks_pct",
        english_label="% Overlap with National Parks",
        spanish_label="% solapamiento con Parques Nacionales",
        unit="%",
        format_hint="percent",
        source_note=(
            "% of selected area overlapping Parque Nacional Natural (RUNAP category id=3). "
            "Uses runap_protected_areas.tif (categorical raster, value 3 = Parque Nacional Natural) "
            "from inputs/includes/. See inputs/includes/runap_categories.csv for full legend."
        ),
        kind="binary_overlap_percent_of_selected",
        layer_id="runap_parques",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/inputs/includes/runap_protected_areas.tif",
        off_manifest_rendering={"valueType": "binary", "selectedValue": 3},
    ),
    MetricDefinition(
        metric_id="indigenous_territory_pct",
        metric_number=66,
        label_key="metrics.tier1.indigenous_territory_pct",
        english_label="% Overlap with Indigenous Reserves",
        spanish_label="% de superposición con Resguardos Indígenas",
        unit="%",
        format_hint="percent",
        source_note=(
            "% of selected area overlapping indigenous reservations (resguardos indígenas) only. "
            "Uses the manifest 'resguardos' binary layer. See #78 for the Community Councils-only "
            "variant and #79/#80 for the combined (union) variant."
        ),
        kind="binary_overlap_percent_of_selected",
        layer_id="resguardos",
    ),
    MetricDefinition(
        metric_id="community_council_territory_pct",
        metric_number=78,
        label_key="metrics.tier1.community_council_territory_pct",
        english_label="% Overlap with Community Councils with Land Titles",
        spanish_label="% de superposición con Consejos Comunitarios Titulados",
        unit="%",
        format_hint="percent",
        source_note=(
            "% of selected area overlapping Afro-Colombian community councils with formal "
            "collective land title (consejos comunitarios titulados). Uses the manifest "
            "'comunidades' binary layer. See #66 for the Indigenous Reserves-only variant "
            "and #79/#80 for the combined (union) variant."
        ),
        kind="binary_overlap_percent_of_selected",
        layer_id="comunidades",
    ),
    MetricDefinition(
        metric_id="indigenous_community_council_overlap_pct",
        metric_number=79,
        label_key="metrics.tier1.indigenous_community_council_overlap_pct",
        english_label="% Overlap with Indigenous Reserves & Community Councils with Land Titles (combined)",
        spanish_label=(
            "% de superposición con Resguardos Indígenas y Consejos Comunitarios Titulados (combinado)"
        ),
        unit="%",
        format_hint="percent",
        source_note=(
            "% of selected area overlapping the union of 'resguardos' and 'comunidades' — i.e. "
            "land that falls in either territory. This is a true geometric union, not the sum of "
            "#66 and #78, since the two layers can overlap each other and summing would double-count."
        ),
        kind="binary_overlap_percent_of_selected",
        layer_ids=("resguardos", "comunidades"),
    ),
    MetricDefinition(
        metric_id="indigenous_community_council_overlap_km2",
        metric_number=80,
        label_key="metrics.tier1.indigenous_community_council_overlap_km2",
        english_label="Indigenous Reserves & Community Councils with Land Titles (Combined) Area",
        spanish_label="Área combinada de Resguardos Indígenas y Consejos Comunitarios Titulados",
        unit="km2",
        format_hint="number",
        source_note=(
            "km² of selected area overlapping the union of 'resguardos' and 'comunidades'. "
            "The raw-area sibling of #79 — same union mask, reported before dividing by selected area."
        ),
        kind="binary_overlap_area",
        layer_ids=("resguardos", "comunidades"),
    ),
    MetricDefinition(
        metric_id="land_use_artificial_surfaces_pct_of_aoi",
        metric_number=73,
        label_key="metrics.tier1.land_use_artificial_surfaces_pct_of_aoi",
        english_label="Artificial Surfaces (percent of AOI)",
        spanish_label="Territorios Artificializados (% del AOI)",
        unit="%",
        format_hint="percent",
        source_note="% of AOI planning cells in coberturas.tif value 5: Territorios Artificializados. Denominator is the AOI, not selected scenario cells.",
        kind="binary_overlap_percent_of_aoi",
        layer_id="coberturas_artificial_surfaces",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_artificial_surfaces"),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="land_use_agricultural_areas_pct_of_aoi",
        metric_number=74,
        label_key="metrics.tier1.land_use_agricultural_areas_pct_of_aoi",
        english_label="Agricultural Areas (percent of AOI)",
        spanish_label="Territorios Agrícolas (% del AOI)",
        unit="%",
        format_hint="percent",
        source_note="% of AOI planning cells in coberturas.tif value 2. Denominator is the AOI, not selected scenario cells.",
        kind="binary_overlap_percent_of_aoi",
        layer_id="coberturas_agricultural_areas",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_agricultural_areas"),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="land_use_forests_and_semi_natural_areas_pct_of_aoi",
        metric_number=75,
        label_key="metrics.tier1.land_use_forests_and_semi_natural_areas_pct_of_aoi",
        english_label="Forests and Semi-natural Areas (percent of AOI)",
        spanish_label="Bosques y Áreas Seminaturales (% del AOI)",
        unit="%",
        format_hint="percent",
        source_note="% of AOI planning cells in coberturas.tif value 1: Bosques y Áreas Seminaturales. Denominator is the AOI, not selected scenario cells.",
        kind="binary_overlap_percent_of_aoi",
        layer_id="coberturas_forests_and_semi_natural_areas",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering(
            "coberturas_forests_and_semi_natural_areas"
        ),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="land_use_wetlands_pct_of_aoi",
        metric_number=76,
        label_key="metrics.tier1.land_use_wetlands_pct_of_aoi",
        english_label="Wetlands (percent of AOI)",
        spanish_label="Áreas Húmedas (% del AOI)",
        unit="%",
        format_hint="percent",
        source_note="% of AOI planning cells in coberturas.tif value 3: Áreas Húmedas. Denominator is the AOI, not selected scenario cells.",
        kind="binary_overlap_percent_of_aoi",
        layer_id="coberturas_wetlands",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_wetlands"),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    MetricDefinition(
        metric_id="land_use_water_bodies_pct_of_aoi",
        metric_number=77,
        label_key="metrics.tier1.land_use_water_bodies_pct_of_aoi",
        english_label="Water Bodies (percent of AOI)",
        spanish_label="Superficies de Agua (% del AOI)",
        unit="%",
        format_hint="percent",
        source_note="% of AOI planning cells in coberturas.tif value 4: Superficies de Agua. Denominator is the AOI, not selected scenario cells.",
        kind="binary_overlap_percent_of_aoi",
        layer_id="coberturas_water_bodies",
        off_manifest_url=f"{_PUBLIC_BLOB_HOST}/boundaries/coberturas.tif",
        off_manifest_rendering=coberturas_binary_rendering("coberturas_water_bodies"),
        applicable_domains=frozenset({"land", "marine"}),
    ),
    # --- Deferred pairwise comparison metrics (#70, #71, #72) ---
    # Calculator functions are available in calculators.comparison; values are not cached
    # per-solution since they require two solution rasters.  These entries exist for
    # catalog stability and frontend contract completeness.
    MetricDefinition(
        metric_id="agreement_area",
        metric_number=70,
        label_key="metrics.tier1.agreement_area",
        english_label="Agreement Area",
        spanish_label="Área de acuerdo",
        unit="km2",
        format_hint="number",
        source_note=(
            "Pairwise A∩B: area selected in both solutions. "
            "Calculator: calculators.comparison.agreement_area_km2(raster_a, raster_b). "
            "Deferred — requires two solution rasters; not included in per-solution cache."
        ),
        kind="deferred_pairwise",
    ),
    MetricDefinition(
        metric_id="unique_to_solution_a",
        metric_number=71,
        label_key="metrics.tier1.unique_to_a",
        english_label="Unique to Solution A",
        spanish_label="Único en esolution A",
        unit="km2",
        format_hint="number",
        source_note=(
            "Pairwise A−B: area selected in A but not B. "
            "Calculator: calculators.comparison.unique_to_a_km2(raster_a, raster_b). "
            "Deferred — requires two solution rasters; not included in per-solution cache."
        ),
        kind="deferred_pairwise",
    ),
    MetricDefinition(
        metric_id="unique_to_solution_b",
        metric_number=72,
        label_key="metrics.tier1.unique_to_b",
        english_label="Unique to Solution B",
        spanish_label="Único en esolution B",
        unit="km2",
        format_hint="number",
        source_note=(
            "Pairwise B−A: area selected in B but not A. "
            "Calculator: calculators.comparison.unique_to_b_km2(raster_a, raster_b). "
            "Deferred — requires two solution rasters; not included in per-solution cache."
        ),
        kind="deferred_pairwise",
    ),
)


_SPECIES_KINDS = frozenset({
    "species_group_coverage",
    "species_richness",
    "species_threatened_count",
    "species_endemic_count",
    "species_threatened_secured",
    "species_pct_of_national",
})


def deferred_metric_ids() -> set[str]:
    return {m.metric_id for m in METRIC_CATALOG if m.kind == "deferred_pairwise"}


def species_metric_ids() -> tuple[str, ...]:
    """metric_ids of every catalog entry computed by the species accumulator."""
    return tuple(m.metric_id for m in METRIC_CATALOG if m.kind in _SPECIES_KINDS)


def is_species_metric_kind(kind: str) -> bool:
    return kind in _SPECIES_KINDS


def computable_metrics() -> tuple[MetricDefinition, ...]:
    """All metrics that should appear in the per-solution cached output."""
    return tuple(m for m in METRIC_CATALOG if m.kind != "deferred_pairwise")


LAND_USE_OF_AOI_METRIC_IDS: tuple[str, ...] = tuple(
    definition.metric_id
    for definition in METRIC_CATALOG
    if definition.kind == "binary_overlap_percent_of_aoi"
)
LAND_USE_SELECTED_PCT_METRIC_IDS: tuple[str, ...] = tuple(
    definition.metric_id
    for definition in METRIC_CATALOG
    if definition.kind == "binary_overlap_percent_of_selected"
    and str(definition.layer_id or "").startswith("coberturas_")
    and definition.metric_id.startswith("land_use_")
)


def required_layer_ids() -> tuple[str, ...]:
    """Unique layer_ids for metrics that need raster layers (excludes blocked/deferred).

    Covers both single-layer metrics (layer_id) and multi-layer union metrics
    (layer_ids) — every layer a metric depends on must be resolvable.
    """
    skip_kinds = frozenset({"deferred_pairwise", "blocked_no_data"})
    seen: list[str] = []
    for m in METRIC_CATALOG:
        if m.kind in skip_kinds:
            continue
        for lid in ((m.layer_id,) if m.layer_id else (m.layer_ids or ())):
            if lid and lid not in seen:
                seen.append(lid)
    return tuple(seen)


def off_manifest_layer_urls() -> dict[str, str]:
    """Return {layer_id: url} for all metrics with an off_manifest_url."""
    result: dict[str, str] = {}
    for m in METRIC_CATALOG:
        if m.off_manifest_url and m.layer_id and m.layer_id not in result:
            result[m.layer_id] = m.off_manifest_url
    return result


def off_manifest_layer_renderings() -> dict[str, dict]:
    """Return {layer_id: rendering_dict} for off-manifest layers that specify rendering."""
    result: dict[str, dict] = {}
    for m in METRIC_CATALOG:
        if m.off_manifest_rendering and m.layer_id and m.layer_id not in result:
            result[m.layer_id] = m.off_manifest_rendering
    return result
