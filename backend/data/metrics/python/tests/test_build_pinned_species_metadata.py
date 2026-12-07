"""Tests for the pinned-species-metadata CLI's publish-target routing.

Mocks every network/cloud call -- these never touch a real GCS bucket or
Vercel Blob token, per this worktree's no-real-network-calls testing rule.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "build_pinned_species_metadata.py"


def _build_pinned_species_metadata_module():
    spec = importlib.util.spec_from_file_location(
        "build_pinned_species_metadata", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_publish_target_defaults_to_gcs():
    module = _build_pinned_species_metadata_module()
    args = module._parse_args([])
    assert args.publish_target == "gcs"


def test_publish_target_accepts_vercel_blob():
    module = _build_pinned_species_metadata_module()
    args = module._parse_args(["--publish-target", "vercel-blob"])
    assert args.publish_target == "vercel-blob"


def test_publish_target_rejects_unknown_value():
    module = _build_pinned_species_metadata_module()
    with pytest.raises(SystemExit):
        module._parse_args(["--publish-target", "s3"])


def test_upload_to_gcs_uses_configured_bucket_and_object_name(tmp_path, monkeypatch):
    module = _build_pinned_species_metadata_module()
    payload = tmp_path / "pinned-species-metadata.json"
    payload.write_text("{}", encoding="utf-8")

    calls: dict[str, object] = {}

    class FakeBlob:
        def upload_from_filename(self, path, content_type=None):
            calls["path"] = path
            calls["content_type"] = content_type

    class FakeBucket:
        def blob(self, object_name):
            calls["object_name"] = object_name
            return FakeBlob()

    class FakeClient:
        def bucket(self, bucket_name):
            calls["bucket_name"] = bucket_name
            return FakeBucket()

    monkeypatch.setattr(module, "_gcs_client", lambda: FakeClient())

    url = module.upload_to_gcs(payload, "species-pinned-metadata/v1/pinned.json", bucket_name="my-bucket")

    assert calls["bucket_name"] == "my-bucket"
    assert calls["object_name"] == "species-pinned-metadata/v1/pinned.json"
    assert calls["path"] == str(payload)
    assert url == "https://storage.googleapis.com/my-bucket/species-pinned-metadata/v1/pinned.json"


def test_upload_to_gcs_wraps_failures(tmp_path, monkeypatch):
    module = _build_pinned_species_metadata_module()
    payload = tmp_path / "pinned-species-metadata.json"
    payload.write_text("{}", encoding="utf-8")

    def _boom():
        raise RuntimeError("no credentials")

    monkeypatch.setattr(module, "_gcs_client", _boom)

    with pytest.raises(module.GcsPublishError, match="no credentials"):
        module.upload_to_gcs(payload, "x.json", bucket_name="my-bucket")


def test_main_without_publish_does_not_touch_network(tmp_path, monkeypatch):
    module = _build_pinned_species_metadata_module()

    def _fail_download(*args, **kwargs):
        raise AssertionError("should not download without being asked to publish paths")

    # The build itself still needs the species CSV; only assert the upload
    # helpers are never invoked when --publish is omitted.
    monkeypatch.setattr(
        module,
        "upload_to_gcs",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("gcs upload must not run")),
    )
    monkeypatch.setattr(
        module,
        "upload_blob",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("vercel-blob upload must not run")),
    )

    class FakeRecord:
        def __init__(self, name, bucket, iucn, threatened, endemic, range_km2):
            self.scientific_name = name
            self.bucket = bucket
            self.iucn_status = iucn
            self.threatened = threatened
            self.endemic = endemic
            self.range_km2 = range_km2
            self.filename_stem = name.lower().replace(" ", "_")

    class FakeDownload:
        path = tmp_path / "species.csv"
        sha256 = "deadbeef"

    FakeDownload.path.write_text("stub", encoding="utf-8")

    monkeypatch.setattr(module, "cached_download", lambda *a, **k: FakeDownload())
    monkeypatch.setattr(
        module,
        "load_species_records",
        lambda *a, **k: [
            FakeRecord("Panthera onca", "mammals", "NT", False, False, 100.0)
        ],
    )

    output_path = tmp_path / "pinned.json"
    exit_code = module.main(["--output", str(output_path), "--version", "test-v1"])

    assert exit_code == 0
    assert output_path.exists()
