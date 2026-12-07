"""main.py --species-calculator: sparse production default vs legacy geotiff.

The sparse default must never download or align per-species GeoTIFFs, must
fail early (before raster work) naming exactly which sparse input is missing,
and must never fall back to the GeoTIFF calculator. All fixtures are tiny and
synthetic; nothing here touches the shared cache/generated data.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import main as pipeline
import pytest
from blob_manifest import ResolvedManifest
from local_io import CachedDownload
from raster_metrics import RasterFingerprint
from species_data import SpeciesRecord
from species_pinned_metadata import build_pinned_species_metadata
from species_target_policy import SpeciesTargetPolicy

SMSP_STEMS = ("amphibians", "birds", "mammals", "plants", "reptiles")
RECORD = SpeciesRecord("Species one", "Mammalia", "VU", 1.0, "mammals", True, True)


def _fingerprint() -> RasterFingerprint:
    return RasterFingerprint(
        width=2, height=2, transform=(1.0, 0.0, 0.0, 0.0, -1.0, 2.0), crs="EPSG:9377"
    )


def _sparse_inputs(tmp_path: Path, monkeypatch, *, stems=SMSP_STEMS, pinned=True):
    smsp = tmp_path / "species-goals-calculator-a"
    smsp.mkdir()
    for stem in stems:
        (smsp / f"{stem}.smtx.gz").write_bytes(b"fixture")
    pinned_path = tmp_path / "pinned-species-metadata.json"
    if pinned:
        pinned_path.write_text(
            json.dumps(
                build_pinned_species_metadata(
                    [RECORD], version="fixture-v1", source_sha256s={"species.csv": "a" * 64}
                )
            ),
            encoding="utf-8",
        )
    monkeypatch.setenv("METRICS_SPECIES_GOALS_SMSP_DIR", str(smsp))
    monkeypatch.setenv("METRICS_PINNED_SPECIES_METADATA_PATH", str(pinned_path))
    return smsp, pinned_path


class _NetworkCalled(AssertionError):
    pass


def _install_main_fixture(monkeypatch, tmp_path: Path) -> dict:
    """Stub main()'s heavy collaborators and record what species work ran."""

    solution = {"id": "land-solution", "domain": "land", "rasterFile": "land-solution.tif"}
    manifest = ResolvedManifest(
        url="fixture://manifest",
        raw={"generatedAt": "fixture"},
        public_blob_host="https://example.test",
        layers_by_id={},
        national_solutions=[solution],
        batch_solutions=[solution],
    )
    raster_path = tmp_path / "land-solution.tif"
    raster_path.write_bytes(b"0")
    downloads = {
        "land-solution": CachedDownload(
            url="fixture://land", path=raster_path, sha256="1" * 64, bytes=1
        )
    }
    calls: dict = {"network": [], "aligned": [], "processed": [], "raster_preflight": 0}

    def no_network(*args, **_kwargs):
        calls["network"].append(args[0] if args else None)
        raise _NetworkCalled(f"network download attempted: {args[:1]}")

    def raster_preflight(*_args, **_kwargs):
        calls["raster_preflight"] += 1
        return downloads, []

    def aligned_preflight(*_args, **kwargs):
        calls["aligned"].append(kwargs)
        alignment = {
            "format": "metrics-alignment-inventory-v4",
            "domains": {
                "land": {
                    "domain": "land",
                    "alignedInputs": 0,
                    "expectedAlignedInputs": 0,
                    "targetGridSha256": "c" * 64,
                    "sha256": "d" * 64,
                }
            },
            "cacheStorage": {
                "completePairBytes": 0,
                "estimatedReleaseBytes": 0,
                "configuredMaxBytes": 1,
            },
            "sha256": "e" * 64,
        }
        return object(), alignment, []

    def process_solution(**kwargs):
        calls["processed"].append(kwargs)
        return {"solutionId": kwargs["solution"]["id"], "geographyLevels": ["national"]}

    monkeypatch.setenv("METRICS_SPECIES_EXECUTION", "independent")
    monkeypatch.setenv("METRICS_BOUNDARY_FANOUT", "legacy")
    monkeypatch.setattr(pipeline, "fetch_manifest", lambda _url: manifest)
    monkeypatch.setattr(pipeline, "_validate_required_layers", lambda *_a: [])
    monkeypatch.setattr(pipeline, "_preflight_solution_rasters", raster_preflight)
    monkeypatch.setattr(pipeline, "cached_download", no_network)
    monkeypatch.setattr(pipeline, "download_pinned", no_network)
    monkeypatch.setattr(pipeline, "_preflight_aligned_inputs", aligned_preflight)
    monkeypatch.setattr(pipeline, "_LayerMaskCache", lambda _cache: object())
    monkeypatch.setattr(pipeline, "_LayerValueCache", lambda _cache: object())
    monkeypatch.setattr(
        pipeline,
        "read_solution_raster",
        lambda _path: SimpleNamespace(fingerprint=_fingerprint()),
    )
    monkeypatch.setattr(
        pipeline,
        "_alignment_provenance_for_solution",
        lambda *_a: {"domain": "land", "targetGridSha256": "c" * 64, "sha256": "d" * 64},
    )
    monkeypatch.setattr(pipeline, "_solution_source_identity", lambda *_a, **_k: {})
    monkeypatch.setattr(
        pipeline, "build_solution_input_signature", lambda **_k: {"sha256": "1" * 64}
    )
    monkeypatch.setattr(pipeline, "_process_solution", process_solution)
    monkeypatch.setattr(
        pipeline,
        "write_publish_report",
        lambda output_dir, report: calls.setdefault("report", report),
    )
    return calls


def _run(tmp_path: Path, *extra: str) -> int:
    return pipeline.main(
        [
            "--national-only",
            "--cache-policy",
            "recompute-all",
            "--cache-dir",
            str(tmp_path / "cache"),
            "--output-dir",
            str(tmp_path / "out"),
            *extra,
        ]
    )


def test_species_calculator_defaults_to_sparse_and_rejects_unknown():
    args = pipeline._parse_args([])
    assert args.species_calculator == "sparse"
    assert args.skip_species is False
    assert pipeline._parse_args(["--species-calculator", "geotiff"]).species_calculator == "geotiff"
    with pytest.raises(SystemExit):
        pipeline._parse_args(["--species-calculator", "exact"])


def test_species_pass_skipped_matrix():
    land = {"id": "l", "domain": "land"}
    marine = {"id": "m", "domain": "marine"}
    skipped = pipeline._species_pass_skipped
    assert skipped(land, skip_species=False, species_calculator="sparse") is True
    assert skipped(land, skip_species=False, species_calculator="geotiff") is False
    assert skipped(land, skip_species=True, species_calculator="geotiff") is True
    assert skipped(marine, skip_species=False, species_calculator="sparse") is False


def test_sparse_preflight_names_missing_matrix_stems(tmp_path, monkeypatch):
    smsp, pinned = _sparse_inputs(tmp_path, monkeypatch, stems=("birds", "mammals", "plants"))
    provenance, failures = pipeline._preflight_sparse_species_inputs(
        smsp_dir=smsp, pinned_metadata_path=pinned
    )
    assert provenance is None
    assert len(failures) == 1
    assert "sparse species matrices" in failures[0]
    assert "missing=['amphibians', 'reptiles']" in failures[0]


def test_sparse_preflight_names_missing_matrix_directory(tmp_path, monkeypatch):
    _, pinned = _sparse_inputs(tmp_path, monkeypatch)
    _, failures = pipeline._preflight_sparse_species_inputs(
        smsp_dir=tmp_path / "absent", pinned_metadata_path=pinned
    )
    assert len(failures) == 1 and "does not exist" in failures[0]


def test_sparse_preflight_names_missing_and_invalid_pinned_metadata(tmp_path, monkeypatch):
    smsp, pinned = _sparse_inputs(tmp_path, monkeypatch, pinned=False)
    _, failures = pipeline._preflight_sparse_species_inputs(
        smsp_dir=smsp, pinned_metadata_path=pinned
    )
    assert len(failures) == 1
    assert "pinned species metadata is missing" in failures[0]
    assert str(pinned) in failures[0]

    pinned.write_text(json.dumps({"format": "species-pinned-metadata-v1"}), encoding="utf-8")
    _, failures = pipeline._preflight_sparse_species_inputs(
        smsp_dir=smsp, pinned_metadata_path=pinned
    )
    assert len(failures) == 1 and "failed validation" in failures[0]


def test_sparse_preflight_records_input_identities(tmp_path, monkeypatch):
    smsp, pinned = _sparse_inputs(tmp_path, monkeypatch)
    provenance, failures = pipeline._preflight_sparse_species_inputs(
        smsp_dir=smsp, pinned_metadata_path=pinned
    )
    assert failures == []
    assert provenance["speciesCalculator"] == "sparse"
    assert provenance["speciesPass"] == "deferred-to-step3-reconciliation"
    matrices = provenance["inputs"]["sparseMatrices"]
    assert [entry["name"] for entry in matrices["files"]] == [
        f"{stem}.smtx.gz" for stem in SMSP_STEMS
    ]
    assert len(matrices["listingSha256"]) == 64
    assert provenance["inputs"]["pinnedSpeciesMetadata"]["version"] == "fixture-v1"
    assert len(provenance["inputs"]["pinnedSpeciesMetadata"]["sha256"]) == 64


def test_main_sparse_missing_inputs_fail_before_raster_work(tmp_path, monkeypatch, capsys):
    _sparse_inputs(tmp_path, monkeypatch, stems=("birds",), pinned=False)
    calls = _install_main_fixture(monkeypatch, tmp_path)
    assert _run(tmp_path) == 2
    stderr = capsys.readouterr().err
    assert "sparse species preflight failed for 2 required input(s)" in stderr
    assert "no GeoTIFF fallback was attempted" in stderr
    assert "pinned species metadata is missing" in stderr
    assert calls["raster_preflight"] == 0
    assert calls["aligned"] == [] and calls["processed"] == []
    assert calls["network"] == []


def test_main_sparse_mode_never_touches_the_network_or_geotiffs(tmp_path, monkeypatch):
    """Regression: production default runs with zero network calls and no TIFFs."""

    _sparse_inputs(tmp_path, monkeypatch)
    calls = _install_main_fixture(monkeypatch, tmp_path)
    # The only raster on disk is the solution raster; no species GeoTIFF exists.
    assert [path.name for path in tmp_path.rglob("*.tif*")] == ["land-solution.tif"]

    assert _run(tmp_path) == 0
    assert calls["network"] == []
    # The GeoTIFF download/align loop is gated off.
    assert [call["skip_species"] for call in calls["aligned"]] == [True]
    (processed,) = calls["processed"]
    assert processed["skip_species"] is True  # species rows -> derivation_needed
    assert processed["species_records"] is None
    stamp = processed["species_calculator_provenance"]
    assert stamp["speciesCalculator"] == "sparse"
    assert stamp["inputs"]["pinnedSpeciesMetadata"]["version"] == "fixture-v1"
    assert calls["report"]["speciesCalculator"]["nationalGridSpeciesPass"] == (
        "deferred-to-step3-reconciliation"
    )


def test_main_geotiff_mode_still_runs_the_legacy_species_path(tmp_path, monkeypatch):
    calls = _install_main_fixture(monkeypatch, tmp_path)
    species_csv = tmp_path / "species.csv"
    species_csv.write_text("fixture", encoding="utf-8")

    def species_download(url, *_args, **_kwargs):
        calls["network"].append(url)
        return CachedDownload(url=url, path=species_csv, sha256="a" * 64, bytes=7)

    monkeypatch.setattr(pipeline, "cached_download", species_download)
    monkeypatch.setattr(pipeline, "load_species_records", lambda *_a, **_k: [RECORD])
    monkeypatch.setattr(
        pipeline,
        "resolve_species_target_policy",
        lambda *_a, **_k: SpeciesTargetPolicy("scalar", 30.0, {}, None),
    )
    # No sparse inputs exist: geotiff mode must not run the sparse preflight.
    monkeypatch.setenv("METRICS_SPECIES_GOALS_SMSP_DIR", str(tmp_path / "absent"))

    assert _run(tmp_path, "--species-calculator", "geotiff") == 0
    assert calls["network"] == [pipeline.SPECIES_CSV_URL]
    assert [call["skip_species"] for call in calls["aligned"]] == [False]
    assert calls["aligned"][0]["species_records"] == [RECORD]
    (processed,) = calls["processed"]
    assert processed["skip_species"] is False
    assert processed["species_calculator_provenance"]["speciesCalculator"] == "geotiff"
    assert processed["species_calculator_provenance"]["speciesPass"] == "inline-exact-overlap"


def test_skip_species_keeps_its_meaning_and_skips_sparse_preflight(tmp_path, monkeypatch):
    calls = _install_main_fixture(monkeypatch, tmp_path)
    monkeypatch.setenv("METRICS_SPECIES_GOALS_SMSP_DIR", str(tmp_path / "absent"))
    monkeypatch.setenv("METRICS_PINNED_SPECIES_METADATA_PATH", str(tmp_path / "absent.json"))
    assert _run(tmp_path, "--skip-species") == 0
    assert calls["network"] == []
    (processed,) = calls["processed"]
    assert processed["skip_species"] is True
    assert processed["species_calculator_provenance"]["speciesPass"] == "skipped"


def test_alignment_preflight_downloads_species_only_when_not_skipped(tmp_path, monkeypatch):
    """Exercise the real GeoTIFF loop gate inside _preflight_aligned_inputs."""

    downloads: list[str] = []

    def no_network(url, *_args, **_kwargs):
        downloads.append(url)
        raise pipeline.DownloadError(f"offline fixture: {url}")

    monkeypatch.setattr(pipeline, "cached_download", no_network)
    monkeypatch.setattr(pipeline, "computable_metrics", lambda: ())
    monkeypatch.setattr(pipeline, "layer_policy_registry", lambda: {})
    monkeypatch.setattr(
        pipeline, "read_solution_raster", lambda _path: SimpleNamespace(fingerprint=_fingerprint())
    )
    raster = tmp_path / "s.tif"
    raster.write_bytes(b"0")
    solution = {"id": "s", "domain": "land"}
    solution_downloads = {"s": CachedDownload(url="fixture://s", path=raster, sha256="1" * 64, bytes=1)}
    manifest = SimpleNamespace(layers_by_id={})

    _, inventory, failures = pipeline._preflight_aligned_inputs(
        [solution],
        solution_downloads,
        manifest,
        cache_dir=tmp_path / "cache",
        force_download=False,
        species_records=[RECORD],
        skip_species=True,
    )
    assert downloads == [] and failures == []
    assert "speciesInventory" not in inventory["domains"]["land"]

    _, _, failures = pipeline._preflight_aligned_inputs(
        [solution],
        solution_downloads,
        manifest,
        cache_dir=tmp_path / "cache",
        force_download=False,
        species_records=[RECORD],
        skip_species=False,
    )
    assert downloads == [RECORD.blob_url]
    assert len(failures) == 1 and "offline fixture" in failures[0]
