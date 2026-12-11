from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app import runtime_bootstrap
from app.artifacts import get_artifact_state
from app.config import get_settings
from app.main import app
from app.runtime_bootstrap import (
    BootstrapStatus,
    BootstrapTask,
    current_bootstrap_status,
    planned_tasks,
    run_bootstrap,
    safe_status_line,
    start_runtime_bootstrap,
    task_needed,
)
from tests.conftest import TINY_ARTIFACT_DIR, clear_artifact_env
from tests.test_health_ready import QueueAvailability


@pytest.fixture(autouse=True)
def reset_bootstrap_status():
    runtime_bootstrap._publish(BootstrapStatus(status="disabled"), status_path=None)
    yield
    runtime_bootstrap._publish(BootstrapStatus(status="disabled"), status_path=None)


def _empty_artifact_env(tmp_path: Path) -> None:
    clear_artifact_env()
    os.environ["DMT_ARTIFACT_REQUIRED"] = "true"
    os.environ["DMT_ARTIFACT_DIR"] = str(tmp_path)
    os.environ["DMT_ARTIFACT_MANIFEST"] = str(tmp_path / "manifest.json")
    os.environ["DMT_SIRAP_ARTIFACT_ROOT"] = str(tmp_path / "sirap")


def _write_all_outputs(tmp_path: Path, catalog_path: Path) -> None:
    for path in [
        catalog_path,
        tmp_path / "manifest.json",
        tmp_path / "sirap" / "eje-cafetero" / "manifest.json",
        tmp_path / "sirap" / "orinoquia" / "manifest.json",
    ]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")


def test_bootstrap_plans_every_output_and_runs_only_missing_ones(tmp_path: Path) -> None:
    _empty_artifact_env(tmp_path)
    catalog_path = tmp_path / "download-catalog.json"
    catalog_path.write_text("{}", encoding="utf-8")

    tasks = planned_tasks(get_settings(), str(catalog_path))

    assert [task.name for task in tasks] == [
        "download_catalog",
        "national_artifact",
        "sirap_eje-cafetero",
        "sirap_orinoquia",
    ]
    assert [task_needed(task) for task in tasks] == [False, True, True, True]


def test_bootstrap_skips_the_registry_when_no_catalog_path_is_set(tmp_path: Path) -> None:
    _empty_artifact_env(tmp_path)

    catalog_task = planned_tasks(get_settings(), None)[0]

    assert catalog_task.skip_reason == "DMT_DOWNLOAD_CATALOG_PATH is not set."
    assert task_needed(catalog_task) is False


def test_bootstrap_does_not_start_when_disabled(tmp_path: Path, monkeypatch) -> None:
    _empty_artifact_env(tmp_path)
    monkeypatch.delenv("DMT_AUTO_HYDRATE", raising=False)

    thread = start_runtime_bootstrap(get_settings(), str(tmp_path / "download-catalog.json"))

    assert thread is None
    assert current_bootstrap_status().status == "disabled"
    assert not (tmp_path / "bootstrap-status.json").exists()


def test_bootstrap_does_not_start_when_every_output_exists(tmp_path: Path, monkeypatch) -> None:
    _empty_artifact_env(tmp_path)
    monkeypatch.setenv("DMT_AUTO_HYDRATE", "true")
    catalog_path = tmp_path / "download-catalog.json"
    _write_all_outputs(tmp_path, catalog_path)

    thread = start_runtime_bootstrap(get_settings(), str(catalog_path))

    assert thread is None
    written = json.loads((tmp_path / "bootstrap-status.json").read_text(encoding="utf-8"))
    assert written["status"] == "not_needed"
    assert {step["status"] for step in written["steps"]} == {"already_present"}


def test_bootstrap_runs_missing_tasks_and_records_status_file(tmp_path: Path) -> None:
    catalog = tmp_path / "download-catalog.json"
    manifest = tmp_path / "manifest.json"
    tasks = [
        BootstrapTask(name="download_catalog", output=catalog, command=["catalog"]),
        BootstrapTask(name="national_artifact", output=manifest, command=["national"]),
    ]
    status_path = tmp_path / "bootstrap-status.json"
    runtime_bootstrap._publish(
        BootstrapStatus(status="running", steps=runtime_bootstrap.initial_steps(tasks)),
        status_path,
    )
    ran: list[str] = []

    def fake_runner(command, on_line):
        ran.append(command[0])
        if command[0] == "catalog":
            catalog.write_text("{}", encoding="utf-8")
            on_line("wrote catalog")
            return 0, "wrote catalog"
        on_line("[hydrate] 2/8 downloading https://host.test/ref.tif?token=secret-value")
        return 1, "Could not fetch https://host.test/ref.tif?token=secret-value"

    result = run_bootstrap(tasks, status_path, fake_runner)

    assert ran == ["catalog", "national"]
    assert result.status == "failed"
    assert [step.status for step in result.steps] == ["succeeded", "failed"]
    written_text = status_path.read_text(encoding="utf-8")
    assert "secret-value" not in written_text
    written = json.loads(written_text)
    assert written["status"] == "failed"
    assert written["error_summary"].startswith("national_artifact exit code 1:")
    assert "https://host.test/ref.tif" in written["error_summary"]
    assert written["finished_at"] is not None


def test_safe_status_line_drops_url_queries_and_trims() -> None:
    line = safe_status_line("GET https://a.test/x?X-Goog-Signature=abc&b=1 failed\nnext " + "y" * 400)

    assert "X-Goog-Signature" not in line
    assert "https://a.test/x failed next" in line
    assert len(line) == runtime_bootstrap.MAX_STATUS_LINE_CHARS


def test_ready_reports_running_bootstrap_while_artifacts_are_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _empty_artifact_env(tmp_path)
    monkeypatch.setattr(main_module, "_DETAILED_SPECIES_QUEUE", QueueAvailability())
    runtime_bootstrap._publish(
        BootstrapStatus(
            status="running",
            step="national_artifact",
            progress="[hydrate] 2/8 downloading reference raster",
            started_at="2026-11-26T18:00:00Z",
        ),
        status_path=None,
    )
    client = TestClient(app)

    response = client.get("/ready")

    assert response.status_code == 503
    bootstrap = response.json()["detail"]["bootstrap"]
    assert bootstrap["status"] == "running"
    assert bootstrap["step"] == "national_artifact"
    assert bootstrap["progress"] == "[hydrate] 2/8 downloading reference raster"
    assert bootstrap["started_at"] == "2026-11-26T18:00:00Z"


def test_warmup_recovers_when_the_manifest_appears_after_a_failed_start(tmp_path: Path) -> None:
    artifact_dir = tmp_path / "runtime-artifacts"
    artifact_dir.mkdir()
    _empty_artifact_env(artifact_dir)
    settings = get_settings()

    missing = get_artifact_state(settings)
    shutil.copytree(TINY_ARTIFACT_DIR, artifact_dir, dirs_exist_ok=True)
    recovered = get_artifact_state(settings)

    assert missing.available is False
    assert missing.message == "Artifact manifest is missing."
    assert recovered.available is True
    assert recovered.artifact_version == "tiny-area-fixture-v1"


def test_registry_from_another_release_index_is_rebuilt(tmp_path: Path, monkeypatch) -> None:
    """A persistent volume keeps last release's registry; a new image pointing at a new index refreshes it."""
    _empty_artifact_env(tmp_path)
    monkeypatch.setenv("DMT_CATALOG_RELEASE_INDEX_URL", "https://bucket.test/catalog-releases/3.8.0-stage-b/index.json")
    catalog_path = tmp_path / "download-catalog.json"
    catalog_path.write_text(
        json.dumps({"releaseIndexUrl": "https://bucket.test/catalog-releases/3.7.1-test-site-stage-b/index.json"}),
        encoding="utf-8",
    )

    catalog_task = planned_tasks(get_settings(), str(catalog_path))[0]

    assert task_needed(catalog_task) is True
    assert "3.7.1-test-site-stage-b" in catalog_task.stale_reason
    assert runtime_bootstrap.initial_steps([catalog_task])[0].status == "pending"


def test_registry_listing_the_configured_index_is_kept(tmp_path: Path, monkeypatch) -> None:
    _empty_artifact_env(tmp_path)
    configured = "https://bucket.test/catalog-releases/3.8.0-stage-b/index.json"
    monkeypatch.setenv("DMT_CATALOG_RELEASE_INDEX_URL", configured)
    catalog_path = tmp_path / "download-catalog.json"
    catalog_path.write_text(
        json.dumps({"releaseIndexUrls": ["https://blob.test/catalog-releases/3.7.1/index.json", configured]}),
        encoding="utf-8",
    )

    assert task_needed(planned_tasks(get_settings(), str(catalog_path))[0]) is False


def _write_kit(tmp_path: Path, sirap_id: str, release_id: str) -> None:
    path = tmp_path / "sirap" / sirap_id / "manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"release_id": release_id}), encoding="utf-8")


def test_sirap_kit_from_another_release_is_rebuilt(tmp_path: Path, monkeypatch) -> None:
    _empty_artifact_env(tmp_path)
    _write_kit(tmp_path, "eje-cafetero", "sirap-2026-09-02-v6")
    _write_kit(tmp_path, "orinoquia", "sirap-2026-12-08-v8")
    reads: list[str | None] = []

    def fake_indexed(index_url: str | None) -> str:
        reads.append(index_url)
        return "sirap-2026-12-08-v8"

    monkeypatch.setattr(runtime_bootstrap, "indexed_sirap_release_id", fake_indexed)

    tasks = {task.name: task for task in planned_tasks(get_settings(), None)}

    assert task_needed(tasks["sirap_eje-cafetero"]) is True
    assert "sirap-2026-09-02-v6" in tasks["sirap_eje-cafetero"].stale_reason
    assert task_needed(tasks["sirap_orinoquia"]) is False
    assert len(reads) == 1


def test_sirap_kits_are_kept_when_the_index_cannot_be_read(tmp_path: Path, monkeypatch) -> None:
    _empty_artifact_env(tmp_path)
    _write_kit(tmp_path, "eje-cafetero", "sirap-2026-09-02-v6")
    monkeypatch.setattr(runtime_bootstrap, "indexed_sirap_release_id", lambda index_url: None)

    tasks = {task.name: task for task in planned_tasks(get_settings(), None)}

    assert task_needed(tasks["sirap_eje-cafetero"]) is False


def test_placeholder_outputs_never_read_the_index(tmp_path: Path, monkeypatch) -> None:
    _empty_artifact_env(tmp_path)
    catalog_path = tmp_path / "download-catalog.json"
    _write_all_outputs(tmp_path, catalog_path)
    monkeypatch.setattr(
        runtime_bootstrap,
        "indexed_sirap_release_id",
        lambda index_url: pytest.fail("kits without a release_id need no index"),
    )

    tasks = planned_tasks(get_settings(), str(catalog_path))

    assert not any(task_needed(task) for task in tasks)


OLD_HYDRATE_MANIFEST = "https://bucket.test/manifest-stage-b/manifest.json"
NEW_HYDRATE_MANIFEST = "https://bucket.test/releases/catalog-v3-8-0-test-site-stage-b/manifest.json"


def _write_national(tmp_path: Path, source_manifest_url: str | None) -> None:
    document: dict = {"artifact_version": "colombia-custom-aoi-v1-test"}
    if source_manifest_url is not None:
        document["source_manifest"] = {"url": source_manifest_url}
    (tmp_path / "manifest.json").write_text(json.dumps(document), encoding="utf-8")


def test_national_artifact_from_another_catalog_manifest_is_rebuilt(tmp_path: Path, monkeypatch) -> None:
    """An artifact on a persistent volume keeps its old manifest's solution raster URLs, which can 404."""
    _empty_artifact_env(tmp_path)
    monkeypatch.setenv("MANIFEST_BLOB_URL", NEW_HYDRATE_MANIFEST)
    _write_national(tmp_path, OLD_HYDRATE_MANIFEST)

    task = planned_tasks(get_settings(), None)[1]

    assert task.name == "national_artifact"
    assert task_needed(task) is True
    assert "manifest-stage-b" in task.stale_reason
    assert runtime_bootstrap.initial_steps([task])[0].status == "pending"


def test_national_artifact_reason_names_the_manifest_without_the_universe_check(
    tmp_path: Path, monkeypatch
) -> None:
    _empty_artifact_env(tmp_path)
    monkeypatch.delenv("MANIFEST_BLOB_URL", raising=False)
    monkeypatch.setenv("DMT_MANIFEST_URL", NEW_HYDRATE_MANIFEST)
    _write_national(tmp_path, OLD_HYDRATE_MANIFEST)

    reason = runtime_bootstrap.national_stale_reason(tmp_path / "manifest.json")

    assert reason is not None and NEW_HYDRATE_MANIFEST in reason


def test_national_artifact_manifest_check_skips_when_nothing_to_compare(tmp_path: Path, monkeypatch) -> None:
    _empty_artifact_env(tmp_path)
    monkeypatch.delenv("MANIFEST_BLOB_URL", raising=False)
    monkeypatch.delenv("DMT_MANIFEST_URL", raising=False)
    _write_national(tmp_path, OLD_HYDRATE_MANIFEST)
    assert runtime_bootstrap.configured_hydrate_manifest_url() is None
    assert runtime_bootstrap.recorded_hydrate_manifest_url({"source_manifest": {}}) is None

    monkeypatch.setenv("MANIFEST_BLOB_URL", NEW_HYDRATE_MANIFEST)
    _write_national(tmp_path, None)
    assert "was built from" not in (runtime_bootstrap.national_stale_reason(tmp_path / "manifest.json") or "")

    _write_national(tmp_path, NEW_HYDRATE_MANIFEST)
    assert "was built from" not in (runtime_bootstrap.national_stale_reason(tmp_path / "manifest.json") or "")


GCS_PUBLIC_HOST = "https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public"
VERCEL_PUBLIC_HOST = "https://aagibolq28slyfof.public.blob.vercel-storage.com"


def _write_raster_artifact(path: Path, *, public_data_host: str | None, release_id: str | None = None) -> None:
    """A national artifact or SIRAP kit manifest with a reference raster and the image's species universe."""
    document: dict = {
        "reference_raster_path": "sources/reference.tif",
        "species_universe": _current_species_universe(),
        "source_manifest": {"url": NEW_HYDRATE_MANIFEST},
    }
    if public_data_host is not None:
        document["source_manifest"]["public_data_host"] = public_data_host
    if release_id is not None:
        document["release_id"] = release_id
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def _current_species_universe() -> dict:
    pins = runtime_bootstrap.counted_species.release_pins()
    return {"universe_sha256": pins.universe_sha256, "zero_range_sha256": pins.zero_range_sha256}


def _kit_path(tmp_path: Path, sirap_id: str) -> Path:
    return tmp_path / "sirap" / sirap_id / "manifest.json"


def test_artifacts_built_before_the_gcs_switch_are_rebuilt_once(tmp_path: Path, monkeypatch) -> None:
    """GKE keeps its artifact volume: Vercel-era outputs record no host and are rebuilt for GCS."""
    _empty_artifact_env(tmp_path)
    monkeypatch.setenv("MANIFEST_BLOB_URL", NEW_HYDRATE_MANIFEST)
    monkeypatch.setenv("DMT_PUBLIC_DATA_HOST", GCS_PUBLIC_HOST)
    monkeypatch.setattr(runtime_bootstrap, "indexed_sirap_release_id", lambda index_url: "sirap-2026-12-08-v8")
    _write_raster_artifact(tmp_path / "manifest.json", public_data_host=None)
    _write_raster_artifact(_kit_path(tmp_path, "eje-cafetero"), public_data_host=None, release_id="sirap-2026-12-08-v8")
    _write_raster_artifact(
        _kit_path(tmp_path, "orinoquia"), public_data_host=VERCEL_PUBLIC_HOST, release_id="sirap-2026-12-08-v8"
    )

    tasks = {task.name: task for task in planned_tasks(get_settings(), None)}

    assert task_needed(tasks["national_artifact"]) is True
    assert "records no public data host" in tasks["national_artifact"].stale_reason
    assert task_needed(tasks["sirap_eje-cafetero"]) is True
    assert GCS_PUBLIC_HOST in tasks["sirap_eje-cafetero"].stale_reason
    assert task_needed(tasks["sirap_orinoquia"]) is True
    assert VERCEL_PUBLIC_HOST in tasks["sirap_orinoquia"].stale_reason

    # What the rebuild writes: the configured host, so the next start keeps it.
    _write_raster_artifact(tmp_path / "manifest.json", public_data_host=GCS_PUBLIC_HOST)
    for sirap_id in ("eje-cafetero", "orinoquia"):
        _write_raster_artifact(
            _kit_path(tmp_path, sirap_id), public_data_host=f"{GCS_PUBLIC_HOST}/", release_id="sirap-2026-12-08-v8"
        )
    assert not any(task_needed(task) for task in planned_tasks(get_settings(), None))


def test_vm_artifacts_without_a_host_are_kept_on_the_vercel_default(tmp_path: Path, monkeypatch) -> None:
    """The DigitalOcean VM leaves DMT_PUBLIC_DATA_HOST unset or at Vercel Blob: nothing is rebuilt."""
    _empty_artifact_env(tmp_path)
    monkeypatch.setenv("MANIFEST_BLOB_URL", NEW_HYDRATE_MANIFEST)
    monkeypatch.setattr(runtime_bootstrap, "indexed_sirap_release_id", lambda index_url: "sirap-2026-12-08-v8")
    _write_raster_artifact(tmp_path / "manifest.json", public_data_host=None)
    _write_raster_artifact(_kit_path(tmp_path, "eje-cafetero"), public_data_host=None, release_id="sirap-2026-12-08-v8")
    _write_raster_artifact(
        _kit_path(tmp_path, "orinoquia"), public_data_host=VERCEL_PUBLIC_HOST, release_id="sirap-2026-12-08-v8"
    )

    for configured in (None, VERCEL_PUBLIC_HOST):
        if configured is None:
            monkeypatch.delenv("DMT_PUBLIC_DATA_HOST", raising=False)
        else:
            monkeypatch.setenv("DMT_PUBLIC_DATA_HOST", configured)
        assert not any(task_needed(task) for task in planned_tasks(get_settings(), None)), configured


def test_artifact_built_from_gcs_is_rebuilt_when_the_host_goes_back_to_vercel(tmp_path: Path, monkeypatch) -> None:
    _empty_artifact_env(tmp_path)
    monkeypatch.delenv("DMT_PUBLIC_DATA_HOST", raising=False)
    _write_raster_artifact(tmp_path / "manifest.json", public_data_host=GCS_PUBLIC_HOST)

    reason = runtime_bootstrap.public_data_host_stale_reason(
        json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    )

    assert reason is not None and GCS_PUBLIC_HOST in reason and VERCEL_PUBLIC_HOST in reason


def test_public_data_host_check_skips_placeholders(monkeypatch) -> None:
    monkeypatch.setenv("DMT_PUBLIC_DATA_HOST", GCS_PUBLIC_HOST)
    assert runtime_bootstrap.public_data_host_stale_reason(None) is None
    assert runtime_bootstrap.public_data_host_stale_reason({}) is None
    assert runtime_bootstrap.public_data_host_stale_reason({"release_id": "sirap-2026-12-08-v8"}) is None
