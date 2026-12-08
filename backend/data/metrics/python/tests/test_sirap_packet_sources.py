import copy
import hashlib

import numpy as np
import pytest

import main as pipeline
from blob_manifest import (
    ManifestError,
    ResolvedManifest,
    regional_packet_identity,
    resolve_solution_layer,
)
from boundaries.boundary_topology import ExclusiveBoundaryIndex
from metrics_contract import PROVENANCE_KEY, build_metrics_provenance, provenance_issues
from solution_input_signature import canonical_sha256
from sirap_packet import (
    _SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED,
    _reject_selected_equals_total_tautology,
    read_summary,
    regional_species_accumulator,
    regional_species_richness,
    summary_csv_species_cells,
)
from sparse.format import SparseMetadata, SpeciesMatrixEntry, encode_species_matrix
from species_target_policy import SpeciesTargetPolicy
from helpers import raster_from_fixture
from metric_definitions import computable_metrics
from calculators.species import SpeciesPoolSizes, SpeciesScopeCounts, SpeciesScopeMetrics


def _sirap_solution(region_id: str = "eje-cafetero") -> dict:
    return {
        "id": f"{region_id}-solution",
        "scope": "sirap",
        "sirapId": region_id,
        "regionalInputPacket": {
            "format": "sirap-metric-input-packet-v1",
            "regionId": region_id,
            "grid": {"sha256": "a" * 64},
            "authoritativeSummary": {
                "url": "https://packets.test/summary.csv",
                "sha256": "b" * 64,
                "schema": "prioritizr-summary-v1",
            },
            "layers": {
                "wetlands": {
                    "url": "https://packets.test/humedales_EC.tif",
                    "sha256": "c" * 64,
                    "rendering": {"valueType": "binary", "selectedValue": 1},
                }
            },
            "species": {
                "universePolicy": "regional-summary",
                "matrices": [
                    {
                        "taxonomicClass": "Plantae",
                        "format": "smsp-v1",
                        "url": "https://packets.test/plants.smsp.gz",
                        "sha256": "d" * 64,
                        "gridSha256": "a" * 64,
                    }
                ],
            },
        },
    }


@pytest.fixture
def manifest() -> ResolvedManifest:
    return ResolvedManifest(
        url="https://manifest.test/manifest.json",
        raw={},
        public_blob_host="https://manifest.test",
        layers_by_id={
            "wetlands": {
                "id": "wetlands",
                "displayUrl": "https://national.test/wetlands.tif",
                "sparseSource": {
                    "sourceUrl": "https://national.test/wetlands.tif",
                    "sourceSha256": "e" * 64,
                    "url": "https://national.test/wetlands.sparse.gz",
                    "sha256": "f" * 64,
                },
            }
        },
        national_solutions=[],
    )


def test_sirap_wetlands_binding_overrides_national_layer(manifest: ResolvedManifest):
    binding = resolve_solution_layer(manifest, _sirap_solution(), "wetlands")

    assert binding["url"].endswith("/humedales_EC.tif")
    assert binding["sha256"] == "c" * 64


def test_sirap_missing_layer_fails_closed_without_national_fallback(
    manifest: ResolvedManifest,
):
    with pytest.raises(ManifestError, match="national sources are forbidden"):
        resolve_solution_layer(manifest, _sirap_solution(), "carbon")


def test_sirap_sparse_binding_cannot_use_global_manifest_source(
    manifest: ResolvedManifest,
):
    solution = _sirap_solution()
    binding = pipeline._layer_sparse_binding(
        manifest,
        solution,
        "wetlands",
        solution["regionalInputPacket"]["layers"]["wetlands"]["url"],
    )

    assert binding.source_url == "https://packets.test/humedales_EC.tif"
    assert binding.source_sha256 == "c" * 64
    assert binding.sparse_url is None
    assert binding.sparse_sha256 is None


def test_national_solution_keeps_manifest_layer_resolution(manifest: ResolvedManifest):
    binding = resolve_solution_layer(manifest, {"id": "national"}, "wetlands")

    assert binding["displayUrl"] == "https://national.test/wetlands.tif"


def test_sirap_reporting_exclusions_are_explicitly_not_applicable():
    overrides = pipeline._sirap_status_metric_overrides()

    assert set(overrides) == {
        "carbon_storage_biomass",
        "national_contribution",
        "mangrove_coverage",
        "soil_organic_carbon",
        "carbon_pct_of_national",
    }
    assert all(metric["status"] == "not_applicable" for metric in overrides.values())
    assert all(metric["value"] is None for metric in overrides.values())
    assert all(metric["source"] == "n/a" for metric in overrides.values())
    assert all(metric["notes"] for metric in overrides.values())


def test_complete_regional_smsp_keeps_all_richness_metrics_ready():
    counts = SpeciesScopeCounts(
        by_bucket={
            "mammals": 11,
            "birds": 22,
            "amphibians": 33,
            "reptiles": 44,
            "plants": 55,
        }
    )
    metrics = SpeciesScopeMetrics.from_counts(
        counts,
        SpeciesPoolSizes(
            by_bucket={
                "mammals": 256,
                "birds": 1552,
                "amphibians": 184,
                "reptiles": 160,
                "plants": 6148,
            },
            total_non_fish=8300,
            threatened_total=213,
        ),
    )
    richness_definitions = [
        definition
        for definition in computable_metrics()
        if definition.kind == "species_richness"
    ]

    results = [
        pipeline._compute_species_metric(
            definition,
            metrics,
            SpeciesTargetPolicy("scalar", 17.0, {}, None),
        )
        for definition in richness_definitions
    ]

    assert [result["status"] for result in results] == ["ready"] * 5
    assert [result["value"] for result in results] == [11, 22, 33, 44, 55]


def test_packet_identity_changes_with_region_grid_or_layer_checksum():
    eje = _sirap_solution("eje-cafetero")
    orinoquia = copy.deepcopy(eje)
    orinoquia["sirapId"] = "orinoquia"
    orinoquia["regionalInputPacket"]["regionId"] = "orinoquia"
    orinoquia["regionalInputPacket"]["grid"]["sha256"] = "e" * 64
    orinoquia["regionalInputPacket"]["layers"]["wetlands"]["sha256"] = "f" * 64

    assert canonical_sha256(regional_packet_identity(eje)) != canonical_sha256(
        regional_packet_identity(orinoquia)
    )


def test_sirap_provenance_omits_unused_national_species_csv():
    provenance = build_metrics_provenance(
        "land",
        regional_packet=True,
        species_csv_url="https://national.test/species.csv",
    )

    assert provenance["generationConfig"]["regionalPacket"] is True
    assert provenance["generationConfig"]["speciesCsvUrl"] is None
    assert provenance_issues({PROVENANCE_KEY: provenance}) == []


def test_national_only_provenance_keeps_national_sources():
    provenance = build_metrics_provenance(
        "land",
        national_only=True,
        species_csv_url="https://national.test/species.csv",
    )

    assert provenance["generationConfig"]["regionalPacket"] is False
    assert provenance["generationConfig"]["speciesCsvUrl"] == "https://national.test/species.csv"
    assert provenance["boundaryProvenance"]["sources"]
    assert provenance_issues({PROVENANCE_KEY: provenance}) == []


def test_packet_summary_is_parsed_from_its_pinned_csv(tmp_path):
    summary = tmp_path / "summary.csv"
    summary.write_text(
        "feature,met,relative_target\nwetlands,TRUE,0.7\nforest,FALSE,0.5\nposthoc,NA,NA\n",
        encoding="utf-8",
    )
    binding = {
        "url": summary.as_uri(),
        "sha256": hashlib.sha256(summary.read_bytes()).hexdigest(),
    }

    parsed, download = read_summary(binding, tmp_path / "cache", force=False)

    assert parsed.targets_met_pct == 50
    assert download.sha256 == binding["sha256"]


def test_packet_summary_rejects_checksum_mismatch(tmp_path):
    summary = tmp_path / "summary.csv"
    summary.write_text("feature,met,relative_target\nwetlands,TRUE,0.7\n", encoding="utf-8")

    with pytest.raises(Exception, match="checksum mismatch"):
        read_summary({"url": summary.as_uri(), "sha256": "0" * 64}, tmp_path, force=False)


def test_packet_smsp_counts_declared_class_and_leaves_missing_class_absent(tmp_path):
    raster = raster_from_fixture(
        {"shape": [2, 2], "pixel_area_km2": 1, "selected": [[True, False], [False, True]], "valid": [[True, True], [True, True]]}
    )
    metadata = SparseMetadata(
        width=2,
        height=2,
        x_origin=0,
        y_origin=2,
        x_scale=1,
        y_scale=-1,
        nodata=None,
        crs="EPSG:32618",
        count=1,
        transform=(1, 0, 0, 0, -1, 2),
    )
    encoded = encode_species_matrix(
        [
            SpeciesMatrixEntry(
                name="Unspecified mammal",
                iucn="",
                csv_class="Mammalia",
                cell_ids=np.array([0], dtype=np.uint32),
                metadata=metadata,
            )
        ]
    )
    matrix = tmp_path / "mammals.smsp.gz"
    matrix.write_bytes(encoded)
    binding = {
        "taxonomicClass": "Mammalia",
        "format": "smsp-v1",
        "url": matrix.as_uri(),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "gridSha256": "a" * 64,
    }

    counts, provenance = regional_species_richness(
        [binding], raster, "a" * 64, tmp_path / "cache", force=False
    )

    assert counts["mammals"] == 1
    assert counts["plants"] == 0
    assert provenance == [
        {
            "taxonomicClass": "Mammalia",
            "url": matrix.as_uri(),
            "sha256": binding["sha256"],
        }
    ]


def test_packet_smsp_fans_out_scope_presence_and_coverage(tmp_path, monkeypatch):
    monkeypatch.setattr("sirap_packet._SPECIES_CELL_CHUNK_SIZE", 1)
    raster = raster_from_fixture(
        {
            "shape": [2, 2],
            "pixel_area_km2": 1,
            "selected": [[True, False], [False, True]],
            "valid": [[True, False], [True, True]],
        }
    )
    metadata = SparseMetadata(
        width=2,
        height=2,
        x_origin=0,
        y_origin=2,
        x_scale=1,
        y_scale=-1,
        nodata=None,
        crs="EPSG:32618",
        count=1,
        transform=(1, 0, 0, 0, -1, 2),
    )
    encoded = encode_species_matrix(
        [
            SpeciesMatrixEntry(
                name="Test species",
                iucn="EN",
                csv_class="Mammalia",
                cell_ids=np.array([0, 1], dtype=np.uint32),
                metadata=metadata,
            )
        ]
    )
    matrix = tmp_path / "mammals.smsp.gz"
    matrix.write_bytes(encoded)
    lookup = tmp_path / "species.csv"
    lookup.write_text(
        "scientific_name,class,iucn_status,range_km2\n"
        "Test species,Mammalia,EN,2\n",
        encoding="utf-8",
    )
    binding = {
        "taxonomicClass": "Mammalia",
        "format": "smsp-v1",
        "url": matrix.as_uri(),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "gridSha256": "a" * 64,
    }
    owners = np.array([0, 1, 0, 1], dtype=np.int32)
    boundary_index = ExclusiveBoundaryIndex(
        level="departments",
        boundary_ids=("left", "right"),
        boundary_names=("Left", "Right"),
        boundary_provenance=(),
        total_claims=4,
        claimed_pixels=4,
        overlap_pixels=0,
        max_multiplicity=1,
        estimated_bytes=owners.nbytes,
        estimated_peak_build_bytes=owners.nbytes,
        flat=owners,
    )
    recorded = []

    class DetailSink:
        def record_national(self, species, selected_area_m2, total_area_m2, **kwargs):
            recorded.append(
                ("national", species.scientific_name, selected_area_m2, total_area_m2)
            )

        def record_sub_level(
            self, species, level, selected_per_boundary, total_per_boundary, **kwargs
        ):
            recorded.append(
                (
                    level,
                    species.scientific_name,
                    selected_per_boundary.tolist(),
                    total_per_boundary.tolist(),
                )
            )

    accumulator, _ = regional_species_accumulator(
        {
            "matrices": [binding],
            "metadataLookup": {
                "url": lookup.as_uri(),
                "sha256": hashlib.sha256(lookup.read_bytes()).hexdigest(),
            },
            "nationalDenominator": {"nonFishCount": 1},
        },
        raster,
        "a" * 64,
        {"departments": boundary_index},
        tmp_path / "cache",
        force=False,
        target_policy=SpeciesTargetPolicy("scalar", 50.0, {}, None),
        coverage_species_filter=lambda _name: True,
        detail_sink=DetailSink(),
    )

    assert accumulator.national.by_bucket["mammals"] == 1
    assert accumulator.sub["departments"][0].by_bucket["mammals"] == 1
    assert accumulator.sub["departments"][1].by_bucket["mammals"] == 0
    assert accumulator.sub["departments"][0].threatened_secured == 1
    assert accumulator.sub["departments"][0].coverage_by_bucket["mammals"].met == 1
    assert [row[:2] for row in recorded] == [
        ("national", "Test species"),
        ("departments", "Test species"),
    ]
    assert recorded[0][2:] == (1.0, 2.0)
    assert recorded[1][2:] == ([1.0, 0.0], [1.0, 1.0])


def test_packet_smsp_counts_selected_only_nodata_cells_as_uncovered_range(
    tmp_path, monkeypatch
):
    """Published SIRAP TIFs store unselected PUs as nodata, so valid==selected."""
    monkeypatch.setattr("sirap_packet._SPECIES_CELL_CHUNK_SIZE", 1)
    raster = raster_from_fixture(
        {
            "shape": [2, 2],
            "pixel_area_km2": 1,
            "selected": [[True, False], [False, False]],
            "valid": [[True, False], [False, False]],
        }
    )
    metadata = SparseMetadata(
        width=2,
        height=2,
        x_origin=0,
        y_origin=2,
        x_scale=1,
        y_scale=-1,
        nodata=None,
        crs="EPSG:32618",
        count=1,
        transform=(1, 0, 0, 0, -1, 2),
    )
    encoded = encode_species_matrix(
        [
            SpeciesMatrixEntry(
                name="Test species",
                iucn="EN",
                csv_class="Mammalia",
                cell_ids=np.array([0, 1], dtype=np.uint32),
                metadata=metadata,
            )
        ]
    )
    matrix = tmp_path / "mammals.smsp.gz"
    matrix.write_bytes(encoded)
    lookup = tmp_path / "species.csv"
    lookup.write_text(
        "scientific_name,class,iucn_status,range_km2\n"
        "Test species,Mammalia,EN,2\n",
        encoding="utf-8",
    )
    binding = {
        "taxonomicClass": "Mammalia",
        "format": "smsp-v1",
        "url": matrix.as_uri(),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "gridSha256": "a" * 64,
    }
    recorded = []

    class DetailSink:
        def record_national(self, species, selected_area_m2, total_area_m2, **kwargs):
            recorded.append((selected_area_m2, total_area_m2))

        def record_sub_level(self, *args, **kwargs):
            return None

    regional_species_accumulator(
        {
            "matrices": [binding],
            "metadataLookup": {
                "url": lookup.as_uri(),
                "sha256": hashlib.sha256(lookup.read_bytes()).hexdigest(),
            },
            "nationalDenominator": {"nonFishCount": 1},
        },
        raster,
        "a" * 64,
        {},
        tmp_path / "cache",
        force=False,
        target_policy=SpeciesTargetPolicy("scalar", 50.0, {}, None),
        coverage_species_filter=lambda _name: True,
        detail_sink=DetailSink(),
    )

    assert recorded == [(1.0, 2.0)]


@pytest.mark.parametrize(
    ("species_in_summary_csv", "expected_coverage_total"), [(True, 1), (False, 0)]
)
def test_packet_smsp_species_group_coverage_counts_only_summary_csv_species(
    tmp_path, monkeypatch, species_in_summary_csv, expected_coverage_total
):
    """UCS-205: SIRAP's Species Coverage Breakdown follows the packet summary CSV.

    A species with range data but no summary CSV row is left out of the
    breakdown, and (UCS-410) out of richness, presence and #28's denominator.
    """
    monkeypatch.setattr("sirap_packet._SPECIES_CELL_CHUNK_SIZE", 1)
    raster = raster_from_fixture(
        {
            "shape": [2, 2],
            "pixel_area_km2": 1,
            "selected": [[True, False], [False, False]],
            "valid": [[True, False], [False, False]],
        }
    )
    metadata = SparseMetadata(
        width=2,
        height=2,
        x_origin=0,
        y_origin=2,
        x_scale=1,
        y_scale=-1,
        nodata=None,
        crs="EPSG:32618",
        count=1,
        transform=(1, 0, 0, 0, -1, 2),
    )
    encoded = encode_species_matrix(
        [
            SpeciesMatrixEntry(
                name="Test species",
                iucn="EN",
                csv_class="Mammalia",
                cell_ids=np.array([0, 1], dtype=np.uint32),
                metadata=metadata,
            )
        ]
    )
    matrix = tmp_path / "mammals.smsp.gz"
    matrix.write_bytes(encoded)
    lookup = tmp_path / "species.csv"
    lookup.write_text(
        "scientific_name,class,iucn_status,range_km2\n"
        "Test species,Mammalia,EN,2\n",
        encoding="utf-8",
    )
    binding = {
        "taxonomicClass": "Mammalia",
        "format": "smsp-v1",
        "url": matrix.as_uri(),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "gridSha256": "a" * 64,
    }

    accumulator, _ = regional_species_accumulator(
        {
            "matrices": [binding],
            "metadataLookup": {
                "url": lookup.as_uri(),
                "sha256": hashlib.sha256(lookup.read_bytes()).hexdigest(),
            },
            "nationalDenominator": {"nonFishCount": 1},
        },
        raster,
        "a" * 64,
        {},
        tmp_path / "cache",
        force=False,
        target_policy=SpeciesTargetPolicy("scalar", 30.0, {}, None),
        coverage_species_filter=lambda _name: species_in_summary_csv,
    )

    assert accumulator.national.by_bucket["mammals"] == expected_coverage_total
    assert accumulator.national.threatened_present == expected_coverage_total
    assert accumulator.national_species_total() == expected_coverage_total
    coverage = accumulator.national.coverage_by_bucket["mammals"]
    assert coverage.total == expected_coverage_total


def test_packet_smsp_pct_of_national_divides_by_national_summary_csv_total(
    tmp_path, monkeypatch
):
    """UCS-410: SIRAP #28 is a share of Colombia's species, not the region's.

    The packet matrices hold only the region's species (1 here), so the
    accumulator's own ranged-species count is regional. #28's denominator is
    the summary-CSV species with a modelled national range in the lookup (2):
    one regional species, one species elsewhere in the country, and neither the
    species the summary CSV omits nor a lookup species with no range count.
    """
    monkeypatch.setattr("sirap_packet._SPECIES_CELL_CHUNK_SIZE", 1)
    raster = raster_from_fixture(
        {
            "shape": [2, 2],
            "pixel_area_km2": 1,
            "selected": [[True, False], [False, False]],
            "valid": [[True, False], [False, False]],
        }
    )
    metadata = SparseMetadata(
        width=2,
        height=2,
        x_origin=0,
        y_origin=2,
        x_scale=1,
        y_scale=-1,
        nodata=None,
        crs="EPSG:32618",
        count=1,
        transform=(1, 0, 0, 0, -1, 2),
    )
    encoded = encode_species_matrix(
        [
            SpeciesMatrixEntry(
                name="Regional species",
                iucn="EN",
                csv_class="Mammalia",
                cell_ids=np.array([0, 1], dtype=np.uint32),
                metadata=metadata,
            )
        ]
    )
    matrix = tmp_path / "mammals.smsp.gz"
    matrix.write_bytes(encoded)
    lookup = tmp_path / "species.csv"
    lookup.write_text(
        "scientific_name,class,iucn_status,range_km2\n"
        "Regional species,Mammalia,EN,2\n"
        "Elsewhere species,Mammalia,LC,5\n"
        "Unlisted species,Mammalia,LC,7\n"
        "Rangeless species,Mammalia,LC,0\n",
        encoding="utf-8",
    )
    summary_csv_species = {"regional species", "elsewhere species", "rangeless species"}

    accumulator, _ = regional_species_accumulator(
        {
            "matrices": [
                {
                    "taxonomicClass": "Mammalia",
                    "format": "smsp-v1",
                    "url": matrix.as_uri(),
                    "sha256": hashlib.sha256(encoded).hexdigest(),
                    "gridSha256": "a" * 64,
                }
            ],
            "metadataLookup": {
                "url": lookup.as_uri(),
                "sha256": hashlib.sha256(lookup.read_bytes()).hexdigest(),
            },
            "nationalDenominator": {"nonFishCount": 4},
        },
        raster,
        "a" * 64,
        {},
        tmp_path / "cache",
        force=False,
        target_policy=SpeciesTargetPolicy("scalar", 30.0, {}, None),
        coverage_species_filter=lambda name: name.lower() in summary_csv_species,
    )

    assert accumulator.national.counted_species_with_range == 1
    assert accumulator.national_species_total() == 2
    metrics = SpeciesScopeMetrics.from_counts(
        accumulator.national,
        accumulator.pool_sizes,
        national_species_total=accumulator.national_species_total(),
    )
    assert metrics.pct_denominator == 2
    assert metrics.pct_denominator_from_summary_csv
    assert metrics.pct_of_national == pytest.approx(50.0)


def _two_species_packet(tmp_path, cells_by_name):
    metadata = SparseMetadata(
        width=2,
        height=2,
        x_origin=0,
        y_origin=2,
        x_scale=1,
        y_scale=-1,
        nodata=None,
        crs="EPSG:32618",
        count=1,
        transform=(1, 0, 0, 0, -1, 2),
    )
    encoded = encode_species_matrix(
        [
            SpeciesMatrixEntry(
                name=name,
                iucn="LC",
                csv_class="Mammalia",
                cell_ids=np.array(cells, dtype=np.uint32),
                metadata=metadata,
            )
            for name, cells in cells_by_name.items()
        ]
    )
    matrix = tmp_path / "mammals.smsp.gz"
    matrix.write_bytes(encoded)
    lookup = tmp_path / "species.csv"
    lookup.write_text(
        "scientific_name,class,iucn_status,range_km2\n"
        + "".join(f"{name},Mammalia,LC,4\n" for name in cells_by_name),
        encoding="utf-8",
    )
    return {
        "matrices": [
            {
                "taxonomicClass": "Mammalia",
                "format": "smsp-v1",
                "url": matrix.as_uri(),
                "sha256": hashlib.sha256(encoded).hexdigest(),
                "gridSha256": "a" * 64,
            }
        ],
        "metadataLookup": {
            "url": lookup.as_uri(),
            "sha256": hashlib.sha256(lookup.read_bytes()).hexdigest(),
        },
        "nationalDenominator": {"nonFishCount": len(cells_by_name)},
    }


def _one_selected_cell_raster():
    return raster_from_fixture(
        {
            "shape": [2, 2],
            "pixel_area_km2": 1,
            "selected": [[True, False], [False, False]],
            "valid": [[True, False], [False, False]],
        }
    )


def _primary_counts(tmp_path, binding, policy, summary_species_cells):
    accumulator, _ = regional_species_accumulator(
        binding,
        _one_selected_cell_raster(),
        "a" * 64,
        {},
        tmp_path / "cache",
        force=False,
        target_policy=policy,
        coverage_species_filter=lambda _name: True,
        summary_species_cells=summary_species_cells,
    )
    return accumulator.national


_SCALAR_30 = SpeciesTargetPolicy("scalar", 30.0, {}, None)
_DUAL = SpeciesTargetPolicy("dual_reference", None, {}, None)


@pytest.mark.parametrize("policy", [_SCALAR_30, _DUAL], ids=["scalar", "dual_reference"])
def test_packet_species_with_zero_summary_csv_range_leave_primary_scope_totals(
    tmp_path, monkeypatch, policy
):
    """UCS-410: the SIRAP summary CSV is the source of truth for #2's totals.

    The packet grid is the region's bounding rectangle, so a species can have
    SMSP cells outside the planning area while the summary CSV lists it with
    total_amount 0. It must not enter the primary (sirap) scope's #2 totals
    (target or 17%/30% reference) as "not met".
    """
    monkeypatch.setattr("sirap_packet._SPECIES_CELL_CHUNK_SIZE", 1)
    binding = _two_species_packet(
        tmp_path,
        {"Planning species": [0, 1], "Outside species": [3]},
    )

    def totals(cells):
        national = _primary_counts(tmp_path, binding, policy, cells)
        if policy.kind == "scalar":
            return national.coverage_by_bucket["mammals"].total, national.all_present
        return (
            national.reference_coverage_by_threshold[17.0]["mammals"].total,
            national.all_present,
        )

    assert totals(None) == (2, 1)
    assert totals({"planning species": (2.0, 1.0), "outside species": (0.0, 0.0)}) == (1, 1)


def test_packet_primary_scope_coverage_is_summary_csv_held_over_total(
    tmp_path, monkeypatch
):
    """UCS-410: sirap-scope met / not met is the CSV's absolute_held / total_amount.

    SMSP range on the bounding-rectangle grid is larger than the CSV's, so
    held / SMSP range understates coverage. Here SMSP gives 1 of 4 cells (25%)
    and the CSV 1 of 2 (50%): only the CSV meets 30%.
    """
    monkeypatch.setattr("sirap_packet._SPECIES_CELL_CHUNK_SIZE", 1)
    binding = _two_species_packet(tmp_path, {"Planning species": [0, 1, 2, 3]})

    smsp = _primary_counts(tmp_path, binding, _DUAL, None)
    csv_rule = _primary_counts(tmp_path, binding, _DUAL, {"planning species": (2.0, 1.0)})

    assert smsp.reference_coverage_by_threshold[17.0]["mammals"].met == 1
    assert smsp.reference_coverage_by_threshold[30.0]["mammals"].met == 0
    assert csv_rule.reference_coverage_by_threshold[17.0]["mammals"].met == 1
    assert csv_rule.reference_coverage_by_threshold[30.0]["mammals"].met == 1
    assert csv_rule.reference_coverage_by_threshold[30.0]["mammals"].total == 1
    scalar = _primary_counts(tmp_path, binding, _SCALAR_30, {"planning species": (2.0, 1.0)})
    assert scalar.coverage_by_bucket["mammals"].met == 1
    assert scalar.all_present == 1


@pytest.mark.parametrize(
    ("cells_by_name", "summary_cells"),
    [
        ({"Planning species": [0, 1]}, {"planning species": (0.0, 0.0)}),
        ({"Planning species": [0, 1]}, {"planning species": (2.0, 0.0)}),
        ({"Planning species": [1, 2]}, {"planning species": (2.0, 1.0)}),
    ],
    ids=["csv-zero-range", "csv-not-held", "smsp-not-selected"],
)
def test_packet_presence_disagreeing_with_summary_csv_fails_closed(
    tmp_path, monkeypatch, cells_by_name, summary_cells
):
    monkeypatch.setattr("sirap_packet._SPECIES_CELL_CHUNK_SIZE", 1)
    binding = _two_species_packet(tmp_path, cells_by_name)
    with pytest.raises(ValueError, match="on whether it is present"):
        _primary_counts(tmp_path, binding, _SCALAR_30, summary_cells)


def test_summary_csv_species_cells_reads_species_rows(tmp_path):
    summary = tmp_path / "summary.csv"
    summary.write_text(
        "feature,met,total_amount,absolute_held,feature_type,class\n"
        "Zero_species,NA,0,0,species,Mammalia\n"
        "Ranged species,NA,12,3,species,Mammalia\n"
        "paramos,TRUE,0,0,strategic ecosystem,NA\n",
        encoding="utf-8",
    )
    assert summary_csv_species_cells(summary) == {
        "zero species": (0.0, 0.0),
        "ranged species": (12.0, 3.0),
    }


@pytest.mark.parametrize(
    "row", ["Bad species,NA,NA,NA,species,Mammalia", "Bad species,NA,2,3,species,Mammalia"]
)
def test_summary_csv_species_cells_fails_closed_on_unusable_rows(tmp_path, row):
    summary = tmp_path / "summary.csv"
    summary.write_text(
        "feature,met,total_amount,absolute_held,feature_type,class\n" + row + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        summary_csv_species_cells(summary)


def test_reject_selected_equals_total_tautology_skips_small_inventories():
    _reject_selected_equals_total_tautology(1, 1)
    _reject_selected_equals_total_tautology(
        _SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED - 1,
        _SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED - 1,
    )


def test_reject_selected_equals_total_tautology_fails_closed_on_full_inventory():
    with pytest.raises(ValueError, match="tautological"):
        _reject_selected_equals_total_tautology(
            _SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED,
            _SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED,
        )
    _reject_selected_equals_total_tautology(
        _SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED,
        _SIRAP_SPECIES_TAUTOLOGY_MIN_RANGED - 1,
    )


def test_packet_smsp_rejects_checksum_mismatch(tmp_path):
    raster = raster_from_fixture(
        {
            "shape": [2, 2],
            "pixel_area_km2": 1,
            "selected": [[True, False], [False, True]],
            "valid": [[True, True], [True, True]],
        }
    )
    metadata = SparseMetadata(
        width=2,
        height=2,
        x_origin=0,
        y_origin=2,
        x_scale=1,
        y_scale=-1,
        nodata=None,
        crs="EPSG:32618",
        count=1,
        transform=(1, 0, 0, 0, -1, 2),
    )
    matrix = tmp_path / "mammals.smsp.gz"
    matrix.write_bytes(
        encode_species_matrix(
            [
                SpeciesMatrixEntry(
                    name="Unspecified mammal",
                    iucn="",
                    csv_class="Mammalia",
                    cell_ids=np.array([0], dtype=np.uint32),
                    metadata=metadata,
                )
            ]
        )
    )

    with pytest.raises(Exception, match="checksum mismatch"):
        regional_species_richness(
            [
                {
                    "taxonomicClass": "Mammalia",
                    "format": "smsp-v1",
                    "url": matrix.as_uri(),
                    "sha256": "0" * 64,
                    "gridSha256": "a" * 64,
                }
            ],
            raster,
            "a" * 64,
            tmp_path / "cache",
            force=False,
        )


def _endemic_packet_inputs(tmp_path):
    """One endemic mammal whose range covers both selected cells of a 2x2 packet grid."""
    raster = raster_from_fixture(
        {
            "shape": [2, 2],
            "pixel_area_km2": 1,
            "selected": [[True, False], [False, True]],
            "valid": [[True, False], [True, True]],
        }
    )
    metadata = SparseMetadata(
        width=2,
        height=2,
        x_origin=0,
        y_origin=2,
        x_scale=1,
        y_scale=-1,
        nodata=None,
        crs="EPSG:32618",
        count=1,
        transform=(1, 0, 0, 0, -1, 2),
    )
    encoded = encode_species_matrix(
        [
            SpeciesMatrixEntry(
                name="Endemic species",
                iucn="LC",
                csv_class="Mammalia",
                cell_ids=np.array([0, 3], dtype=np.uint32),
                metadata=metadata,
            )
        ]
    )
    matrix = tmp_path / "mammals.smsp.gz"
    matrix.write_bytes(encoded)
    lookup = tmp_path / "species.csv"
    lookup.write_text(
        "scientific_name,class,iucn_status,range_km2\n"
        "Endemic species,Mammalia,LC,2\n",
        encoding="utf-8",
    )
    endemic_csv = tmp_path / "endemic.csv"
    endemic_csv.write_text(
        "scientific_name,class,endemic\nEndemic species,Mammalia,1\n",
        encoding="utf-8",
    )
    species_binding = {
        "matrices": [
            {
                "taxonomicClass": "Mammalia",
                "format": "smsp-v1",
                "url": matrix.as_uri(),
                "sha256": hashlib.sha256(encoded).hexdigest(),
                "gridSha256": "a" * 64,
            }
        ],
        "metadataLookup": {
            "url": lookup.as_uri(),
            "sha256": hashlib.sha256(lookup.read_bytes()).hexdigest(),
        },
        "nationalDenominator": {"nonFishCount": 1},
    }
    boundary_index = ExclusiveBoundaryIndex(
        level="departments",
        boundary_ids=("left", "right"),
        boundary_names=("Left", "Right"),
        boundary_provenance=(),
        total_claims=4,
        claimed_pixels=4,
        overlap_pixels=0,
        max_multiplicity=1,
        estimated_bytes=16,
        estimated_peak_build_bytes=16,
        flat=np.array([0, 1, 0, 1], dtype=np.int32),
    )
    return raster, species_binding, boundary_index, endemic_csv


def test_packet_smsp_counts_endemic_species_in_sirap_and_nested_scopes(tmp_path):
    """#27 for SIRAP used to be 0 everywhere: the packet lookup was loaded without
    the Colombia-endemic flag CSV (found by the sirap-2026-12-08-v8 rebuild)."""
    raster, species_binding, boundary_index, endemic_csv = _endemic_packet_inputs(tmp_path)

    accumulator, _ = regional_species_accumulator(
        species_binding,
        raster,
        "a" * 64,
        {"departments": boundary_index},
        tmp_path / "cache",
        force=False,
        target_policy=SpeciesTargetPolicy("scalar", 50.0, {}, None),
        coverage_species_filter=lambda _name: True,
        endemic_csv_path=endemic_csv,
    )

    assert accumulator.national.endemic_present == 1
    # Cell 0 is in "left" and cell 3 in "right"; both are selected.
    assert accumulator.sub["departments"][0].endemic_present == 1
    assert accumulator.sub["departments"][1].endemic_present == 1


def test_packet_smsp_fails_closed_without_endemic_flag_csv(tmp_path):
    raster, species_binding, boundary_index, _ = _endemic_packet_inputs(tmp_path)

    with pytest.raises(FileNotFoundError, match="endemic"):
        regional_species_accumulator(
            species_binding,
            raster,
            "a" * 64,
            {"departments": boundary_index},
            tmp_path / "cache",
            force=False,
            target_policy=SpeciesTargetPolicy("scalar", 50.0, {}, None),
            coverage_species_filter=lambda _name: True,
            endemic_csv_path=tmp_path / "missing-endemic.csv",
        )


def test_packet_smsp_default_endemic_csv_is_the_national_responsibility_csv():
    import inspect

    from species_data import DEFAULT_ENDEMIC_CSV

    default = inspect.signature(regional_species_accumulator).parameters[
        "endemic_csv_path"
    ].default
    assert default == DEFAULT_ENDEMIC_CSV
    assert default.is_file()


_LAND_USE_CLASSIC_IDEAM = {
    "coberturas_artificial_surfaces": 1,
    "coberturas_agricultural_areas": 2,
    "coberturas_forests_and_semi_natural_areas": 3,
    "coberturas_wetlands": 4,
    "coberturas_water_bodies": 5,
}


def _land_use_packet_inputs(tmp_path):
    """A 4x4 packet coberturas raster and a SIRAP selection of its top-left 2x2.

    Like a real SIRAP raster, the selection is the only valid solution data.
    """

    import rasterio
    from rasterio.transform import from_origin

    from raster_metrics import SolutionRaster, read_reference_raster

    classes = np.array(
        [
            [3, 3, 2, 2],
            [3, 3, 2, 2],
            [1, 2, 2, 2],
            [5, 4, 2, 2],
        ],
        dtype=np.uint8,
    )
    clc_path = tmp_path / "ideam_clc_2022_level1_national.tif"
    with rasterio.open(
        clc_path,
        "w",
        driver="GTiff",
        width=4,
        height=4,
        count=1,
        dtype="uint8",
        crs="EPSG:9377",
        transform=from_origin(4_800_000.0, 2_100_000.0, 1000.0, 1000.0),
        nodata=0,
    ) as dataset:
        dataset.write(classes, 1)
    grid = read_reference_raster(clc_path)
    selected = np.zeros((4, 4), dtype=bool)
    selected[:2, :2] = True
    solution_raster = SolutionRaster(
        path=tmp_path / "solution.tif",
        selected_mask=selected,
        valid_mask=selected.copy(),
        pixel_area_km2_per_row=grid.pixel_area_km2_per_row,
        fingerprint=grid.fingerprint,
        selected_cells=4,
        valid_cells=4,
    )
    sha256 = hashlib.sha256(clc_path.read_bytes()).hexdigest()
    solution = _sirap_solution()
    solution["regionalInputPacket"]["layers"].update(
        {
            layer_id: {
                "url": clc_path.as_uri(),
                "sha256": sha256,
                "rendering": {"valueType": "binary", "selectedValue": selected_value},
            }
            for layer_id, selected_value in _LAND_USE_CLASSIC_IDEAM.items()
        }
    )
    return solution, solution_raster


def test_sirap_land_use_of_aoi_uses_packet_aoi_not_the_selection(
    tmp_path, manifest: ResolvedManifest, monkeypatch
):
    from raster_align import RasterAlignmentCache

    solution, solution_raster = _land_use_packet_inputs(tmp_path)
    land_use_aoi = pipeline._sirap_land_use_aoi(
        manifest,
        solution,
        solution_raster,
        RasterAlignmentCache(tmp_path / "cache"),
        tmp_path / "cache",
        False,
    )
    assert land_use_aoi.raster.valid_cells == 16

    land_use = tuple(
        definition
        for definition in computable_metrics()
        if definition.metric_id.startswith("land_use_")
    )
    monkeypatch.setattr(pipeline, "computable_metrics", lambda: land_use)
    rows = pipeline._build_metrics(
        solution_raster,
        solution,
        manifest,
        pipeline._LayerMaskCache(),
        pipeline._LayerValueCache(),
        tmp_path,
        False,
        preloaded_layer_masks=dict(land_use_aoi.layer_masks),
        grouped_metric_overrides=pipeline._sirap_land_use_of_aoi_overrides(land_use_aoi),
    )
    by_id = {row["metricId"]: row for row in rows}

    # #51-#56 describe the selection (all forest); #73-#77 describe the packet AOI.
    assert by_id["land_use_forests_and_semi_natural_areas_pct"]["value"] == pytest.approx(100.0)
    assert by_id["land_use_agricultural_areas_pct"]["value"] == pytest.approx(0.0)
    of_aoi = {
        "land_use_forests_and_semi_natural_areas_pct_of_aoi": 25.0,
        "land_use_agricultural_areas_pct_of_aoi": 56.25,
        "land_use_artificial_surfaces_pct_of_aoi": 6.25,
        "land_use_wetlands_pct_of_aoi": 6.25,
        "land_use_water_bodies_pct_of_aoi": 6.25,
    }
    for metric_id, expected in of_aoi.items():
        assert by_id[metric_id]["status"] == "ready"
        assert by_id[metric_id]["value"] == pytest.approx(expected)
    assert (
        by_id["land_use_forests_and_semi_natural_areas_pct_of_aoi"]["value"]
        != by_id["land_use_forests_and_semi_natural_areas_pct"]["value"]
    )

    # Without the packet AOI the selection is the denominator and #73-#77
    # repeat #51-#56; this is the 3.8.0 SIRAP run's bug.
    unfixed = {
        row["metricId"]: row
        for row in pipeline._build_metrics(
            solution_raster,
            solution,
            manifest,
            pipeline._LayerMaskCache(),
            pipeline._LayerValueCache(),
            tmp_path,
            False,
            preloaded_layer_masks=dict(land_use_aoi.layer_masks),
        )
    }
    assert unfixed["land_use_forests_and_semi_natural_areas_pct_of_aoi"]["value"] == pytest.approx(100.0)


def test_sirap_land_use_of_aoi_intersects_the_packet_aoi_with_a_boundary(
    tmp_path, manifest: ResolvedManifest
):
    from raster_align import RasterAlignmentCache

    solution, solution_raster = _land_use_packet_inputs(tmp_path)
    land_use_aoi = pipeline._sirap_land_use_aoi(
        manifest,
        solution,
        solution_raster,
        RasterAlignmentCache(tmp_path / "cache"),
        tmp_path / "cache",
        False,
    )
    left_half = np.zeros((4, 4), dtype=bool)
    left_half[:, :2] = True

    rows = pipeline._sirap_land_use_of_aoi_overrides(land_use_aoi, left_half)

    assert rows["land_use_forests_and_semi_natural_areas_pct_of_aoi"]["value"] == pytest.approx(50.0)
    assert rows["land_use_agricultural_areas_pct_of_aoi"]["value"] == pytest.approx(12.5)
    assert rows["land_use_water_bodies_pct_of_aoi"]["value"] == pytest.approx(12.5)
    assert "within the boundary" in rows["land_use_wetlands_pct_of_aoi"]["notes"]


def test_sirap_land_use_of_aoi_fails_closed_on_mixed_or_remapped_coberturas():
    from backfill_land_use_of_aoi import SourcePinError
    from sirap_land_use_aoi import packet_coberturas_source

    bindings = {
        layer_id: {
            "url": "https://packets.test/clc.tif",
            "sha256": "c" * 64,
            "rendering": {"valueType": "binary", "selectedValue": selected_value},
        }
        for layer_id, selected_value in _LAND_USE_CLASSIC_IDEAM.items()
    }
    assert packet_coberturas_source(bindings) == ("https://packets.test/clc.tif", "c" * 64)

    remapped = copy.deepcopy(bindings)
    remapped["coberturas_forests_and_semi_natural_areas"]["rendering"]["selectedValue"] = 1
    with pytest.raises(SourcePinError, match="classic IDEAM"):
        packet_coberturas_source(remapped)

    mixed = copy.deepcopy(bindings)
    mixed["coberturas_wetlands"]["url"] = "https://packets.test/other.tif"
    with pytest.raises(SourcePinError, match="share one coberturas raster"):
        packet_coberturas_source(mixed)

    missing = copy.deepcopy(bindings)
    del missing["coberturas_water_bodies"]
    with pytest.raises(SourcePinError, match="no binding"):
        packet_coberturas_source(missing)


def test_sirap_national_species_total_drops_the_pinned_zero_range_species():
    """UCS-410: SIRAP #28 divides by 8,123, like national solutions.

    The national lookup gives Megaceryle alcyon a range, but every summary
    CSV lists it with 0 km2, so the pinned zero-range list takes it out.
    """
    from sirap_packet import summary_csv_national_species_total
    from species_data import SpeciesRecord
    from species_universe import load_pinned_zero_range_species

    def record(name: str, range_km2: float) -> SpeciesRecord:
        return SpeciesRecord(
            scientific_name=name,
            csv_class="Aves",
            iucn_status="LC",
            range_km2=range_km2,
            bucket="birds",
            threatened=False,
        )

    records = [record("Ara macao", 10.0), record("Megaceryle alcyon", 3.0), record("No range", 0.0)]
    pinned = load_pinned_zero_range_species()
    assert len(pinned) == 6 and "megaceryle alcyon" in pinned
    assert summary_csv_national_species_total(records, lambda _name: True) == 1
    assert summary_csv_national_species_total(
        records, lambda _name: True, zero_range_species=frozenset()
    ) == 2
