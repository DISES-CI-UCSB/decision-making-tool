from calculator_registry import (
    categorical_area_calculator,
    overlap_area_calculator,
    overlap_area_union_calculator,
    overlap_percent_calculator,
    overlap_percent_union_calculator,
    weighted_percent_calculator,
    weighted_sum_calculator,
)
from metric_definitions import METRIC_CATALOG, computable_metrics


def test_every_layer_metric_has_a_registered_calculator():
    missing: list[str] = []

    for definition in computable_metrics():
        if definition.kind == "binary_overlap_area":
            calculator = (
                overlap_area_union_calculator(definition.metric_id)
                if definition.layer_ids
                else overlap_area_calculator(definition.layer_id or "")
            )
        elif definition.kind == "binary_overlap_percent_of_selected":
            calculator = (
                overlap_percent_union_calculator(definition.metric_id)
                if definition.layer_ids
                else overlap_percent_calculator(definition.layer_id or "")
            )
        elif definition.kind == "binary_overlap_percent_of_aoi":
            from calculator_registry import overlap_percent_of_aoi_calculator

            calculator = overlap_percent_of_aoi_calculator(definition.metric_id)
        elif definition.kind == "categorical_overlap_area":
            calculator = categorical_area_calculator(definition.metric_id)
        elif definition.kind == "weighted_sum":
            calculator = weighted_sum_calculator(definition)
        elif definition.kind == "weighted_percent_of_national":
            calculator = weighted_percent_calculator(definition.layer_id or "")
        else:
            continue

        if calculator is None:
            missing.append(definition.metric_id)

    assert missing == []


def test_corine_level_1_definitions_use_authoritative_class_ids():
    expected_class_ids = {
        "land_use_artificial_surfaces_pct": 5,
        "land_use_agricultural_areas_pct": 2,
        "land_use_forests_and_semi_natural_areas_pct": 1,
        "land_use_wetlands_pct": 3,
        "land_use_water_bodies_pct": 4,
        "land_use_artificial_surfaces_pct_of_aoi": 5,
        "land_use_agricultural_areas_pct_of_aoi": 2,
        "land_use_forests_and_semi_natural_areas_pct_of_aoi": 1,
        "land_use_wetlands_pct_of_aoi": 3,
        "land_use_water_bodies_pct_of_aoi": 4,
    }
    definitions = {definition.metric_id: definition for definition in METRIC_CATALOG}

    assert {
        metric_id: definitions[metric_id].off_manifest_rendering["selectedValue"]
        for metric_id in expected_class_ids
    } == expected_class_ids


def test_ucs_239_community_council_and_union_metrics_are_registered():
    """#78 (comunidades alone), #79 (union %), #80 (union km²) — UCS-239."""
    definitions = {definition.metric_id: definition for definition in METRIC_CATALOG}

    community = definitions["community_council_territory_pct"]
    assert community.layer_id == "comunidades"
    assert overlap_percent_calculator("comunidades") is not None

    union_pct = definitions["indigenous_community_council_overlap_pct"]
    assert union_pct.layer_id is None
    assert union_pct.layer_ids == ("resguardos", "comunidades")
    assert overlap_percent_union_calculator(union_pct.metric_id) is not None

    union_km2 = definitions["indigenous_community_council_overlap_km2"]
    assert union_km2.layer_id is None
    assert union_km2.layer_ids == ("resguardos", "comunidades")
    assert overlap_area_union_calculator(union_km2.metric_id) is not None

    # #66 keeps its id/number — only its label changed.
    indigenous_only = definitions["indigenous_territory_pct"]
    assert indigenous_only.metric_number == 66
    assert indigenous_only.layer_id == "resguardos"
    assert indigenous_only.english_label == "% Overlap with Indigenous Reserves"


def test_metric_specific_weighted_calculators_are_registered():
    weighted_definitions = {
        definition.metric_id: definition
        for definition in computable_metrics()
        if definition.kind == "weighted_sum"
    }

    assert weighted_sum_calculator(weighted_definitions["carbon_storage_biomass"])
    assert weighted_sum_calculator(weighted_definitions["carbon_biomass_total"])
    assert weighted_sum_calculator(weighted_definitions["soil_organic_carbon"])
