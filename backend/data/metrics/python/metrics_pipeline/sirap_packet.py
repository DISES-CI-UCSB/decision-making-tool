"""Packet-authoritative SIRAP summary and SMSP metric inputs."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from itertools import chain, groupby
from pathlib import Path
from typing import Any, Callable

import numpy as np
from rasterio.crs import CRS

from boundaries.boundary_topology import (
    AnyBoundaryIndex,
    aggregate_prepared_sparse_boundary_weighted_sums,
    prepare_sparse_boundary_weighted_channels,
)
from calculators.species import SpeciesAccumulator
from calculators.species import SpeciesDetailSink
from local_io import CachedDownload, DownloadError, cached_download
from raster_metrics import SolutionRaster
from sparse.format import SparseFormatError, iter_species_matrix_chunks
from species_data import (
    DEFAULT_ENDEMIC_CSV,
    SpeciesRecord,
    compute_pool_sizes,
    load_species_records,
)
from species_target_policy import SpeciesTargetPolicy
from species_taxonomy import class_bucket, normalize_class_name

_SPECIES_CELL_CHUNK_SIZE = 1_000_000


@dataclass(frozen=True)
class SirapSummary:
    target_count: int
    met_target_count: int

    @property
    def targets_met_pct(self) -> float | None:
        if not self.target_count:
            return None
        return self.met_target_count / self.target_count * 100


def download_pinned(
    binding: dict[str, Any], cache_dir: Path, *, force: bool
) -> CachedDownload:
    """Download one packet asset and reject any checksum mismatch."""
    url = binding["url"]
    download = cached_download(url, cache_dir, force=force)
    if download.sha256 != binding["sha256"]:
        raise DownloadError(
            f"Packet asset checksum mismatch for {url!r}; expected "
            f"{binding['sha256']}, observed {download.sha256}."
        )
    return download


def read_summary(
    binding: dict[str, Any], cache_dir: Path, *, force: bool
) -> tuple[SirapSummary, CachedDownload]:
    """Read the packet's Prioritizr summary without using manifest metadata."""
    download = download_pinned(binding, cache_dir, force=force)
    try:
        with download.path.open(encoding="utf-8", newline="") as source:
            rows = list(csv.DictReader(source))
    except (OSError, csv.Error) as exc:
        raise ValueError(f"Could not parse regional summary CSV: {exc}") from exc
    if not rows or not {"met", "relative_target"}.issubset(rows[0]):
        raise ValueError("Regional summary CSV lacks required met/relative_target columns.")
    target_rows = [
        row
        for row in rows
        if _number(row.get("relative_target")) is not None
        and _parse_bool(row.get("met")) is not None
    ]
    return (
        SirapSummary(
            target_count=len(target_rows),
            met_target_count=sum(_parse_bool(row["met"]) is True for row in target_rows),
        ),
        download,
    )


def regional_species_richness(
    matrices: list[dict[str, Any]],
    raster: SolutionRaster,
    packet_grid_sha256: str,
    cache_dir: Path,
    *,
    force: bool,
) -> tuple[dict[str, int], list[dict[str, str]]]:
    """Count selected species directly from declared packet SMSP matrices."""
    counts = {bucket: 0 for bucket in ("mammals", "birds", "amphibians", "reptiles", "plants")}
    provenance: list[dict[str, str]] = []
    selected = raster.selected_mask.ravel()
    for binding in matrices:
        if binding["gridSha256"] != packet_grid_sha256:
            raise ValueError(
                f"Species matrix {binding['taxonomicClass']!r} is not pinned to "
                "the packet grid."
            )
        download = download_pinned(binding, cache_dir, force=force)
        declared_class = normalize_class_name(binding["taxonomicClass"])
        grid_validated = False
        species_has_overlap = False
        species_bucket = None
        for species, grid, grid_raw in iter_species_matrix_chunks(
            download.path,
            max_cells=_SPECIES_CELL_CHUNK_SIZE,
        ):
            if not grid_validated:
                if not _matrix_matches_packet_grid(grid, grid_raw, raster):
                    raise SparseFormatError(
                        f"Species matrix {binding['taxonomicClass']!r} grid differs "
                        "from the SIRAP solution grid."
                    )
                grid_validated = True
            if species.first and normalize_class_name(species.csv_class) != declared_class:
                raise SparseFormatError(
                    f"SMSP entry class {species.csv_class!r} does not match packet "
                    f"binding {binding['taxonomicClass']!r}."
                )
            if species.first:
                species_bucket = class_bucket(species.csv_class)
                species_has_overlap = False
            species_has_overlap = species_has_overlap or bool(
                np.any(selected[species.cell_ids])
            )
            if species.last and species_bucket is not None and species_has_overlap:
                counts[species_bucket] += 1
        provenance.append(
            {
                "taxonomicClass": binding["taxonomicClass"],
                "url": binding["url"],
                "sha256": binding["sha256"],
            }
        )
    return counts, provenance


def regional_species_accumulator(
    species_binding: dict[str, Any],
    raster: SolutionRaster,
    packet_grid_sha256: str,
    boundary_indexes: dict[str, AnyBoundaryIndex],
    cache_dir: Path,
    *,
    force: bool,
    target_policy: SpeciesTargetPolicy,
    coverage_species_filter: Callable[[str], bool],
    detail_sink: SpeciesDetailSink | None = None,
    endemic_csv_path: Path = DEFAULT_ENDEMIC_CSV,
    summary_species_cells: dict[str, tuple[float, float]] | None = None,
) -> tuple[SpeciesAccumulator, list[dict[str, str]]]:
    """Compute packet SMSP species metrics for the primary and nested scopes.

    SMSP cells are already on the packet grid.  We use each cell's grid-area
    weight as the species-range denominator, including cells the solution
    GeoTIFF stores as nodata. SIRAP exports often omit 0 (unselected PU), so
    clipping range to solution_data_valid_mask would make every species 100%.

    ``summary_species_cells`` (from ``summary_csv_species_cells``) maps each
    species of the solution's regional summary CSV to its
    ``(total_amount, absolute_held)`` planning-unit cell counts. The summary
    CSV is the source of truth for the primary (sirap) scope's species numbers
    (UCS-410). The packet grid is the region's bounding rectangle, larger than
    the CSV's planning area, so SMSP range (held / range for #2 and #3) and
    the set of ranged species disagree with the CSV: SMSP range is 1.5-3x the
    CSV's, and SMSP gives a range to species the CSV lists with 0. The primary
    scope is therefore recorded from the CSV row: a species with
    total_amount 0 enters no total, and coverage is absolute_held /
    total_amount. SMSP selection must agree with the CSV on presence
    (held > 0), or this fails closed. Nested scopes and species goals keep
    SMSP: the CSV has no per-boundary breakdown. None keeps SMSP everywhere
    (unit tests of the SMSP path only).

    Colombia-endemic flags (#27) come from ``endemic_csv_path``, the same
    responsibility CSV the national pipeline uses. The packet lookup is cached
    under a hashed filename, so the sibling-file fallback in
    ``load_species_records`` never finds it; a missing CSV therefore fails
    closed instead of silently reporting zero endemic species.
    """
    if not endemic_csv_path.is_file():
        raise FileNotFoundError(
            "SIRAP endemic species count requires the Colombia-endemic flag CSV; "
            f"not found at {endemic_csv_path}."
        )
    matrices = species_binding["matrices"]
    metadata_download = download_pinned(
        species_binding["metadataLookup"],
        cache_dir,
        force=force,
    )
    national_records = load_species_records(
        metadata_download.path,
        endemic_csv_path=endemic_csv_path,
    )
    expected_denominator = species_binding["nationalDenominator"]["nonFishCount"]
    if len(national_records) != expected_denominator:
        raise ValueError(
            "National species denominator mismatch: "
            f"packet declares {expected_denominator}, lookup contains "
            f"{len(national_records)} non-fish species."
        )
    national_by_name: dict[str, list[SpeciesRecord]] = {}
    for record in national_records:
        national_by_name.setdefault(
            normalize_species_name(record.scientific_name), []
        ).append(record)
    duplicate_national_names = {
        name: candidates
        for name, candidates in national_by_name.items()
        if len(candidates) != 1
    }
    if duplicate_national_names:
        raise ValueError(
            "National species lookup contains ambiguous normalized names: "
            f"{sorted(duplicate_national_names)[:8]}."
        )

    regional_names: set[str] = set()
    provenance: list[dict[str, str]] = []
    ranged_species = 0
    fully_covered_species = 0
    pool_sizes = compute_pool_sizes(national_records)
    accumulator = SpeciesAccumulator(
        target_pct=target_policy.scalar_target_pct,
        pool_sizes=pool_sizes,
        target_policy=target_policy,
        detail_sink=detail_sink,
        coverage_species_filter=coverage_species_filter,
        national_species_total_override=summary_csv_national_species_total(
            national_records, coverage_species_filter
        ),
    )
    accumulator.init_sub(
        {level: index.num_boundaries for level, index in boundary_indexes.items()}
    )
    selected = raster.selected_mask.ravel()
    pre_existing = raster.pre_existing_mask.ravel()
    new_prioritizr = raster.new_prioritizr_mask.ravel()
    area_m2 = raster.pixel_area_km2_per_row * 1_000_000.0
    for binding in matrices:
        if binding["gridSha256"] != packet_grid_sha256:
            raise ValueError(
                f"Species matrix {binding['taxonomicClass']!r} is not pinned to "
                "the packet grid."
            )
        download = download_pinned(binding, cache_dir, force=force)
        declared_class = normalize_class_name(binding["taxonomicClass"])
        grid_validated = False
        numbered_chunks = _number_species_chunks(
            iter_species_matrix_chunks(
                download.path,
                max_cells=_SPECIES_CELL_CHUNK_SIZE,
            )
        )
        for _, grouped in groupby(numbered_chunks, key=lambda item: item[0]):
            items = (item for _, item in grouped)
            first_entry, grid, grid_raw = next(items)
            entries = chain(((first_entry, grid, grid_raw),), items)
            if not grid_validated:
                if not _matrix_matches_packet_grid(grid, grid_raw, raster):
                    raise SparseFormatError(
                        f"Species matrix {binding['taxonomicClass']!r} grid differs "
                        "from the SIRAP solution grid."
                    )
                grid_validated = True
            if normalize_class_name(first_entry.csv_class) != declared_class:
                raise SparseFormatError(
                    f"SMSP entry class {first_entry.csv_class!r} does not match packet "
                    f"binding {binding['taxonomicClass']!r}."
                )
            normalized_name = normalize_species_name(first_entry.name)
            if normalized_name in regional_names:
                raise ValueError(
                    "Regional species matrices contain duplicate name "
                    f"{first_entry.name!r}."
                )
            regional_names.add(normalized_name)
            candidates = national_by_name.get(normalized_name, [])
            if len(candidates) != 1:
                raise ValueError(
                    f"Regional species {first_entry.name!r} has {len(candidates)} "
                    "matches in the pinned national lookup."
                )
            record = candidates[0]
            if normalize_class_name(record.csv_class) != declared_class:
                raise ValueError(
                    f"Regional species {first_entry.name!r} class "
                    f"{first_entry.csv_class!r} "
                    f"does not match national class {record.csv_class!r}."
                )
            has_cells, selected_equals_total = _record_species_in_chunks(
                accumulator=accumulator,
                record=record,
                species_name=first_entry.name,
                cell_chunks=(entry.cell_ids for entry, _, _ in entries),
                raster_width=raster.fingerprint.width,
                area_m2=area_m2,
                selected=selected,
                pre_existing=pre_existing,
                new_prioritizr=new_prioritizr,
                boundary_indexes=boundary_indexes,
                primary_scope_cells=(
                    None
                    if summary_species_cells is None
                    else _summary_cells_for(summary_species_cells, normalized_name)
                ),
            )
            accumulator.species_processed += 1
            accumulator.species_aligned += 1
            if has_cells:
                accumulator.species_with_range += 1
                ranged_species += 1
                if selected_equals_total:
                    fully_covered_species += 1
        provenance.append(
            {
                "taxonomicClass": binding["taxonomicClass"],
                "url": binding["url"],
                "sha256": download.sha256,
            }
        )

    _reject_selected_equals_total_tautology(ranged_species, fully_covered_species)
    accumulator.species_expected = len(regional_names)
    provenance.append(
        {
            "taxonomicClass": "national-metadata",
            "url": metadata_download.url,
            "sha256": metadata_download.sha256,
        }
    )
    return accumulator, provenance


def summary_csv_national_species_total(
    national_records: list[SpeciesRecord],
    coverage_species_filter: Callable[[str], bool],
    zero_range_species: frozenset[str] | None = None,
) -> int:
    """#28's denominator for a SIRAP solution: Colombia's species, not the region's.

    "% of National Species Total" is the share of the country's species found
    in the scope. The packet's SMSP matrices only hold the region's species, so
    the accumulator's own count of ranged species would be the regional total
    (5,684 for Eje Cafetero) and #28 would read close to 100%. The total
    is the species the solution's summary CSV counts that have a modelled
    national range, the same rule as national solutions (UCS-410): 8,123 for
    every SIRAP summary CSV.

    The national lookup still gives a range to the 6 species that every
    summary CSV lists with 0 km2, so those come out through the pinned
    zero-range list (``speciesZeroRange`` in the release contract,
    ``species_universe.load_pinned_zero_range_species``). Pass
    ``zero_range_species`` (normalized names) to override it in tests.
    """
    if zero_range_species is None:
        from species_universe import load_pinned_zero_range_species

        zero_range_species = load_pinned_zero_range_species()
    return sum(
        1
        for record in national_records
        if (record.range_km2 or 0) > 0
        and normalize_species_name(record.scientific_name) not in zero_range_species
        and coverage_species_filter(record.scientific_name)
    )


def summary_csv_species_cells(summary_csv_path: Path) -> dict[str, tuple[float, float]]:
    """``{normalized name: (total_amount, absolute_held)}`` for a SIRAP summary CSV's species rows.

    Both are Mesa planning-unit cell counts in the solution's planning area. A
    species row without numeric values fails closed: the CSV is the source of
    truth for the sirap scope's species numbers (UCS-410).
    """
    cells: dict[str, tuple[float, float]] = {}
    with summary_csv_path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if (row.get("feature_type") or "").strip().lower() != "species":
                continue
            name = normalize_species_name(row.get("feature") or "")
            if not name:
                continue
            try:
                total = float(row["total_amount"])
                held = float(row["absolute_held"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(
                    f"Summary CSV species {row.get('feature')!r} has no numeric "
                    "total_amount/absolute_held."
                ) from exc
            if name in cells:
                raise ValueError(f"Summary CSV lists species {row.get('feature')!r} twice.")
            if total < 0 or held < 0 or held > total:
                raise ValueError(
                    f"Summary CSV species {row.get('feature')!r} has held {held} "
                    f"outside [0, total_amount {total}]."
                )
            cells[name] = (total, held)
    return cells


def _summary_cells_for(
    summary_species_cells: dict[str, tuple[float, float]],
    normalized_name: str,
) -> tuple[float, float]:
    """The CSV row's cells, or (0, 0) for a species the CSV omits.

    A species the CSV omits is already left out by the coverage filter; it is
    recorded with no range so it can't enter any primary-scope total either.
    """
    return summary_species_cells.get(normalized_name, (0.0, 0.0))


def normalize_species_name(value: str) -> str:
    """Normalize only formatting differences; never infer taxonomic synonyms."""
    return re.sub(r"\s+", " ", value.replace("_", " ").strip().lower())


def _record_species_in_chunks(
    *,
    accumulator: SpeciesAccumulator,
    record: SpeciesRecord,
    species_name: str,
    cell_chunks,
    raster_width: int,
    area_m2: np.ndarray,
    selected: np.ndarray,
    pre_existing: np.ndarray,
    new_prioritizr: np.ndarray,
    boundary_indexes: dict[str, AnyBoundaryIndex],
    primary_scope_cells: tuple[float, float] | None = None,
) -> tuple[bool, bool]:
    national = np.zeros(4, dtype=np.float64)
    national_cells = np.zeros(4, dtype=np.int64)
    has_cells = False
    per_level = {
        level: [
            np.zeros(index.num_boundaries, dtype=np.float64)
            for _ in range(4)
        ]
        for level, index in boundary_indexes.items()
    }
    per_level_cells = {
        level: [
            np.zeros(index.num_boundaries, dtype=np.float64)
            for _ in range(4)
        ]
        for level, index in boundary_indexes.items()
    }
    for cells in cell_chunks:
        cells = np.asarray(cells, dtype=np.intp)
        if cells.size and (cells.min() < 0 or cells.max() >= selected.size):
            raise SparseFormatError(
                f"SMSP entry {species_name!r} contains an out-of-grid cell index."
            )
        # Keep every in-grid SMSP cell. SIRAP solution GeoTIFFs often store
        # unselected planning units as nodata, so clipping to
        # solution_data_valid_mask collapses range to selected cells and
        # reports 100% coverage for every species.
        has_cells = has_cells or bool(cells.size)
        weights = area_m2[cells // raster_width]
        selected_cells = selected[cells]
        pre_existing_cells = pre_existing[cells]
        new_prioritizr_cells = new_prioritizr[cells]
        national += (
            float(weights.sum()),
            float(weights[selected_cells].sum()),
            float(weights[pre_existing_cells].sum()),
            float(weights[new_prioritizr_cells].sum()),
        )
        national_cells += (
            cells.size,
            int(np.count_nonzero(selected_cells)),
            int(np.count_nonzero(pre_existing_cells)),
            int(np.count_nonzero(new_prioritizr_cells)),
        )
        cell_weights = np.ones(cells.size, dtype=np.float64)
        prepared_cells = prepare_sparse_boundary_weighted_channels(
            cells,
            cell_weights,
            selected=selected_cells,
            pre_existing=pre_existing_cells,
            new_prioritizr=new_prioritizr_cells,
            num_pixels=selected.size,
        )
        prepared = prepare_sparse_boundary_weighted_channels(
            cells,
            weights,
            selected=selected_cells,
            pre_existing=pre_existing_cells,
            new_prioritizr=new_prioritizr_cells,
            num_pixels=selected.size,
        )
        for level, index in boundary_indexes.items():
            channels = aggregate_prepared_sparse_boundary_weighted_sums(
                index, prepared
            )
            for total, values in zip(
                per_level[level],
                (
                    channels.total,
                    channels.selected,
                    channels.pre_existing,
                    channels.new_prioritizr,
                ),
                strict=True,
            ):
                total += values
            cell_channels = aggregate_prepared_sparse_boundary_weighted_sums(
                index, prepared_cells
            )
            for total, values in zip(
                per_level_cells[level],
                (
                    cell_channels.total,
                    cell_channels.selected,
                    cell_channels.pre_existing,
                    cell_channels.new_prioritizr,
                ),
                strict=True,
            ):
                total += values

    # Primary (sirap) scope from the summary CSV row (see
    # regional_species_accumulator). record_species_national only uses the
    # selected/total ratio and their signs for the scope counters, so CSV cell
    # counts stand in for areas; the split areas only feed the detail sink,
    # which is detached here.
    if primary_scope_cells is None:
        primary_selected, primary_total = national[1], national[0]
        primary_pre_existing, primary_new = national[2], national[3]
    else:
        primary_total, primary_selected = primary_scope_cells
        if (primary_selected > 0) != (national[1] > 0):
            raise ValueError(
                f"Regional species {species_name!r}: SMSP selected area "
                f"{national[1]:g} m2 disagrees with the summary CSV's "
                f"absolute_held {primary_selected:g} (total_amount "
                f"{primary_total:g}) on whether it is present."
            )
        primary_pre_existing, primary_new = 0.0, None
    sink = accumulator.detail_sink
    accumulator.detail_sink = None
    try:
        accumulator.record_species_national(
            record,
            primary_selected,
            primary_total,
            pre_existing_range_area_m2=primary_pre_existing,
            new_prioritizr_range_area_m2=primary_new,
        )
        for level, (total, selected_area, pre_existing_area, new_area) in per_level.items():
            accumulator.record_species_sub_level(
                record,
                level,
                selected_area,
                total,
                pre_existing_per_boundary=pre_existing_area,
                new_prioritizr_per_boundary=new_area,
            )
    finally:
        accumulator.detail_sink = sink
    if sink is not None:
        sink.record_national(
            record,
            float(national_cells[1]),
            float(national_cells[0]),
            pre_existing_area_m2=float(national_cells[2]),
            new_prioritizr_area_m2=float(national_cells[3]),
            display_range_km2=float(national[0]) / 1_000_000.0,
        )
        for level, (total, selected_cells, pre_cells, new_cells) in per_level_cells.items():
            sink.record_sub_level(
                record,
                level,
                selected_cells,
                total,
                pre_existing_per_boundary=pre_cells,
                new_prioritizr_per_boundary=new_cells,
                display_range_km2_per_boundary=per_level[level][0] / 1_000_000.0,
            )
    return has_cells, bool(has_cells and national[0] > 0 and national[1] + 1e-9 >= national[0])


_SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED = 50


def _reject_selected_equals_total_tautology(
    ranged_species: int, fully_covered_species: int
) -> None:
    """Fail closed when every in-range species is 100% covered.

    That pattern is the signature of clipping species range to selected-only
    solution rasters (unselected planning units stored as nodata).
    """
    if (
        ranged_species >= _SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED
        and fully_covered_species == ranged_species
    ):
        raise ValueError(
            "SIRAP species coverage is tautological: every in-range species has "
            "selected area equal to range area. Unselected planning units must "
            "remain in the species-range denominator."
        )


def _number_species_chunks(chunks):
    species_index = -1
    for item in chunks:
        chunk = item[0]
        if chunk.first:
            species_index += 1
        yield species_index, item


def _matrix_matches_solution(matrix: Any, raster: SolutionRaster) -> bool:
    fingerprint = raster.fingerprint
    transform = matrix.transform or (
        matrix.x_scale,
        0.0,
        matrix.x_origin,
        0.0,
        matrix.y_scale,
        matrix.y_origin,
    )
    return (
        matrix.width == fingerprint.width
        and matrix.height == fingerprint.height
        and tuple(transform) == tuple(fingerprint.transform)
        and matrix.crs is not None
        and fingerprint.crs is not None
        and CRS.from_user_input(matrix.crs) == CRS.from_user_input(fingerprint.crs)
    )


def _matrix_matches_packet_grid(
    matrix: Any,
    grid_raw: dict[str, Any],
    raster: SolutionRaster,
) -> bool:
    """Validate a full grid header, or packet-bound dimensions for legacy SMSP."""
    if matrix is not None:
        return _matrix_matches_solution(matrix, raster)
    # The regional converter's first-generation SMSP bundles retain cell-grid
    # dimensions but not affine/CRS metadata. Their manifest grid checksum and
    # per-matrix checksum are the authoritative spatial binding; dimensions
    # still prevent applying cell indexes to a differently sized raster.
    return (
        grid_raw.get("width") == raster.fingerprint.width
        and grid_raw.get("height") == raster.fingerprint.height
    )


def _number(value: object) -> float | None:
    try:
        parsed = float(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if np.isfinite(parsed) else None


def _parse_bool(value: object) -> bool | None:
    normalized = str(value or "").strip().lower()
    if normalized in {"true", "1"}:
        return True
    if normalized in {"false", "0"}:
        return False
    return None
