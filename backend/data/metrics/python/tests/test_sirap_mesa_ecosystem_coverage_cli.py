"""SIRAP Mesa ecosystem-coverage scripts take their release id and inputs as flags."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

PYTHON_ROOT = Path(__file__).resolve().parents[1]
V7 = "sirap-2026-09-09-v7-endemic"
V8 = "sirap-2026-12-08-v8"


def _load_script(relative_path: str, module_name: str, monkeypatch: pytest.MonkeyPatch):
    spec = importlib.util.spec_from_file_location(module_name, PYTHON_ROOT / relative_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, module_name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch):
    return _load_script(
        "scripts/run_sirap_mesa_ecosystem_coverage.py", "run_sirap_mesa_cli", monkeypatch
    )


@pytest.fixture
def publisher(monkeypatch: pytest.MonkeyPatch):
    return _load_script(
        "scripts/publish_sirap_mesa_ecosystem_coverage.py", "publish_sirap_mesa_cli", monkeypatch
    )


def test_runner_defaults_are_unchanged(runner):
    args = runner.parse_args([])

    assert args.release_id == V7
    assert args.manifest_url is None
    assert runner.release_manifest_url(args.release_id) == runner.MANIFEST_URL
    assert args.packet_sources_root == runner.REPO / "runtime-artifacts/sirap"
    assert args.boundary_cache_dir == runner.REPO / "data/metrics/cache/tier1"
    assert runner.RELEASE_ID == V7
    assert runner.LOCAL_TIF_DIRS == runner.DEFAULT_LOCAL_TIF_DIRS


def test_runner_stamps_the_configured_release_id(runner, tmp_path: Path):
    runner.configure_inputs(release_id=V8)
    spec = runner.SolutionSpec(
        solution_id="eje-cafetero-001",
        sirap_id="eje-cafetero",
        raster_file="eje.tif",
        display_url="",
    )

    status = runner.empty_status([spec])
    path = runner.write_compact(
        output_root=tmp_path,
        solution_id="eje-cafetero-001",
        level="siraps",
        features=[],
        geographies=[],
        rows=[],
    )

    assert status["releaseId"] == V8
    assert json.loads(path.read_text(encoding="utf-8"))["releaseId"] == V8
    assert len(status["entries"]) == len(runner.GEOGRAPHY_LEVELS)


def test_runner_reads_inputs_from_the_configured_paths(runner, tmp_path: Path):
    tif_dir = tmp_path / "solutions"
    tif_dir.mkdir()
    (tif_dir / "eje.tif").write_bytes(b"pinned")
    sources = tmp_path / "packets"
    raster = sources / "eje-cafetero" / "sources" / "ecosistemas_IAVH_2024.tif"
    raster.parent.mkdir(parents=True)
    raster.write_bytes(b"ecosystems")
    catalog = tmp_path / "catalog.csv"
    catalog.write_text("id,name\n", encoding="utf-8")

    runner.configure_inputs(
        release_id=V8,
        local_tif_dirs=runner.parse_local_tif_dirs([f"eje-cafetero={tif_dir}"]),
        packet_sources_root=sources,
        mesa_catalog=catalog,
    )
    spec = runner.SolutionSpec("eje-cafetero-001", "eje-cafetero", "eje.tif", "")

    assert runner.resolve_tif(spec, tmp_path / "out") == tif_dir / "eje.tif"
    assert runner.packet_ecosystem_raster("eje-cafetero") == raster
    assert runner.packet_catalog("eje-cafetero") == catalog
    assert runner.LOCAL_TIF_DIRS == {"eje-cafetero": tif_dir}


def test_runner_rejects_a_bad_local_tif_dir_or_template(runner, tmp_path: Path):
    with pytest.raises(SystemExit, match="SIRAP_ID=DIR"):
        runner.parse_local_tif_dirs(["eje-cafetero"])

    template = tmp_path / "national_summary.csv"
    template.write_text("feature,feature_type\nOne,ecosystem\n", encoding="utf-8")
    runner.configure_inputs(national_template=template)
    with pytest.raises(SystemExit, match="expected 417"):
        runner.find_national_template()

    runner.configure_inputs(national_template=tmp_path / "missing.csv")
    with pytest.raises(SystemExit, match="Missing national template"):
        runner.find_national_template()


def test_publisher_defaults_are_unchanged(publisher):
    args = publisher.parse_args(["--dry-run"])

    assert args.release_id == V7
    assert publisher.MANIFEST_BLOB_PATH == f"releases/{V7}/manifest.json"


def test_publisher_targets_the_configured_release(publisher):
    publisher.configure_release(V8)

    assert publisher.MANIFEST_URL.endswith(f"/releases/{V8}/manifest.json")
    assert publisher.compact_blob_path("eje-cafetero-001", "siraps") == (
        f"releases/{V8}/mesa-ecosystem-coverage/compact/v1/"
        "eje-cafetero-001/siraps.mesa-ecosystem-coverage.compact.json"
    )


def test_publisher_refuses_shards_stamped_for_another_release(publisher, tmp_path: Path):
    shard = tmp_path / "publish" / "eje-cafetero-001" / "siraps.mesa-ecosystem-coverage.compact.json"
    shard.parent.mkdir(parents=True)
    shard.write_text(json.dumps({"releaseId": V7}), encoding="utf-8")

    assert len(publisher.discover_shards(tmp_path)) == 1
    publisher.configure_release(V8)
    with pytest.raises(SystemExit, match="not stamped releaseId"):
        publisher.discover_shards(tmp_path)
