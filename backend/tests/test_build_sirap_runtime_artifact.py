"""Phase 1 tests for the regional SIRAP custom-AOI artifact builder."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from affine import Affine

from scripts import build_sirap_runtime_artifact as builder
from scripts.aligned_cache import read_fingerprint, sha256_file
from scripts.build_runtime_artifact import DownloadedSource

PUBLIC_BLOB_HOST = builder.PUBLIC_BLOB_HOST
RELEASE_ID = "sirap-test-release"
SIRAP_ID = "eje-cafetero"
GRID = Affine(300.0, 0.0, 1000.0, 0.0, -300.0, 2000.0)
# The packet's national species lookup: regional matrices carry no IUCN status.
SPECIES_LOOKUP_URL = f"{PUBLIC_BLOB_HOST}/inputs/features/species/biomod_spp_ranges_updatedIUCN.csv"
SPECIES_LOOKUP_CSV = b"scientific_name,class,iucn_status,range_km2\nAlouatta palliata,Mammalia,VU,1.0\n"
SPECIES_LOOKUP_SHA256 = hashlib.sha256(SPECIES_LOOKUP_CSV).hexdigest()


def write_raster(path: Path, data: np.ndarray, *, crs: str, transform: Affine) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=data.shape[1],
        height=data.shape[0],
        count=1,
        dtype=data.dtype,
        crs=crs,
        transform=transform,
        nodata=255,
    ) as dataset:
        dataset.write(data, 1)
    return path


def fake_release_manifest() -> dict:
    solutions = [
        {
            "id": f"{SIRAP_ID}-{index:03d}",
            "name": f"Fixture solution {index}",
            "scope": "sirap",
            "sirapId": SIRAP_ID,
            "displayUrl": f"{PUBLIC_BLOB_HOST}/solutions/{SIRAP_ID}-{index:03d}.tif",
            "blobPath": f"releases/{RELEASE_ID}/solutions/{SIRAP_ID}-{index:03d}.tif",
            "rasterSha256": "a" * 64,
            "precomputedMetricUrls": {
                "mecNationalDenominator": (
                    f"{PUBLIC_BLOB_HOST}/releases/{RELEASE_ID}/mec/v2/national-denominator.mec.json"
                ),
            },
        }
        for index in range(1, 41)
    ]
    solutions.extend(
        {
            "id": f"sirap-orinoquia-fixture-{index:02d}",
            "name": f"Orinoquia fixture {index}",
            "scope": "sirap",
            "sirapId": "orinoquia",
            "displayUrl": f"{PUBLIC_BLOB_HOST}/solutions/orinoquia-{index:02d}.tif",
            "blobPath": f"releases/{RELEASE_ID}/solutions/orinoquia-{index:02d}.tif",
            "rasterSha256": "b" * 64,
        }
        for index in range(1, 17)
    )
    return {
        "format": "sirap-runtime-manifest-v1",
        "releaseId": RELEASE_ID,
        "publicBlobHost": PUBLIC_BLOB_HOST,
        "solutions": solutions,
    }


def fake_packet_manifest(*, ecosystem_sha256: str, species_sha256: str = "f" * 64) -> dict:
    return {
        "format": "sirap-approved-packet-manifest-v2",
        "solutions": [
            {
                "id": f"{SIRAP_ID}-{index:03d}",
                "sirapId": SIRAP_ID,
            "regionalInputPacket": _packet_for(
                SIRAP_ID,
                ecosystem_sha256=ecosystem_sha256,
                species_sha256=species_sha256,
            ),
            }
            for index in range(1, 41)
        ]
        + [
            {
                "id": f"sirap-orinoquia-fixture-{index:02d}",
                "sirapId": "orinoquia",
                "regionalInputPacket": _packet_for(
                    "orinoquia",
                    ecosystem_sha256=ecosystem_sha256,
                    species_sha256=species_sha256,
                ),
            }
            for index in range(1, 17)
        ],
    }


def _packet_for(
    sirap_id: str,
    *,
    ecosystem_sha256: str,
    species_sha256: str = "f" * 64,
) -> dict:
    return {
        "format": "sirap-metric-input-packet-v2",
        "regionId": sirap_id,
        "grid": {"sha256": "c" * 64},
        "authoritativeSummary": {
            "url": f"file://packet/{sirap_id}/summary.csv",
            "sha256": "d" * 64,
            "schema": "prioritizr-summary-v1",
        },
        "layers": {
            builder.ECOSYSTEM_LAYER_ID: {
                "url": f"{PUBLIC_BLOB_HOST}/inputs/features/ecosystems/{sirap_id}_mec.tif",
                "sha256": ecosystem_sha256,
                "rendering": {"valueType": "categorical"},
            }
        },
        "species": {
            "universePolicy": "regional-matrices-national-metadata",
            "metadataLookup": {
                "url": SPECIES_LOOKUP_URL,
                "sha256": SPECIES_LOOKUP_SHA256,
                "schema": "biomod-species-taxonomy-iucn-v1",
            },
            "joinPolicy": "normalized-formatting-only-fail-closed-v1",
            "matrices": [
                {
                    "taxonomicClass": "Magnoliopsida",
                    "format": "smsp-v1",
                    "url": f"{PUBLIC_BLOB_HOST}/inputs/features/species/{sirap_id}_plants.smsp.gz",
                    "sha256": species_sha256,
                    "gridSha256": "c" * 64,
                }
            ],
        },
    }


def publish_fixture_sources(tmp_path: Path) -> dict[str, Path]:
    solution = write_raster(
        tmp_path / "published" / f"{SIRAP_ID}-001.tif",
        np.array([[1, 0, 2], [0, 1, 255]], dtype=np.uint8),
        crs="EPSG:9377",
        transform=GRID,
    )
    ecosystem = write_raster(
        tmp_path / "published" / f"{SIRAP_ID}_mec.tif",
        np.array([[10, 11, 12], [13, 14, 15]], dtype=np.uint16),
        crs="EPSG:9377",
        transform=GRID,
    )
    strategic_sources: dict[str, Path] = {}
    for layer_id, filename, _metric_id in builder.STRATEGIC_LAYER_SPECS:
        strategic_sources[layer_id] = write_raster(
            tmp_path / "published" / filename,
            np.array([[1, 0, 0], [0, 1, 0]], dtype=np.uint8),
            crs="EPSG:4326",
            transform=Affine(0.01, 0.0, -75.0, 0.0, -0.01, 5.0),
        )
    species_source = tmp_path / "published" / f"{SIRAP_ID}_plants.smsp.gz"
    species_source.write_bytes(b"fixture species matrix")
    species_lookup = tmp_path / "published" / "biomod_spp_ranges_updatedIUCN.csv"
    species_lookup.write_bytes(SPECIES_LOOKUP_CSV)
    crosswalk = tmp_path / "published" / "crosswalk.csv"
    crosswalk.write_text(
        "rasterValue,tipoEcosistema,biomeFamily,broadBiomeContext,"
        "biomeRegion,broadEcosystem,detailedEcosystem\n"
        "10,Bosque,Orobioma,Contexto bosque,Orobioma Región,Forest,Forest detail\n",
        encoding="utf-8",
    )
    provenance = tmp_path / "published" / "provenance.json"
    provenance.write_text(
        json.dumps(
            {
                "format": "mec-2024-provenance-v1",
                "generatedAt": "2026-09-02T00:00:00Z",
                "source": {"publisher": "IDEAM"},
                "catalog": {
                    "rowCount": 1,
                    "crosswalkSha256": sha256_file(crosswalk),
                    "crosswalkSignature": "fixture",
                    "tupleFields": [
                        "tipo_ecos",
                        "gran_bioma",
                        "bioma_iavh",
                        "ecos_sintesis",
                        "ecos_general",
                    ],
                },
                "outputs": {
                    "compositeRaster": {"sha256": sha256_file(ecosystem)},
                    "crosswalk": {"sha256": sha256_file(crosswalk)},
                },
                "rasterization": {"dtype": "uint16", "nodata": 0},
                "grid": {"fingerprintSha256": "fixture"},
            }
        ),
        encoding="utf-8",
    )
    catalog = tmp_path / "published" / "catalog.csv"
    catalog.write_text("biome,biome_id\nForest,10\n", encoding="utf-8")
    summary = tmp_path / "published" / "summary.csv"
    summary.write_text(
        "\n".join(
            [
                (
                    "feature,met,total_amount,absolute_target,absolute_held,"
                    "absolute_shortfall,relative_target,relative_held,"
                    "relative_shortfall,scenario,evaluated,total_amount_km2,"
                    "absolute_held_km2,feature_type,class"
                ),
                (
                    f"paramos,TRUE,100,17,17,0,0.17,0.17,0,,"
                    "prioritizr_model,9,4.25,strategic ecosystem,NA"
                ),
                (
                    f"Forest,TRUE,100,30,30,0,0.3,0.3,0,,"
                    "prioritizr_model,9,2.7,ecosystem,NA"
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    denominator = tmp_path / "published" / "national-denominator.mec.json"
    denominator.write_text(
        json.dumps(
            {
                "format": "mec-national-denominator-v1",
                "releaseId": RELEASE_ID,
            }
        ),
        encoding="utf-8",
    )
    published = {
        f"{PUBLIC_BLOB_HOST}/solutions/{SIRAP_ID}-001.tif": solution,
        f"{PUBLIC_BLOB_HOST}/inputs/features/ecosystems/{SIRAP_ID}_mec.tif": ecosystem,
        f"{PUBLIC_BLOB_HOST}/inputs/features/species/{SIRAP_ID}_plants.smsp.gz": species_source,
        SPECIES_LOOKUP_URL: species_lookup,
        builder.published_source_summary_url(
            builder.SirapReleaseManifest(
                url="https://example.invalid/manifest.json",
                release_id=RELEASE_ID,
                public_blob_host=PUBLIC_BLOB_HOST,
                solutions=[],
            ),
            f"{SIRAP_ID}-001",
        ): summary,
        f"{PUBLIC_BLOB_HOST}/releases/{RELEASE_ID}/mec/v2/national-denominator.mec.json": denominator,
        builder.MESA_ECOSYSTEM_CATALOG_URL: catalog,
    }
    for layer_id, filename, _metric_id in builder.STRATEGIC_LAYER_SPECS:
        published[
            f"{PUBLIC_BLOB_HOST}/inputs/features/strategic/{filename}"
        ] = strategic_sources[layer_id]
    for index in range(1, 41):
        solution_id = f"{SIRAP_ID}-{index:03d}"
        published[
            builder.published_source_summary_url(
                builder.SirapReleaseManifest(
                    url="https://example.invalid/manifest.json",
                    release_id=RELEASE_ID,
                    public_blob_host=PUBLIC_BLOB_HOST,
                    solutions=[],
                ),
                solution_id,
            )
        ] = summary
    from scripts.build_runtime_artifact import ECOSYSTEM_SOURCE_URLS_BY_GRID

    for url in ECOSYSTEM_SOURCE_URLS_BY_GRID["land-solution"].values():
        if url.endswith(".csv"):
            published[url] = crosswalk
        elif url.endswith(".json"):
            published[url] = provenance
    return published


def build_fixture_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    **namespace_overrides: object,
) -> Path:
    published = publish_fixture_sources(tmp_path)
    release_path = tmp_path / "release-manifest.json"
    packet_path = tmp_path / "packet-manifest.json"
    release_path.write_text(json.dumps(fake_release_manifest()), encoding="utf-8")
    ecosystem_path = published[f"{PUBLIC_BLOB_HOST}/inputs/features/ecosystems/{SIRAP_ID}_mec.tif"]
    packet_path.write_text(
        json.dumps(
            fake_packet_manifest(
                ecosystem_sha256=sha256_file(ecosystem_path),
                species_sha256=sha256_file(published[f"{PUBLIC_BLOB_HOST}/inputs/features/species/{SIRAP_ID}_plants.smsp.gz"]),
            )
        ),
        encoding="utf-8",
    )

    def fake_download(url: str, target: Path, *, force: bool) -> DownloadedSource:
        source = published.get(url)
        if source is None:
            raise AssertionError(f"Unexpected download URL: {url}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        return DownloadedSource(target, sha256_file(target), target.stat().st_size)

    artifact_root = tmp_path / "runtime-artifacts"
    monkeypatch.setattr(builder, "download_source", fake_download)
    def fake_build_species_bitset(
        _matrix_paths: dict[str, Path],
        data_path: Path,
        metadata_path: Path,
    ) -> None:
        data_path.parent.mkdir(parents=True, exist_ok=True)
        data_path.write_bytes(b"fixture species bitset")
        metadata_path.write_text('{"format":"fixture"}', encoding="utf-8")

    monkeypatch.setattr(builder, "build_species_bitset", fake_build_species_bitset)
    namespace = {
        "sirap_id": SIRAP_ID,
        "release_id": RELEASE_ID,
        "artifact_dir": artifact_root,
        "manifest_url": release_path.as_uri(),
        "packet_manifest_url": packet_path.as_uri(),
        "force": False,
        **namespace_overrides,
    }
    monkeypatch.setattr(builder, "parse_args", lambda: argparse.Namespace(**namespace))
    builder.main()
    return artifact_root / SIRAP_ID


def test_filter_solutions_returns_only_requested_sirap() -> None:
    solutions = fake_release_manifest()["solutions"]
    regional = builder.filter_solutions(solutions, SIRAP_ID)
    assert len(regional) == 40
    assert all(item["sirapId"] == SIRAP_ID for item in regional)


def test_builds_regional_manifest_with_expected_shape(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    artifact_dir = build_fixture_artifact(tmp_path, monkeypatch)
    manifest = json.loads((artifact_dir / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["artifact_kind"] == builder.ARTIFACT_KIND
    assert manifest["sirap_id"] == SIRAP_ID
    assert manifest["release_id"] == RELEASE_ID
    assert len(manifest["solution_rasters"]) == 40
    assert manifest["reference_grid"]["width"] == 3
    assert manifest["reference_grid"]["height"] == 2
    assert manifest["reference_grid"]["crs"] == "EPSG:9377"
    assert manifest["valid_data"]["valid_cell_count"] == 5
    assert manifest["raster_layers"][0]["layer_id"] == builder.ECOSYSTEM_LAYER_ID
    strategic_layers = {
        layer["layer_id"]: layer for layer in manifest["raster_layers"][1:]
    }
    assert {
        layer["metric_ids"][0]
        for layer in strategic_layers.values()
    } == {
        "ecosystem_coverage_paramo",
        "ecosystem_coverage_wetlands",
        "ecosystem_coverage_dry_forest",
        "mangrove_coverage",
    }
    assert manifest["authoritative_summary"]["format"] == builder.SOURCE_SUMMARY_FORMAT
    assert manifest["ecosystem_inventory"]["raster"]["checksum"]["value"]
    assert manifest["sirap_coverage"]["format"] == builder.SIRAP_RUNTIME_COVERAGE_FORMAT
    assert manifest["sirap_coverage"]["solution_targets"]["eje-cafetero-001"]["target_count"] == 2
    assert all(
        entry["target_count"] > 0
        for entry in manifest["sirap_coverage"]["solution_targets"].values()
    )
    assert manifest["mec_national_denominator"]["source_url"].endswith(
        "national-denominator.mec.json"
    )
    assert manifest["species_matrices"][0]["group"] == "plants"
    assert set(manifest["species_bitset"]) == {"data", "metadata"}
    # UCS-410: SIRAP #28 divides by Colombia's 8,123 counted species, not the packet's pool.
    assert manifest["species_universe"]["species_count"] == 8123
    assert manifest["species_pool_sizes"]["total_non_fish"] == 8123
    assert (artifact_dir / manifest["species_universe"]["path"]).is_file()
    # The threatened count (#26) joins IUCN status from the packet's national lookup.
    lookup = manifest["species_metadata_lookup"]
    assert lookup["source_url"] == SPECIES_LOOKUP_URL
    assert lookup["checksum"] == {"algorithm": "sha256", "value": SPECIES_LOOKUP_SHA256}
    assert (artifact_dir / lookup["path"]).read_bytes() == SPECIES_LOOKUP_CSV
    assert any(entry["path"] == lookup["path"] for entry in manifest["files"])
    assert manifest["checksum"]["algorithm"] == "sha256"
    assert len(manifest["files"]) >= 8

    reference_fingerprint = read_fingerprint(
        artifact_dir / manifest["reference_raster_path"]
    )
    for layer in strategic_layers.values():
        layer_fingerprint = read_fingerprint(artifact_dir / layer["path"])
        assert layer_fingerprint == reference_fingerprint


def test_rejects_solution_count_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release_path = tmp_path / "release-manifest.json"
    packet_path = tmp_path / "packet-manifest.json"
    release = fake_release_manifest()
    release["solutions"] = release["solutions"][:39]
    published = publish_fixture_sources(tmp_path)
    release_path.write_text(json.dumps(release), encoding="utf-8")
    ecosystem_path = published[f"{PUBLIC_BLOB_HOST}/inputs/features/ecosystems/{SIRAP_ID}_mec.tif"]
    packet_path.write_text(
        json.dumps(fake_packet_manifest(ecosystem_sha256=sha256_file(ecosystem_path))),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        builder,
        "parse_args",
        lambda: argparse.Namespace(
            sirap_id=SIRAP_ID,
            release_id=RELEASE_ID,
            artifact_dir=tmp_path / "runtime-artifacts",
            manifest_url=release_path.as_uri(),
            packet_manifest_url=packet_path.as_uri(),
            force=False,
        ),
    )

    with pytest.raises(SystemExit, match="expected 40"):
        builder.main()


def test_rejects_ecosystem_checksum_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release_path = tmp_path / "release-manifest.json"
    packet_path = tmp_path / "packet-manifest.json"
    published = publish_fixture_sources(tmp_path)
    release_path.write_text(json.dumps(fake_release_manifest()), encoding="utf-8")
    ecosystem_path = published[f"{PUBLIC_BLOB_HOST}/inputs/features/ecosystems/{SIRAP_ID}_mec.tif"]
    packet = fake_packet_manifest(ecosystem_sha256=sha256_file(ecosystem_path))
    packet["solutions"][0]["regionalInputPacket"]["layers"][builder.ECOSYSTEM_LAYER_ID][
        "sha256"
    ] = "0" * 64
    packet_path.write_text(json.dumps(packet), encoding="utf-8")

    def fake_download(url: str, target: Path, *, force: bool) -> DownloadedSource:
        source = published[url]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        return DownloadedSource(target, sha256_file(target), target.stat().st_size)

    monkeypatch.setattr(builder, "download_source", fake_download)
    monkeypatch.setattr(
        builder,
        "parse_args",
        lambda: argparse.Namespace(
            sirap_id=SIRAP_ID,
            release_id=RELEASE_ID,
            artifact_dir=tmp_path / "runtime-artifacts",
            manifest_url=release_path.as_uri(),
            packet_manifest_url=packet_path.as_uri(),
            force=False,
        ),
    )

    with pytest.raises(SystemExit, match="checksum does not match"):
        builder.main()


@pytest.mark.parametrize(
    ("binding", "message"),
    [
        (None, "metadataLookup needs url and sha256"),
        ({"url": SPECIES_LOOKUP_URL, "sha256": "0" * 64}, "lookup checksum does not match"),
    ],
)
def test_species_metadata_lookup_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    binding: dict | None,
    message: str,
) -> None:
    # Without IUCN status a kit cannot count threatened species, so the build stops.
    lookup = tmp_path / "published" / "lookup.csv"
    lookup.parent.mkdir(parents=True)
    lookup.write_bytes(SPECIES_LOOKUP_CSV)

    def fake_download(url: str, target: Path, *, force: bool) -> DownloadedSource:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(lookup.read_bytes())
        return DownloadedSource(target, sha256_file(target), target.stat().st_size)

    monkeypatch.setattr(builder, "download_source", fake_download)
    species = {"matrices": []} if binding is None else {"matrices": [], "metadataLookup": binding}

    with pytest.raises(SystemExit, match=message):
        builder.build_species_metadata_lookup_bundle(
            {"species": species},
            tmp_path / "artifact" / "sources",
            tmp_path / "artifact",
            [],
            force=False,
        )


def test_release_id_comes_from_the_catalog_release_index(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A new catalog release reaches regional custom AOIs without a hard-coded release id."""
    index_path = tmp_path / "catalog-release-index.json"
    index_path.write_text(
        json.dumps(
            {
                "batches": [
                    {"id": "national", "manifestUrl": "https://host.test/releases/catalog/manifest.json"},
                    {"id": RELEASE_ID, "manifestUrl": f"https://host.test/releases/{RELEASE_ID}/manifest.json"},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(builder, "runtime_hydration_package", lambda: pytest.fail("index should win"))

    artifact_dir = build_fixture_artifact(
        tmp_path,
        monkeypatch,
        release_id=None,
        catalog_release_index_url=str(index_path),
    )

    manifest = json.loads((artifact_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["release_id"] == RELEASE_ID
    assert manifest["source_manifest"]["release_id_source"] == f"catalog release index {index_path}"
    assert manifest["source_manifest"]["packet_manifest_source"] == "--packet-manifest-url"


def test_sirap_release_id_from_index_picks_the_regional_batch() -> None:
    index = {
        "batches": [
            {"id": "national", "manifestUrl": "https://host.test/national.json"},
            {"id": "sirap-2026-12-08-v8", "manifestUrl": "https://host.test/sirap.json"},
        ]
    }
    assert builder.sirap_release_id_from_index(index, "index.json") == "sirap-2026-12-08-v8"
    assert builder.sirap_release_id_from_index({"batches": index["batches"][:1]}, "index.json") is None
    assert builder.sirap_release_id_from_index({}, "index.json") is None


def test_sirap_release_id_from_index_refuses_two_regional_batches() -> None:
    index = {"batches": [{"id": "sirap-a"}, {"id": "sirap-b"}]}
    with pytest.raises(SystemExit, match="several SIRAP batches"):
        builder.sirap_release_id_from_index(index, "index.json")


class _FakePackage:
    def __init__(self, release_id: str | None, packet_url: str | None = None) -> None:
        self._release_id = release_id
        self._packet_url = packet_url

    def sirap_release_id(self) -> str:
        if self._release_id is None:
            raise ValueError("hydrationPackage.sirap.releaseId is required.")
        return self._release_id

    def sirap_packet_manifest_url(self, _sirap_id: str) -> str | None:
        return self._packet_url


def test_explicit_release_id_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builder, "fetch_json", lambda url: pytest.fail("index should not be read"))
    args = argparse.Namespace(release_id=" sirap-explicit ", catalog_release_index_url=None)
    assert builder.resolve_release_id(args) == ("sirap-explicit", "--release-id")


def test_release_id_defaults_to_the_environment_index(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DMT_CATALOG_RELEASE_INDEX_URL", "https://bucket.test/catalog-releases/3.8.0-stage-b/index.json")
    seen: list[str] = []

    def fake_fetch(url: str) -> dict:
        seen.append(url)
        return {"batches": [{"id": "national"}, {"id": "sirap-2026-12-08-v8"}]}

    monkeypatch.setattr(builder, "fetch_json", fake_fetch)
    release_id, source = builder.resolve_release_id(argparse.Namespace(release_id=None))
    assert release_id == "sirap-2026-12-08-v8"
    assert seen == ["https://bucket.test/catalog-releases/3.8.0-stage-b/index.json"]
    assert source.startswith("catalog release index ")


def test_release_id_falls_back_to_the_hydration_package(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builder, "fetch_json", lambda url: {"batches": [{"id": "national"}]})
    monkeypatch.setattr(builder, "runtime_hydration_package", lambda: _FakePackage("sirap-from-recipe"))
    args = argparse.Namespace(release_id=None, catalog_release_index_url="https://host.test/index.json")
    release_id, source = builder.resolve_release_id(args)
    assert release_id == "sirap-from-recipe"
    assert source.startswith("hydrationPackage of ")


def test_release_id_fails_when_nothing_names_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builder, "fetch_json", lambda url: {"batches": [{"id": "national"}]})
    monkeypatch.setattr(builder, "runtime_hydration_package", lambda: _FakePackage(None))
    args = argparse.Namespace(release_id=None, catalog_release_index_url="https://host.test/index.json")
    with pytest.raises(SystemExit, match="No SIRAP release"):
        builder.resolve_release_id(args)


def test_packet_manifest_prefers_the_release_own_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builder, "url_exists", lambda url: True)
    monkeypatch.setattr(builder, "runtime_hydration_package", lambda: pytest.fail("not needed"))
    url, source = builder.resolve_packet_manifest_url("sirap-v9", SIRAP_ID)
    assert url == f"{PUBLIC_BLOB_HOST}/releases/sirap-v9/packet-manifests/{SIRAP_ID}.json"
    assert source == "release sirap-v9"


def test_packet_manifest_falls_back_to_the_hydration_package(monkeypatch: pytest.MonkeyPatch) -> None:
    """Catalog 3.8.0 (sirap-2026-12-08-v8) reuses the v6 regional inputs and publishes no packet manifests."""
    gcs = "https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public"
    packaged = f"{gcs}/releases/sirap-2026-09-02-v6/packet-manifests-stage-b/{SIRAP_ID}.json"
    monkeypatch.setattr(builder, "url_exists", lambda url: False)
    monkeypatch.setattr(builder, "runtime_hydration_package", lambda: _FakePackage("sirap-2026-09-02-v6", packaged))
    url, source = builder.resolve_packet_manifest_url("sirap-2026-12-08-v8", SIRAP_ID)
    assert url == packaged
    assert "release sirap-2026-12-08-v8 has none" in source


def test_packet_manifest_fails_without_any_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builder, "url_exists", lambda url: False)
    monkeypatch.setattr(builder, "runtime_hydration_package", lambda: None)
    with pytest.raises(SystemExit, match="No packet manifest"):
        builder.resolve_packet_manifest_url("sirap-v9", SIRAP_ID)


def _record_download_force(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    seen: list[bool] = []
    real = builder.download_source

    def recording(url: str, target: Path, *, force: bool) -> DownloadedSource:
        seen.append(force)
        return real(url, target, force=force)

    monkeypatch.setattr(builder, "download_source", recording)
    return seen


def test_a_kit_from_another_release_downloads_every_source_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Summaries are cached by solution id, so a v6 kit rebuilt as v8 must not reuse them."""
    artifact_dir = build_fixture_artifact(tmp_path, monkeypatch)
    manifest_path = artifact_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["release_id"] = "sirap-previous-release"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    seen = _record_download_force(monkeypatch)

    builder.main()

    assert seen and all(seen)
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["release_id"] == RELEASE_ID


def test_a_kit_from_the_same_release_reuses_cached_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_fixture_artifact(tmp_path, monkeypatch)
    seen = _record_download_force(monkeypatch)

    builder.main()

    assert seen and not any(seen)


GCS_PUBLIC_HOST = "https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public"
VERCEL_PUBLIC_HOST = "https://aagibolq28slyfof.public.blob.vercel-storage.com"


def test_release_manifest_vercel_urls_move_to_the_public_data_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """The GCS public bucket copy of a SIRAP release manifest still names Vercel Blob URLs (UCS-410)."""
    document = {
        "releaseId": "sirap-2026-12-08-v8",
        "publicBlobHost": VERCEL_PUBLIC_HOST,
        "solutions": [
            {
                "id": "eje-cafetero-001",
                "displayUrl": f"{VERCEL_PUBLIC_HOST}/releases/sirap-2026-12-08-v8/solutions/sirap/A+B.tif",
                "precomputedMetricUrls": {
                    "mecNationalDenominator": f"{VERCEL_PUBLIC_HOST}/releases/sirap-2026-12-08-v8/mec/v2/national-denominator.mec.json"
                },
            }
        ],
    }
    monkeypatch.setattr(builder, "fetch_json", lambda url: document)
    monkeypatch.setenv("DMT_PUBLIC_DATA_HOST", GCS_PUBLIC_HOST)

    release = builder.fetch_release_manifest("manifest.json", "sirap-2026-12-08-v8")

    assert release.public_blob_host == GCS_PUBLIC_HOST
    assert "vercel-storage" not in json.dumps(release.solutions)
    assert release.solutions[0]["displayUrl"] == (
        f"{GCS_PUBLIC_HOST}/releases/sirap-2026-12-08-v8/solutions/sirap/A+B.tif"
    )
    assert builder.published_source_summary_url(release, "eje-cafetero-001").startswith(GCS_PUBLIC_HOST)

    monkeypatch.delenv("DMT_PUBLIC_DATA_HOST")
    assert builder.fetch_release_manifest("manifest.json", "sirap-2026-12-08-v8").solutions == document["solutions"]


def test_kit_refuses_solution_rasters_missing_on_the_public_data_host(monkeypatch: pytest.MonkeyPatch) -> None:
    solutions = [{"id": f"s{index}", "displayUrl": f"{GCS_PUBLIC_HOST}/solutions/s{index}.tif"} for index in range(3)]
    monkeypatch.setenv("DMT_PUBLIC_DATA_HOST", GCS_PUBLIC_HOST)
    monkeypatch.setattr(builder, "url_exists", lambda url: not url.endswith("s1.tif"))
    with pytest.raises(SystemExit, match="1 of 3 regional solution rasters are missing"):
        builder.require_solution_rasters_on_public_host(solutions)

    monkeypatch.setattr(builder, "url_exists", lambda url: True)
    builder.require_solution_rasters_on_public_host(solutions)

    monkeypatch.delenv("DMT_PUBLIC_DATA_HOST")
    monkeypatch.setattr(builder, "url_exists", lambda url: pytest.fail("Vercel Blob is not checked"))
    builder.require_solution_rasters_on_public_host(solutions)
