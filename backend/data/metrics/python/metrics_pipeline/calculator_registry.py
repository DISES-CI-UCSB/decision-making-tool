"""Calculator lookup tables for raster-backed metric definitions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from calculators import carbon as calc_carbon
from calculators import ecosystem_coverage as calc_ecosystem
from calculators import land_cover as calc_land_cover
from calculators import marine_ecosystems as calc_marine
from calculators import protected_areas as calc_protected
from calculators import social_governance as calc_social
from calculators import water as calc_water
from metric_definitions import MetricDefinition

Calculator = Callable[..., Any]

_OVERLAP_AREA_BY_LAYER: dict[str, Calculator] = {
    "paramos": calc_ecosystem.paramo_km2,
    "bosque_seco": calc_ecosystem.dry_forest_km2,
    "wetlands": calc_ecosystem.wetlands_km2,
    "mangroves": calc_ecosystem.mangroves_km2,
    "resguardos": calc_social.indigenous_reservations_km2,
    "comunidades": calc_social.community_councils_km2,
    "runap": calc_protected.runap_overlap_km2,
    "runap_protegidas": calc_protected.runap_overlap_km2,
    "recarga_agua": calc_water.water_recharge_overlap_km2,
    "coberturas_agriculture": calc_land_cover.agricultural_area_km2,
}

_OVERLAP_PERCENT_OF_AOI_BY_METRIC_ID: dict[str, Calculator] = {
    "land_use_artificial_surfaces_pct_of_aoi": calc_land_cover.corine_level_1_pct_of_aoi,
    "land_use_agricultural_areas_pct_of_aoi": calc_land_cover.corine_level_1_pct_of_aoi,
    "land_use_forests_and_semi_natural_areas_pct_of_aoi": calc_land_cover.corine_level_1_pct_of_aoi,
    "land_use_wetlands_pct_of_aoi": calc_land_cover.corine_level_1_pct_of_aoi,
    "land_use_water_bodies_pct_of_aoi": calc_land_cover.corine_level_1_pct_of_aoi,
}

_OVERLAP_PERCENT_BY_LAYER: dict[str, Calculator] = {
    "runap_parques": calc_protected.national_parks_percent_of_selected,
    "resguardos": calc_protected.indigenous_territory_percent_of_selected,
    "comunidades": calc_social.community_council_territory_percent_of_selected,
    "recarga_agua": calc_water.water_recharge_percent_of_selected,
    "coberturas_artificial_surfaces": calc_land_cover.corine_level_1_pct,
    "coberturas_agricultural_areas": calc_land_cover.corine_level_1_pct,
    "coberturas_forests_and_semi_natural_areas": calc_land_cover.corine_level_1_pct,
    "coberturas_wetlands": calc_land_cover.corine_level_1_pct,
    "coberturas_water_bodies": calc_land_cover.corine_level_1_pct,
}

# Metric-id-keyed (not layer-id-keyed) calculators for metrics that union more
# than one manifest layer together (MetricDefinition.layer_ids). Mirrors the
# metric-id-keyed pattern already used by _OVERLAP_PERCENT_OF_AOI_BY_METRIC_ID.
_OVERLAP_PERCENT_UNION_BY_METRIC_ID: dict[str, Calculator] = {
    "indigenous_community_council_overlap_pct": (
        calc_social.indigenous_community_council_overlap_percent_of_selected
    ),
}

_OVERLAP_AREA_UNION_BY_METRIC_ID: dict[str, Calculator] = {
    "indigenous_community_council_overlap_km2": (
        calc_social.indigenous_community_council_overlap_km2
    ),
}

_CATEGORICAL_AREA_BY_METRIC_ID: dict[str, Calculator] = {
    "ecosystem_coverage": calc_ecosystem.ecosystem_total_km2,
    "coral_reef_coverage": calc_marine.coral_reef_coverage_km2,
    "marine_mangrove_coverage": calc_marine.marine_mangrove_coverage_km2,
    "seagrass_coverage": calc_marine.seagrass_coverage_km2,
}

_WEIGHTED_SUM_BY_LAYER: dict[str, Calculator] = {
    "biomasa": calc_carbon.carbon_storage_biomass,
    "carbono_organico": calc_carbon.soil_organic_carbon,
}

_WEIGHTED_SUM_BY_METRIC_ID: dict[str, Calculator] = {
    "carbon_storage_biomass": calc_carbon.carbon_storage_biomass,
    "carbon_biomass_total": calc_carbon.carbon_biomass_total,
    "soil_organic_carbon": calc_carbon.soil_organic_carbon,
}

_WEIGHTED_PERCENT_BY_LAYER: dict[str, Calculator] = {
    "biomasa": calc_carbon.national_carbon_percent,
}


def overlap_area_calculator(layer_id: str) -> Calculator | None:
    return _OVERLAP_AREA_BY_LAYER.get(layer_id)


def overlap_percent_calculator(layer_id: str) -> Calculator | None:
    return _OVERLAP_PERCENT_BY_LAYER.get(layer_id)


def overlap_percent_union_calculator(metric_id: str) -> Calculator | None:
    return _OVERLAP_PERCENT_UNION_BY_METRIC_ID.get(metric_id)


def overlap_area_union_calculator(metric_id: str) -> Calculator | None:
    return _OVERLAP_AREA_UNION_BY_METRIC_ID.get(metric_id)


def overlap_percent_of_aoi_calculator(metric_id: str) -> Calculator | None:
    return _OVERLAP_PERCENT_OF_AOI_BY_METRIC_ID.get(metric_id)


def categorical_area_calculator(metric_id: str) -> Calculator | None:
    return _CATEGORICAL_AREA_BY_METRIC_ID.get(metric_id)


def weighted_sum_calculator(definition: MetricDefinition) -> Calculator | None:
    return (
        _WEIGHTED_SUM_BY_METRIC_ID.get(definition.metric_id)
        or _WEIGHTED_SUM_BY_LAYER.get(definition.layer_id or "")
    )


def weighted_percent_calculator(layer_id: str) -> Calculator | None:
    return _WEIGHTED_PERCENT_BY_LAYER.get(layer_id)
