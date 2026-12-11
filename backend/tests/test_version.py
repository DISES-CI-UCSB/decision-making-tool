"""GET /version reports what a deployed backend runs, for hosts without log access."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import version as version_module
from app.artifacts import warmup_artifacts
from app.config import get_settings
from app.main import app
from tests.conftest import TINY_ARTIFACT_DIR, TINY_ARTIFACT_MANIFEST, clear_artifact_env

INDEX_URL = "https://storage.googleapis.com/bucket/catalog-releases/3.8.0-stage-b/catalog-release-index.json"


@pytest.fixture
def runtime_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_artifact_env()
    os.environ["DMT_ARTIFACT_REQUIRED"] = "true"
    os.environ["DMT_ARTIFACT_DIR"] = str(TINY_ARTIFACT_DIR)
    os.environ["DMT_ARTIFACT_MANIFEST"] = str(TINY_ARTIFACT_MANIFEST)
    os.environ["DMT_SIRAP_ARTIFACT_ROOT"] = str(tmp_path / "sirap")
    monkeypatch.setenv("DMT_DOWNLOAD_CATALOG_PATH", str(tmp_path / "download-catalog.json"))
    monkeypatch.setattr(version_module, "BUILD_TIME_FILE", tmp_path / ".build-time")
    yield tmp_path
    clear_artifact_env()


def test_version_reports_build_catalog_and_artifact_releases(
    runtime_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DMT_GIT_SHA", "53fc89ba0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("DMT_CATALOG_RELEASE_INDEX_URL", INDEX_URL + "?X-Goog-Signature=secret")
    (runtime_dir / ".build-time").write_text("2026-12-09T18:00:00Z\n", encoding="utf-8")
    (runtime_dir / "download-catalog.json").write_text(
        json.dumps(
            {
                "releaseIndexUrl": "https://blob.test/3.7.1/index.json",
                "releaseIndexUrls": ["https://blob.test/3.7.1/index.json", INDEX_URL],
                "objects": {},
            }
        ),
        encoding="utf-8",
    )
    kit = runtime_dir / "sirap" / "eje-cafetero" / "manifest.json"
    kit.parent.mkdir(parents=True)
    kit.write_text(
        json.dumps(
            {
                "release_id": "sirap-2026-12-08-v8",
                "artifact_version": "eje-cafetero-custom-aoi-20261209T000000Z",
            }
        ),
        encoding="utf-8",
    )
    warmup_artifacts(get_settings())

    response = TestClient(app).get("/version")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "git_sha": "53fc89ba0123456789abcdef0123456789abcdef",
        "build_time": "2026-12-09T18:00:00Z",
        "catalog_release_index_url": INDEX_URL,
        "download_catalog_release_index_urls": ["https://blob.test/3.7.1/index.json", INDEX_URL],
        "national_artifact_version": "tiny-area-fixture-v1",
        "national_artifact_manifest_url": None,
        "sirap_kits": {
            "eje-cafetero": {
                "release_id": "sirap-2026-12-08-v8",
                "artifact_version": "eje-cafetero-custom-aoi-20261209T000000Z",
            },
            "orinoquia": None,
        },
    }
    assert "secret" not in response.text


def test_version_defaults_when_nothing_is_built(runtime_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DMT_GIT_SHA", raising=False)
    os.environ["DMT_ARTIFACT_MANIFEST"] = str(runtime_dir / "missing-manifest.json")

    body = TestClient(app).get("/version").json()

    assert body["git_sha"] == "unknown"
    assert body["build_time"] is None
    assert body["download_catalog_release_index_urls"] == []
    assert body["national_artifact_version"] is None
    assert body["sirap_kits"] == {"eje-cafetero": None, "orinoquia": None}


def test_health_keeps_its_shape() -> None:
    clear_artifact_env()

    assert TestClient(app).get("/health").json() == {"status": "ok"}
