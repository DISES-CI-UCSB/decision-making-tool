from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .artifacts import RuntimeRasterLayer, RuntimeSpeciesMatrix


def _install_metrics_pipeline_path() -> Path:
    """Make the tracked metrics pipeline importable from backend code."""
    candidates: list[Path] = []
    configured_path = os.getenv("DMT_METRICS_PIPELINE_PATH")
    if configured_path:
        candidates.append(Path(configured_path))

    backend_root = Path(__file__).resolve().parents[1]
    candidates.append(backend_root / "data" / "metrics" / "python" / "metrics_pipeline")

    for candidate in candidates:
        if (candidate / "calculators" / "area.py").exists():
            candidate_text = str(candidate)
            if candidate_text not in sys.path:
                sys.path.insert(0, candidate_text)
            return candidate

    searched = ", ".join(str(path) for path in candidates)
    raise RuntimeError(f"Unable to locate metrics pipeline source. Searched: {searched}")


METRICS_PIPELINE_PATH = _install_metrics_pipeline_path()

from boundaries.boundary_mask import DEFAULT_BOUNDARY_CRS, rasterize_boundary  # noqa: E402
from calculators import area as calc_area  # noqa: E402
from calculators import carbon as calc_carbon  # noqa: E402
from calculators import ecosystem_coverage as calc_ecosystem  # noqa: E402
from calculators import land_cover as calc_land_cover  # noqa: E402
from calculators import protected_areas as calc_protected  # noqa: E402
from calculators import social_governance as calc_social  # noqa: E402
from calculators import water as calc_water  # noqa: E402
from calculator_registry import (  # noqa: E402
    overlap_area_union_calculator,
    overlap_percent_of_aoi_calculator,
    overlap_percent_union_calculator,
)
from metric_definitions import (  # noqa: E402
    METRIC_CATALOG,
    NATIONAL_COBERTURAS_BLOB_PATH,
    MetricDefinition,
)
from raster_metrics import (  # noqa: E402
    RasterError,
    RasterFingerprint,
    SolutionRaster,
    overlap_km2,
    read_layer_mask,
    read_layer_values,
    read_reference_raster,
    read_solution_raster,
    union_mask,
)
from species_data import CLASS_BUCKETS  # noqa: E402

from .counted_species import (  # noqa: E402
    UNAVAILABLE_REASON as SPECIES_UNIVERSE_UNAVAILABLE,
    CountedSpeciesUniverse,
)
from .species_index import (  # noqa: E402
    RuntimeSpeciesBitsetIndex,
    RuntimeSpeciesIndex,
    SpeciesIndexQueryError,
    stream_species_overlap_records,
)

RuntimeSpeciesQueryIndex = RuntimeSpeciesIndex | RuntimeSpeciesBitsetIndex

AREA_METRIC_IDS = ("national_contribution", "priority_area_in_region")
AREA_ALIAS = "area"
_DUMMY_PATH = Path("/virtual/backend-shared-solution-raster")

METRIC_DEFINITIONS_BY_ID: dict[str, MetricDefinition] = {
    metric.metric_id: metric for metric in METRIC_CATALOG
}
KNOWN_METRIC_IDS = frozenset(METRIC_DEFINITIONS_BY_ID)

_OVERLAP_CALCULATORS = {
    "paramos": calc_ecosystem.paramo_km2,
    "bosque_seco": calc_ecosystem.dry_forest_km2,
    "wetlands": calc_ecosystem.wetlands_km2,
    "mangroves": calc_ecosystem.mangroves_km2,
    "resguardos": calc_social.indigenous_reservations_km2,
    "comunidades": calc_social.community_councils_km2,
    "runap_protegidas": calc_protected.runap_overlap_km2,
    "recarga_agua": calc_water.water_recharge_overlap_km2,
    "coberturas_agriculture": calc_land_cover.agricultural_area_km2,
}

# Marine categorical layers are deliberately absent: this artifact serves the
# Colombia land grid only.
_CATEGORICAL_OVERLAP_CALCULATORS = {
    "ecosistemas_IAVH_2024": calc_ecosystem.ecosystem_total_km2,
}

_OVERLAP_PERCENT_CALCULATORS = {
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

_WEIGHTED_SUM_BY_METRIC_ID = {
    "carbon_storage_biomass": calc_carbon.carbon_storage_biomass,
    "carbon_biomass_total": calc_carbon.carbon_biomass_total,
    "soil_organic_carbon": calc_carbon.soil_organic_carbon,
}

_WEIGHTED_PERCENT_CALCULATORS = {
    "biomasa": calc_carbon.national_carbon_percent,
}

_SPECIES_RICHNESS_FIELDS = {
    "mammals": "species_richness_mammals",
    "birds": "species_richness_birds",
    "amphibians": "species_richness_amphibians",
    "reptiles": "species_richness_reptiles",
    "plants": "species_richness_plants",
}

_SPECIES_GROUP_METRIC_IDS = {
    **{metric_id: group for group, metric_id in _SPECIES_RICHNESS_FIELDS.items()},
    "threatened_species_count": "threatened",
    "endemic_species_count": "endemic",
}

_SPECIES_PCT_METRIC_ID = "species_pct_of_national"
_SPECIES_SECURED_METRIC_ID = "threatened_species_secured"

IMPLEMENTED_RASTER_METRIC_IDS = tuple(
    metric.metric_id
    for metric in METRIC_CATALOG
    if metric.kind in {
        "selected_area",
        "national_percent",
        "aoi_percent",
        "binary_overlap_area",
        "binary_overlap_percent_of_selected",
        "binary_overlap_percent_of_aoi",
        "weighted_sum",
        "weighted_percent_of_national",
    }
    or (
        metric.kind == "categorical_overlap_area"
        and metric.layer_id in _CATEGORICAL_OVERLAP_CALCULATORS
    )
    or metric.metric_id in {
        *_SPECIES_GROUP_METRIC_IDS,
        _SPECIES_PCT_METRIC_ID,
    }
)


def area_metric_catalog() -> tuple[MetricDefinition, ...]:
    """Return shared catalog entries for area metrics used by the backend."""
    return tuple(
        metric for metric in METRIC_CATALOG if metric.metric_id in AREA_METRIC_IDS
    )


def build_solution_raster_from_masks(
    selected_mask: Sequence[Sequence[object]],
    valid_mask: Sequence[Sequence[object]],
    *,
    pixel_area_km2: float,
) -> SolutionRaster:
    """Build the pipeline's SolutionRaster from small in-memory masks."""
    selected = np.asarray(selected_mask, dtype=bool)
    valid = np.asarray(valid_mask, dtype=bool)

    if selected.ndim != 2 or valid.ndim != 2:
        raise ValueError("selected_mask and valid_mask must be 2D arrays.")
    if selected.shape != valid.shape:
        raise ValueError("selected_mask and valid_mask must have matching shapes.")
    if pixel_area_km2 <= 0:
        raise ValueError("pixel_area_km2 must be positive.")

    height, width = selected.shape
    selected &= valid
    pixel_area_per_row = np.full(height, float(pixel_area_km2), dtype=np.float64)
    pixel_width_km = float(pixel_area_km2) ** 0.5

    return SolutionRaster(
        path=_DUMMY_PATH,
        selected_mask=selected,
        valid_mask=valid,
        pixel_area_km2_per_row=pixel_area_per_row,
        fingerprint=RasterFingerprint(
            width=width,
            height=height,
            transform=(pixel_width_km, 0.0, 0.0, 0.0, -pixel_width_km, height * pixel_width_km),
            crs="EPSG:32618",
        ),
        selected_cells=int(selected.sum()),
        valid_cells=int(valid.sum()),
    )


def calculate_area_metrics_from_masks(
    selected_mask: Sequence[Sequence[object]],
    valid_mask: Sequence[Sequence[object]],
    *,
    pixel_area_km2: float,
) -> dict[str, float | None]:
    """Calculate backend area metrics through the shared pipeline functions."""
    raster = build_solution_raster_from_masks(
        selected_mask,
        valid_mask,
        pixel_area_km2=pixel_area_km2,
    )
    return calculate_area_metrics_from_raster(raster)


def calculate_area_metrics_from_raster(raster: SolutionRaster) -> dict[str, float | None]:
    return {
        "priority_area_in_region": calc_area.selected_area_km2(raster),
        "national_contribution": calc_area.national_contribution_pct(raster),
    }


def metric_ids_for_request(metrics: list[str] | None, *, raster_artifact: bool) -> list[str]:
    if not metrics:
        return list(IMPLEMENTED_RASTER_METRIC_IDS if raster_artifact else AREA_METRIC_IDS)

    expanded: list[str] = []
    for metric_id in metrics:
        if metric_id == AREA_ALIAS:
            expanded.extend(AREA_METRIC_IDS)
            continue
        if metric_id not in KNOWN_METRIC_IDS:
            raise ValueError(f"Unsupported metric ids: {metric_id}.")
        expanded.append(metric_id)

    deduped: list[str] = []
    for metric_id in expanded:
        if metric_id not in deduped:
            deduped.append(metric_id)
    return deduped


def build_full_grid_presence_raster(
    reference_raster_path: Path,
) -> tuple[SolutionRaster, np.ndarray]:
    """Score every in-grid cell, including nodata planning units.

    SIRAP GeoTIFFs store unselected planning units as nodata, so
    ``valid_mask`` equals the selected mask. Using that as the presence
    mask would drop uncovered range and report 100% coverage.
    """
    base = read_reference_raster(reference_raster_path)
    return base, base.grid_mask


def rasterize_custom_polygon_mask(
    reference_raster_path: Path,
    geometry: dict[str, Any],
    *,
    source_crs: Any = DEFAULT_BOUNDARY_CRS,
) -> tuple[SolutionRaster, np.ndarray]:
    """Rasterize a drawn AOI and keep the unclipped polygon mask.

    ``selected_mask`` is clipped to the reference/planning valid cells so area
    and selected-percent metrics stay on the solution grid. The returned
    polygon mask is the raw rasterized geometry, including coberturas cells
    that the SIRAP sample solution does not mark as valid.
    """
    base = read_reference_raster(reference_raster_path)
    polygon_mask = rasterize_boundary(geometry, base.fingerprint, source_crs=source_crs)
    selected = polygon_mask & base.valid_mask
    raster = replace(
        base,
        selected_mask=selected,
        new_prioritizr_mask=selected.copy(),
        pre_existing_mask=np.zeros_like(selected),
        selected_cells=int(selected.sum()),
    )
    return raster, polygon_mask


def build_custom_aoi_raster(
    reference_raster_path: Path,
    geometry: dict[str, Any],
    *,
    source_crs: Any = DEFAULT_BOUNDARY_CRS,
) -> SolutionRaster:
    """Rasterize a drawn AOI onto the reference grid, reprojecting when needed.

    Delegates to the metrics pipeline's boundary rasterizer so precomputed
    boundary metrics and live custom-AOI metrics discretize identically.
    """
    raster, _polygon_mask = rasterize_custom_polygon_mask(
        reference_raster_path,
        geometry,
        source_crs=source_crs,
    )
    return raster


def calculate_raster_metrics_for_aoi(
    raster: SolutionRaster,
    layers: dict[str, RuntimeRasterLayer],
    species_matrices: dict[str, RuntimeSpeciesMatrix],
    species_index: RuntimeSpeciesQueryIndex | None,
    species_universe: CountedSpeciesUniverse | None,
    metric_ids: list[str],
    *,
    aoi_mask: np.ndarray | None = None,
    selected_raster: SolutionRaster | None = None,
) -> tuple[dict[str, float | None], dict[str, Any]]:
    metrics: dict[str, float | None] = {}
    unavailable: list[dict[str, str]] = []
    mask_cache: dict[str, np.ndarray] = {}
    value_cache: dict[str, np.ndarray] = {}
    species_counts: dict[str, int] = {}
    used_layers: set[str] = set()
    used_species_matrices: set[str] = set()

    for metric_id in metric_ids:
        definition = METRIC_DEFINITIONS_BY_ID.get(metric_id)
        if definition is None:
            unavailable.append({"metric_id": metric_id, "reason": "unknown_metric"})
            continue

        if definition.kind == "selected_area":
            metrics[metric_id] = calc_area.selected_area_km2(raster)
            continue
        if definition.kind == "national_percent":
            metrics[metric_id] = calc_area.national_contribution_pct(raster)
            continue
        if definition.kind == "aoi_percent":
            # The custom AOI is itself the selected area. Keep the raster's
            # national valid mask intact for national_contribution, but use the
            # AOI's valid in-domain selection as both numerator and denominator.
            if raster.selected_cells == 0:
                metrics[metric_id] = None
                unavailable.append(
                    {
                        "metric_id": metric_id,
                        "reason": "aoi_has_no_valid_cells",
                    }
                )
            else:
                metrics[metric_id] = 100.0
            continue
        if definition.kind in {"metadata_summary", "metadata_coverage"}:
            metrics[metric_id] = None
            unavailable.append({"metric_id": metric_id, "reason": "requires_solution_manifest_metadata"})
            continue
        if definition.kind.startswith("species_"):
            try:
                value, groups = _calculate_species_metric(
                    metric_id,
                    definition,
                    raster,
                    species_matrices,
                    species_index,
                    species_universe,
                    species_counts,
                )
            except SpeciesMetricUnavailable as exc:
                metrics[metric_id] = None
                unavailable.append({"metric_id": metric_id, "reason": exc.reason})
                continue
            metrics[metric_id] = value
            used_species_matrices.update(groups)
            continue
        if definition.kind == "deferred_pairwise":
            metrics[metric_id] = None
            unavailable.append({"metric_id": metric_id, "reason": "requires_two_solutions"})
            continue
        if definition.kind == "blocked_no_data":
            metrics[metric_id] = None
            unavailable.append({"metric_id": metric_id, "reason": "catalog_marks_metric_blocked_no_data"})
            continue

        if definition.layer_ids:
            missing = [lid for lid in definition.layer_ids if lid not in layers]
            if missing:
                metrics[metric_id] = None
                unavailable.append(
                    {"metric_id": metric_id, "reason": f"layer_not_in_artifact:{','.join(missing)}"}
                )
                continue
            calc_fn = (
                overlap_area_union_calculator(metric_id)
                if definition.kind == "binary_overlap_area"
                else overlap_percent_union_calculator(metric_id)
            )
            if calc_fn is None:
                metrics[metric_id] = None
                unavailable.append({"metric_id": metric_id, "reason": f"unhandled_kind:{definition.kind}"})
                continue
            try:
                mask = union_mask(
                    *(
                        _layer_mask(layers[lid], raster, mask_cache, definition)
                        for lid in definition.layer_ids
                    )
                )
            except (RasterError, OSError, ValueError) as exc:
                metrics[metric_id] = None
                unavailable.append({"metric_id": metric_id, "reason": f"calculation_failed:{exc}"})
                continue
            used_layers.update(definition.layer_ids)
            metrics[metric_id] = calc_fn(raster, mask)
            continue

        layer_id = definition.layer_id or ""
        layer = layers.get(layer_id)
        if layer is None:
            metrics[metric_id] = None
            unavailable.append({"metric_id": metric_id, "reason": f"layer_not_in_artifact:{layer_id}"})
            continue

        try:
            if definition.kind in {
                "binary_overlap_area",
                "binary_overlap_percent_of_selected",
                "binary_overlap_percent_of_aoi",
            }:
                mask = _layer_mask(layer, raster, mask_cache, definition)
                used_layers.add(layer_id)
                metrics[metric_id] = _calculate_overlap_metric(
                    definition,
                    raster,
                    mask,
                    aoi_mask=aoi_mask,
                    selected_raster=selected_raster,
                    layer=layer,
                    value_cache=value_cache,
                )
                continue
            if definition.kind in {"weighted_sum", "weighted_percent_of_national"}:
                values = _layer_values(layer, raster, value_cache)
                used_layers.add(layer_id)
                metrics[metric_id] = _calculate_weighted_metric(definition, raster, values)
                continue
            if definition.kind == "categorical_overlap_area":
                values = _layer_values(layer, raster, value_cache)
                used_layers.add(layer_id)
                metrics[metric_id] = _calculate_categorical_overlap_metric(
                    definition,
                    raster,
                    values,
                )
                continue
        except (RasterError, OSError, ValueError) as exc:
            metrics[metric_id] = None
            unavailable.append({"metric_id": metric_id, "reason": f"calculation_failed:{exc}"})
            continue

        metrics[metric_id] = None
        unavailable.append({"metric_id": metric_id, "reason": f"unhandled_kind:{definition.kind}"})

    coverage = {
        "requested_metric_ids": metric_ids,
        "returned_metric_ids": list(metrics),
        "implemented_metric_ids": list(IMPLEMENTED_RASTER_METRIC_IDS),
        "unavailable": unavailable,
        "layer_ids_used": sorted(used_layers),
        "species_matrix_groups_used": sorted(used_species_matrices),
        "processed_cell_count": int(raster.valid_cells),
        "selected_cell_count": int(raster.selected_cells),
        "valid_cell_count": int(raster.valid_cells),
    }
    return metrics, coverage


def _resolved_layer_rendering(
    layer: RuntimeRasterLayer,
    definition: MetricDefinition,
) -> dict[str, Any]:
    catalog_rendering = definition.off_manifest_rendering
    source_url = layer.source_url or ""
    if catalog_rendering and NATIONAL_COBERTURAS_BLOB_PATH in source_url:
        return catalog_rendering
    return layer.rendering


def _layer_mask(
    layer: RuntimeRasterLayer,
    raster: SolutionRaster,
    cache: dict[str, np.ndarray],
    definition: MetricDefinition,
) -> np.ndarray:
    rendering = _resolved_layer_rendering(layer, definition)
    key = f"{layer.path}:{rendering}"
    if key not in cache:
        cache[key] = read_layer_mask(layer.path, raster.fingerprint, rendering=rendering)
    return cache[key]


def _layer_values(
    layer: RuntimeRasterLayer,
    raster: SolutionRaster,
    cache: dict[str, np.ndarray],
) -> np.ndarray:
    key = str(layer.path)
    if key not in cache:
        cache[key] = read_layer_values(layer.path, raster.fingerprint)
    return cache[key]


def _calculate_overlap_metric(
    definition: MetricDefinition,
    raster: SolutionRaster,
    mask: np.ndarray,
    *,
    aoi_mask: np.ndarray | None = None,
    selected_raster: SolutionRaster | None = None,
    layer: RuntimeRasterLayer | None = None,
    value_cache: dict[str, np.ndarray] | None = None,
) -> float | None:
    layer_id = definition.layer_id or ""
    if definition.kind == "binary_overlap_percent_of_aoi":
        calc_fn = overlap_percent_of_aoi_calculator(definition.metric_id)
        if calc_fn is None:
            raise ValueError(f"No AOI-percent calculator registered for {definition.metric_id}.")
        # Whole-AOI mix uses the drawn polygon, not the solution selection.
        boundary = aoi_mask if aoi_mask is not None else raster.selected_mask
        if layer is not None and definition.metric_id.startswith("land_use_"):
            # (polygon ∩ class) / (polygon ∩ classified coberturas cells).
            # SIRAP sample-solution references mark only selected planning
            # cells as valid; coberturas still covers the rest of the grid.
            classified = np.isfinite(_layer_values(layer, raster, value_cache or {}))
            aoi = np.asarray(boundary, dtype=bool) & classified
            aoi_area = overlap_km2(aoi, np.ones(aoi.shape, dtype=bool), raster.pixel_area_km2_per_row)
            if aoi_area == 0.0:
                return None
            return overlap_km2(aoi, mask, raster.pixel_area_km2_per_row) / aoi_area * 100.0
        scoped = raster.with_boundary_mask(boundary)
        return calc_fn(scoped, mask)
    if definition.kind == "binary_overlap_percent_of_selected":
        calc_fn = _OVERLAP_PERCENT_CALCULATORS.get(layer_id)
        if calc_fn is None:
            raise ValueError(f"No percent calculator registered for {layer_id}.")
        # Land-use mix is (polygon ∩ solution ∩ class) / (polygon ∩ solution).
        # water_regulation and other selected-percent metrics stay polygon-as-selected.
        use_solution_intersection = (
            selected_raster is not None and definition.metric_id.startswith("land_use_")
        )
        return calc_fn(selected_raster if use_solution_intersection else raster, mask)

    calc_fn = _OVERLAP_CALCULATORS.get(layer_id)
    if calc_fn is None:
        raise ValueError(f"No overlap calculator registered for {layer_id}.")
    return calc_fn(raster, mask)


def _calculate_categorical_overlap_metric(
    definition: MetricDefinition,
    raster: SolutionRaster,
    values: np.ndarray,
) -> float | None:
    layer_id = definition.layer_id or ""
    calc_fn = _CATEGORICAL_OVERLAP_CALCULATORS.get(layer_id)
    if calc_fn is None:
        raise ValueError(f"No categorical overlap calculator registered for {layer_id}.")
    return calc_fn(raster, values)


def _calculate_weighted_metric(
    definition: MetricDefinition,
    raster: SolutionRaster,
    values: np.ndarray,
) -> float | None:
    layer_id = definition.layer_id or ""
    if definition.kind == "weighted_percent_of_national":
        calc_fn = _WEIGHTED_PERCENT_CALCULATORS.get(layer_id)
        if calc_fn is None:
            raise ValueError(f"No weighted-percent calculator registered for {layer_id}.")
        return calc_fn(raster, values)

    calc_fn = _WEIGHTED_SUM_BY_METRIC_ID.get(definition.metric_id)
    if calc_fn is None:
        raise ValueError(f"No weighted-sum calculator registered for {definition.metric_id}.")
    return calc_fn(raster, values)


class SpeciesMetricUnavailable(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _calculate_species_metric(
    metric_id: str,
    definition: MetricDefinition,
    raster: SolutionRaster,
    matrices: dict[str, RuntimeSpeciesMatrix],
    species_index: RuntimeSpeciesQueryIndex | None,
    species_universe: CountedSpeciesUniverse | None,
    counts_cache: dict[str, int],
) -> tuple[float | int, set[str]]:
    if definition.kind == "species_group_coverage":
        raise SpeciesMetricUnavailable("requires_species_target_percent")

    if metric_id == _SPECIES_SECURED_METRIC_ID:
        raise SpeciesMetricUnavailable("requires_species_target_percent")

    if definition.kind in {
        "species_richness",
        "species_threatened_count",
        "species_endemic_count",
        "species_pct_of_national",
    } and species_universe is None:
        # Counting without the summary-CSV universe would count, and divide by, the
        # catalog species pool (~8,300). Fail closed instead.
        raise SpeciesMetricUnavailable(SPECIES_UNIVERSE_UNAVAILABLE)

    if definition.kind == "species_richness":
        group = definition.species_bucket
        if not group:
            raise SpeciesMetricUnavailable("species_metric_missing_bucket")
        return (
            _species_group_count(group, raster, matrices, species_index, species_universe, counts_cache),
            {group},
        )

    if definition.kind == "species_threatened_count":
        return (
            _species_group_count("threatened", raster, matrices, species_index, species_universe, counts_cache),
            {"threatened"},
        )

    if definition.kind == "species_endemic_count":
        return (
            _species_group_count("endemic", raster, matrices, species_index, species_universe, counts_cache),
            {"endemic"},
        )

    if definition.kind == "species_pct_of_national":
        missing = [group for group in CLASS_BUCKETS if group not in matrices]
        if missing:
            raise SpeciesMetricUnavailable("species_matrix_group_missing:" + ",".join(missing))
        present = sum(
            _species_group_count(group, raster, matrices, species_index, species_universe, counts_cache)
            for group in CLASS_BUCKETS
        )
        # Colombia's species total for every scope (national, SIRAP, sub-national): the
        # pinned summary-CSV universe minus zero-range species (8,123 for catalog 3.8.0).
        total = species_universe.species_count
        return (present / total) * 100.0, set(CLASS_BUCKETS)

    raise SpeciesMetricUnavailable(f"unhandled_species_kind:{definition.kind}")


def _species_group_count(
    group: str,
    raster: SolutionRaster,
    matrices: dict[str, RuntimeSpeciesMatrix],
    species_index: RuntimeSpeciesQueryIndex | None,
    species_universe: CountedSpeciesUniverse,
    counts_cache: dict[str, int],
) -> int:
    """Species of ``group`` present in the AOI that the counted universe includes."""
    if group in counts_cache:
        return counts_cache[group]
    records = None
    try:
        if species_index is not None:
            try:
                records = species_index.overlap_records(group, raster)
            except SpeciesIndexQueryError as exc:
                if not str(exc).startswith("species_index_group_missing:"):
                    raise
        if records is None:
            matrix_ref = matrices.get(group)
            if matrix_ref is None:
                raise SpeciesMetricUnavailable(f"species_matrix_group_missing:{group}")
            records = stream_species_overlap_records(matrix_ref, raster)
    except SpeciesIndexQueryError as exc:
        raise SpeciesMetricUnavailable(str(exc)) from exc
    count = sum(1 for record in records if species_universe.counts(record.scientific_name))
    counts_cache[group] = count
    return count
