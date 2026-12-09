"""UCS-410: custom-AOI species numbers count the 8,123 summary-CSV species, never the ~8,300 pool.

% of National Species Total (#28) divides by the pinned species universe minus its zero-range
species, and every present count (#21-#28) counts only species in that set, for national and
SIRAP custom AOIs alike. Without the list the species metrics fail closed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import artifacts as artifacts_module
from app import counted_species
from app import runtime_bootstrap
from app.artifacts import get_artifact_state, reload_runtime_artifact, warmup_artifacts
from app.config import SIRAP_ARTIFACT_KIND, get_settings
from app.main import app
from app.runtime_bootstrap import BootstrapStatus, BootstrapStep, planned_tasks, task_needed
from scripts.build_runtime_artifact import package_counted_species, sha256_file
from sparse.species_bitset import build_species_bitset
from tests.conftest import clear_artifact_env
from tests.test_raster_polygon_metrics import POLYGON_LEFT_COLUMN, write_species_matrix, write_tif

SPECIES_METRICS = [
    "species_richness_mammals",
    "species_richness_birds",
    "species_richness_amphibians",
    "species_richness_reptiles",
    "species_richness_plants",
    "threatened_species_count",
    "endemic_species_count",
    "species_pct_of_national",
]
CLASS_GROUPS = ("mammals", "birds", "amphibians", "reptiles", "plants")
CATALOG_POOL_TOTAL = 8300
COUNTED_TOTAL = 8123

# Cells 0 and 2 are the left column POLYGON_LEFT_COLUMN covers; 1 and 3 are outside it.
# "Pteronotus davyi" and "Megaceryle alcyon" are pinned zero-range species; the two
# "catalogi" names stand for GeoTIFF/catalog species no summary CSV lists.
FIXTURE_MATRICES = {
    "mammals": [
        ("Alouatta palliata", "VU", "Mammalia", [0]),
        ("Pteronotus davyi", "LC", "Mammalia", [0]),
        ("Mammalia catalogi", "EN", "Mammalia", [2]),
        ("Alouatta seniculus", "LC", "Mammalia", [3]),
    ],
    "birds": [
        ("Aburria aburri", "LC", "Aves", [2]),
        ("Megaceryle alcyon", "LC", "Aves", [0]),
    ],
    "amphibians": [("Adenomera andreae", "LC", "Amphibia", [1])],
    "reptiles": [("Alopoglossus angulatus", "LC", "Squamata", [0])],
    "plants": [
        ("Abarema adenophora", "LC", "Magnoliopsida", [0, 2]),
        ("Planta catalogi", "LC", "Magnoliopsida", [2]),
    ],
    "threatened": [
        ("Alouatta palliata", "VU", "Mammalia", [0]),
        ("Mammalia catalogi", "EN", "Mammalia", [2]),
    ],
    "endemic": [
        ("Abarema adenophora", "LC", "Magnoliopsida", [0]),
        ("Planta catalogi", "LC", "Magnoliopsida", [2]),
    ],
}
# Only universe species with a range count: Alouatta palliata, Aburria aburri,
# Alopoglossus angulatus, Abarema adenophora.
EXPECTED_COUNTS = {
    "species_richness_mammals": 1,
    "species_richness_birds": 1,
    "species_richness_amphibians": 0,
    "species_richness_reptiles": 1,
    "species_richness_plants": 1,
    "threatened_species_count": 1,
    "endemic_species_count": 1,
}


def write_species_artifact(
    artifact_dir: Path,
    *,
    sirap_id: str | None = None,
    with_universe: bool = True,
    with_bitset: bool = False,
    regional_matrices: bool = False,
    with_iucn_lookup: bool = False,
) -> Path:
    """A raster artifact on disk whose species_pool_sizes still says 8,300, as a pre-fix build did.

    ``regional_matrices`` writes what a real SIRAP kit holds: the five class matrices with
    names and classes only (no IUCN status, no threatened or endemic matrix) and their bitset.
    ``with_iucn_lookup`` packages the packet's national species lookup next to them.
    """
    artifact_dir.mkdir(parents=True, exist_ok=True)
    reference = write_tif(
        artifact_dir / "reference.tif",
        np.array([[1, 1], [1, 1]], dtype=np.uint8),
        nodata=0,
    )
    recharge = write_tif(
        artifact_dir / "recharge.tif",
        np.array([[1, 0], [1, 0]], dtype=np.uint8),
        nodata=255,
    )
    files: list[dict] = []
    species_matrices = []
    for group, entries in FIXTURE_MATRICES.items():
        if regional_matrices:
            if group not in CLASS_GROUPS:
                continue
            entries = [(name, "", csv_class, cells) for name, _iucn, csv_class, cells in entries]
        path = write_species_matrix(artifact_dir / f"species_{group}.smtx.gz", entries)
        species_matrices.append(
            {
                "group": group,
                "path": path.name,
                "checksum": {"algorithm": "sha256", "value": sha256_file(path)},
            }
        )
    manifest: dict = {
        "artifact_version": f"{sirap_id or 'national'}-species-universe-fixture",
        "artifact_kind": SIRAP_ARTIFACT_KIND if sirap_id else "colombia-raster-custom-aoi/v1",
        "schema_version": "metrics-artifact-manifest/v1",
        "created_at": "2026-12-09T00:00:00Z",
        "checksum": {"algorithm": "sha256", "value": "fixture"},
        "source_manifest": {"purpose": "UCS-410 species universe fixture"},
        "reference_raster_path": reference.name,
        "reference_raster_checksum": {"algorithm": "sha256", "value": sha256_file(reference)},
        "raster_layers": [
            {
                "layer_id": "recarga_agua",
                "path": recharge.name,
                "kind": "binary",
                "rendering": {"valueType": "binary", "selectedValue": 1},
                "metric_ids": ["water_regulation_area"],
                "checksum": {"algorithm": "sha256", "value": sha256_file(recharge)},
            }
        ],
        "species_matrices": species_matrices,
        "species_pool_sizes": {"total_non_fish": CATALOG_POOL_TOTAL},
    }
    if with_iucn_lookup:
        lookup = artifact_dir / "species-lookup.csv"
        rows = ["scientific_name,class,iucn_status,range_km2"]
        rows += [
            f"{name},{csv_class},{iucn},1.0"
            for group in CLASS_GROUPS
            for name, iucn, csv_class, _cells in FIXTURE_MATRICES[group]
        ]
        lookup.write_text("\n".join(rows) + "\n", encoding="utf-8")
        manifest["species_metadata_lookup"] = {
            "path": lookup.name,
            "checksum": {"algorithm": "sha256", "value": sha256_file(lookup)},
        }
    if with_bitset or regional_matrices:
        # The production query path: one cell-major bitset of the five class groups.
        data_path = artifact_dir / "species.cells.bits"
        metadata_path = artifact_dir / "species.cells.json"
        build_species_bitset(
            {group: artifact_dir / f"species_{group}.smtx.gz" for group in CLASS_GROUPS},
            data_path,
            metadata_path,
        )
        manifest["species_bitset"] = {
            key: {"path": path.name, "checksum": {"algorithm": "sha256", "value": sha256_file(path)}}
            for key, path in {"data": data_path, "metadata": metadata_path}.items()
        }
    if sirap_id is not None:
        manifest["sirap_id"] = sirap_id
        manifest["release_id"] = "sirap-2026-12-08-v8"
    if with_universe:
        manifest["species_universe"], manifest["species_pool_sizes"] = package_counted_species(
            artifact_dir, files
        )
    manifest_path = artifact_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


def _use_artifacts(tmp_path: Path) -> None:
    clear_artifact_env()
    os.environ["DMT_ARTIFACT_REQUIRED"] = "false"
    os.environ["DMT_ARTIFACT_DIR"] = str(tmp_path / "national")
    os.environ["DMT_ARTIFACT_MANIFEST"] = str(tmp_path / "national" / "manifest.json")
    os.environ["DMT_SIRAP_ARTIFACT_ROOT"] = str(tmp_path / "sirap")


@pytest.fixture
def client(tmp_path: Path):
    _use_artifacts(tmp_path)
    yield TestClient(app)
    clear_artifact_env()


def _post_species_metrics(client: TestClient, solution_id: str | None = None) -> dict:
    body: dict = {"geometry": POLYGON_LEFT_COLUMN, "metrics": SPECIES_METRICS}
    if solution_id is not None:
        body["solution_id"] = solution_id
    response = client.post("/metrics/custom-polygon", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_counted_universe_is_the_summary_csv_universe_minus_zero_range_species() -> None:
    document = counted_species.build_counted_species_document()
    names = {entry["scientificName"] for entry in document["species"]}

    assert document["speciesCount"] == COUNTED_TOTAL
    assert len(names) == COUNTED_TOTAL
    assert sum(document["byGroup"].values()) == COUNTED_TOTAL
    assert "Megaceryle alcyon" not in names
    assert "Pteronotus davyi" not in names
    assert "Alouatta palliata" in names
    assert counted_species.species_pool_sizes(document)["total_non_fish"] == COUNTED_TOTAL


def test_altered_pinned_universe_fails_closed(tmp_path: Path) -> None:
    contract = json.loads(counted_species.RELEASE_CONTRACT_PATH.read_text(encoding="utf-8"))
    contract["speciesZeroRange"]["sha256"] = "0" * 64
    layer_manifest = tmp_path / "layer-manifest"
    layer_manifest.mkdir()
    (tmp_path / contract["speciesUniverse"]["path"]).parent.mkdir(parents=True, exist_ok=True)
    for key in ("speciesUniverse", "speciesZeroRange"):
        source = counted_species.BACKEND_ROOT / contract[key]["path"]
        (tmp_path / contract[key]["path"]).write_bytes(source.read_bytes())
    contract_path = layer_manifest / "release-contract.json"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    with pytest.raises(counted_species.SpeciesUniverseUnavailable, match="SHA-256"):
        counted_species.build_counted_species_document(contract_path)


def test_national_custom_aoi_divides_by_8123_and_counts_only_universe_species(
    tmp_path: Path, client: TestClient
) -> None:
    write_species_artifact(tmp_path / "national")

    payload = _post_species_metrics(client)

    metrics = payload["metrics"]
    for metric_id, expected in EXPECTED_COUNTS.items():
        assert metrics[metric_id] == expected, metric_id
    # 4 present universe species of 8,123, not 7 present species of the 8,300 pool.
    assert metrics["species_pct_of_national"] == pytest.approx(4 / COUNTED_TOTAL * 100)
    assert payload["metadata"]["metric_coverage"]["unavailable"] == []
    assert payload["metadata"]["artifact"]["species_universe"]["species_count"] == COUNTED_TOTAL


def test_bitset_custom_aoi_counts_only_universe_species(tmp_path: Path, client: TestClient) -> None:
    write_species_artifact(tmp_path / "national", with_bitset=True)

    payload = _post_species_metrics(client)

    metrics = payload["metrics"]
    for metric_id in CLASS_GROUPS:
        richness = f"species_richness_{metric_id}"
        assert metrics[richness] == EXPECTED_COUNTS[richness], richness
    # Threatened comes from IUCN flags in the bitset: Alouatta palliata (VU) counts,
    # Mammalia catalogi (EN) is outside the universe.
    assert metrics["threatened_species_count"] == 1
    assert metrics["species_pct_of_national"] == pytest.approx(4 / COUNTED_TOTAL * 100)
    # Six of the fixture's universe species have ranges in the bitset.
    assert payload["metadata"]["artifact"]["species_universe"]["indexed_species_count"] == 6


def test_sirap_custom_aoi_divides_by_colombias_8123(tmp_path: Path, client: TestClient) -> None:
    write_species_artifact(tmp_path / "sirap" / "eje-cafetero", sirap_id="eje-cafetero")

    payload = _post_species_metrics(client, solution_id="eje-cafetero-001")

    assert payload["metadata"]["metric_coverage"]["unavailable"] == []
    metrics = payload["metrics"]
    for metric_id, expected in EXPECTED_COUNTS.items():
        assert metrics[metric_id] == expected, metric_id
    assert metrics["species_pct_of_national"] == pytest.approx(4 / COUNTED_TOTAL * 100)


def test_sirap_kit_counts_threatened_species_from_the_packet_iucn_lookup(
    tmp_path: Path, client: TestClient
) -> None:
    # Real regional matrices carry no IUCN status and the packet binds no threatened matrix,
    # so #26 was 0 for every SIRAP custom AOI. The status comes from the packaged lookup.
    write_species_artifact(
        tmp_path / "sirap" / "eje-cafetero",
        sirap_id="eje-cafetero",
        regional_matrices=True,
        with_iucn_lookup=True,
    )

    payload = _post_species_metrics(client, solution_id="eje-cafetero-001")

    metrics = payload["metrics"]
    # Alouatta palliata (VU) counts; Mammalia catalogi (EN) is outside the universe.
    assert metrics["threatened_species_count"] == 1
    for group in CLASS_GROUPS:
        richness = f"species_richness_{group}"
        assert metrics[richness] == EXPECTED_COUNTS[richness], richness
    assert metrics["species_pct_of_national"] == pytest.approx(4 / COUNTED_TOTAL * 100)
    assert payload["metadata"]["metric_coverage"]["unavailable"] == []


def test_sirap_kit_without_iucn_status_reports_threatened_unavailable_not_zero(
    tmp_path: Path, client: TestClient
) -> None:
    write_species_artifact(
        tmp_path / "sirap" / "eje-cafetero", sirap_id="eje-cafetero", regional_matrices=True
    )

    payload = _post_species_metrics(client, solution_id="eje-cafetero-001")

    assert payload["metrics"]["threatened_species_count"] is None
    assert payload["metrics"]["species_richness_mammals"] == EXPECTED_COUNTS["species_richness_mammals"]
    unavailable = {
        entry["metric_id"]: entry["reason"]
        for entry in payload["metadata"]["metric_coverage"]["unavailable"]
    }
    assert set(unavailable) == {"threatened_species_count"}


def test_sirap_kit_species_carry_the_lookup_iucn_status(tmp_path: Path, client: TestClient) -> None:
    # Species lists (area profile, detailed coverage) read the same index entries.
    write_species_artifact(
        tmp_path / "sirap" / "eje-cafetero",
        sirap_id="eje-cafetero",
        regional_matrices=True,
        with_iucn_lookup=True,
    )

    artifact = artifacts_module.get_runtime_artifact_for_solution(get_settings(), "eje-cafetero-001")

    statuses = {
        entry.scientific_name: entry.iucn_status
        for entry in artifact.species_index.metadata_document.species
    }
    assert statuses["Alouatta palliata"] == "VU"
    assert statuses["Mammalia catalogi"] == "EN"
    assert statuses["Aburria aburri"] == "LC"
    assert artifact.species_index.entry_count("threatened") == 2


@pytest.mark.parametrize("sirap_id", [None, "eje-cafetero"])
def test_artifact_without_the_universe_fails_closed_instead_of_using_8300(
    tmp_path: Path, client: TestClient, sirap_id: str | None
) -> None:
    artifact_dir = tmp_path / "sirap" / sirap_id if sirap_id else tmp_path / "national"
    write_species_artifact(artifact_dir, sirap_id=sirap_id, with_universe=False)

    payload = _post_species_metrics(client, solution_id="eje-cafetero-001" if sirap_id else None)

    assert payload["metrics"] == {metric_id: None for metric_id in SPECIES_METRICS}
    assert payload["metadata"]["metric_coverage"]["unavailable"] == [
        {"metric_id": metric_id, "reason": "species_universe_unavailable"}
        for metric_id in SPECIES_METRICS
    ]


def test_ready_explains_why_the_universe_is_unavailable(tmp_path: Path, client: TestClient) -> None:
    write_species_artifact(tmp_path / "national", with_universe=False)

    state = get_artifact_state(get_settings())

    assert state.available is True
    assert state.metadata["species_universe"] == {
        "status": "unavailable",
        "reason": "species_universe_not_packaged",
    }


def test_universe_from_other_pins_is_stale(tmp_path: Path, client: TestClient) -> None:
    manifest_path = write_species_artifact(tmp_path / "national")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["species_universe"]["universe_sha256"] = "1" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    state = get_artifact_state(get_settings())
    payload = _post_species_metrics(client)

    assert state.metadata["species_universe"]["reason"] == "species_universe_stale"
    assert payload["metrics"]["species_pct_of_national"] is None


def test_altered_universe_file_fails_closed(tmp_path: Path, client: TestClient) -> None:
    manifest_path = write_species_artifact(tmp_path / "national")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    universe_path = tmp_path / "national" / manifest["species_universe"]["path"]
    universe_path.write_text(
        universe_path.read_text(encoding="utf-8").replace("Planta", "Plantb"), encoding="utf-8"
    )
    with universe_path.open("a", encoding="utf-8") as handle:
        handle.write(" ")

    state = get_artifact_state(get_settings())
    payload = _post_species_metrics(client)

    assert state.metadata["species_universe"]["reason"] == "species_universe_checksum_mismatch"
    assert payload["metrics"]["species_richness_mammals"] is None


def test_bootstrap_rebuilds_a_national_artifact_without_the_universe(tmp_path: Path) -> None:
    _use_artifacts(tmp_path)
    write_species_artifact(tmp_path / "national", with_universe=False)

    task = planned_tasks(get_settings(), None)[1]

    assert task.name == "national_artifact"
    assert task_needed(task) is True
    assert "records no species universe" in task.stale_reason
    assert runtime_bootstrap.initial_steps([task])[0].status == "pending"


def test_bootstrap_keeps_a_national_artifact_with_the_pinned_universe(tmp_path: Path) -> None:
    _use_artifacts(tmp_path)
    write_species_artifact(tmp_path / "national")

    assert task_needed(planned_tasks(get_settings(), None)[1]) is False


def test_bootstrap_rebuilds_artifacts_built_from_another_universe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_artifacts(tmp_path)
    for manifest_path in (
        write_species_artifact(tmp_path / "national"),
        write_species_artifact(tmp_path / "sirap" / "eje-cafetero", sirap_id="eje-cafetero"),
    ):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["species_universe"]["zero_range_sha256"] = "2" * 64
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    # Same catalog release: only the species universe differs.
    monkeypatch.setattr(runtime_bootstrap, "indexed_sirap_release_id", lambda url: "sirap-2026-12-08-v8")

    tasks = {task.name: task for task in planned_tasks(get_settings(), None)}

    assert task_needed(tasks["national_artifact"]) is True
    assert "zero-range 222222222222" in tasks["national_artifact"].stale_reason
    assert task_needed(tasks["sirap_eje-cafetero"]) is True
    assert tasks["sirap_eje-cafetero"].stale_reason.startswith("kit was built from species universe")


@pytest.mark.parametrize("with_iucn_lookup", [False, True])
def test_bootstrap_rebuilds_a_sirap_kit_without_the_iucn_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_iucn_lookup: bool
) -> None:
    _use_artifacts(tmp_path)
    write_species_artifact(
        tmp_path / "sirap" / "eje-cafetero",
        sirap_id="eje-cafetero",
        regional_matrices=True,
        with_iucn_lookup=with_iucn_lookup,
    )
    monkeypatch.setattr(runtime_bootstrap, "indexed_sirap_release_id", lambda url: "sirap-2026-12-08-v8")

    task = {task.name: task for task in planned_tasks(get_settings(), None)}["sirap_eje-cafetero"]

    assert task_needed(task) is not with_iucn_lookup
    if not with_iucn_lookup:
        assert "records no species metadata lookup" in task.stale_reason


def test_rebuilt_national_artifact_is_served_without_a_restart(tmp_path: Path) -> None:
    _use_artifacts(tmp_path)
    settings = get_settings()
    write_species_artifact(tmp_path / "national", with_universe=False)
    before = warmup_artifacts(settings)
    assert before.metadata["species_universe"]["status"] == "unavailable"

    write_species_artifact(tmp_path / "national")
    # A loaded artifact stays until restart, so plain warmup keeps the old one...
    assert warmup_artifacts(settings).metadata["species_universe"]["status"] == "unavailable"
    # ...and bootstrap reloads it after rebuilding it.
    after = reload_runtime_artifact(settings)

    assert after.metadata["species_universe"]["species_count"] == COUNTED_TOTAL
    assert artifacts_module.get_runtime_artifact(settings).species_universe is not None
    clear_artifact_env()


@pytest.mark.parametrize(("national_status", "reloaded"), [("succeeded", True), ("already_present", False)])
def test_bootstrap_reloads_the_national_artifact_only_after_rebuilding_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, national_status: str, reloaded: bool
) -> None:
    _use_artifacts(tmp_path)
    calls: list[str] = []

    def fake_run_bootstrap(tasks, status_path):
        status = BootstrapStatus(
            status="succeeded",
            steps=[BootstrapStep(name="national_artifact", status=national_status)],
        )
        runtime_bootstrap._publish(status, status_path=None)
        return status

    monkeypatch.setattr(runtime_bootstrap, "run_bootstrap", fake_run_bootstrap)
    monkeypatch.setattr(runtime_bootstrap, "reload_runtime_artifact", lambda settings: calls.append("reload"))
    monkeypatch.setattr(runtime_bootstrap, "warmup_artifacts", lambda settings: calls.append("warmup"))

    runtime_bootstrap._bootstrap_then_warm(get_settings(), [], None)

    assert calls == (["reload"] if reloaded else ["warmup"])
    runtime_bootstrap._publish(BootstrapStatus(status="disabled"), status_path=None)


def test_iucn_lookup_joins_formatting_variants_and_fails_closed_on_ambiguity(tmp_path: Path) -> None:
    from app.species_index import SpeciesIndexLoadError, load_species_iucn_lookup

    lookup = tmp_path / "lookup.csv"
    lookup.write_text(
        "scientific_name,class,iucn_status\n"
        "Alouatta_palliata,Mammalia,VU\n"
        "Piscis fixturus,Actinopteri,EN\n",
        encoding="utf-8",
    )
    assert load_species_iucn_lookup(lookup) == {"alouatta palliata": "VU"}

    lookup.write_text(
        "scientific_name,class,iucn_status\nAlouatta palliata,Mammalia,VU\nalouatta  palliata,Mammalia,LC\n",
        encoding="utf-8",
    )
    with pytest.raises(SpeciesIndexLoadError, match="ambiguous"):
        load_species_iucn_lookup(lookup)
