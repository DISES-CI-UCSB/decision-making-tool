"""Private Layer Bucket reads go through a signed URL; public reads stay unsigned (UCS-410)."""

from __future__ import annotations

import io
import json
import logging
import urllib.error
from pathlib import Path

import pytest

from app import private_bucket_fetch
from app.private_bucket_fetch import PrivateFetchError, open_url, private_object_name, private_object_readable
from app.solution_registry import SolutionRegistryError, build_solution_registry
from scripts import build_runtime_artifact
from scripts import build_sirap_runtime_artifact as sirap_builder
from tests.test_solution_registry import _fingerprint, _write_solution

PRIVATE = "https://storage.googleapis.com/pnn-priorizando-la-naturaleza"
PUBLIC = "https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public"
RASTER_KEY = "releases/sirap-2026-12-08-v8/solutions/sirap/Estr17+Cong17+Sab17+RUNAP_IHEH2022.tif"
SECRET_QUERY = "X-Goog-Signature=deadbeefsecret"


class _Response(io.BytesIO):
    status = 200
    headers: dict[str, str] = {}

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class FakeSigner:
    def __init__(self) -> None:
        self.signed: list[str] = []

    def sign(self, object_name: str, ttl_seconds: int, now: float) -> tuple[str, float]:
        self.signed.append(object_name)
        return f"{PRIVATE}/{object_name}?{SECRET_QUERY}", now + ttl_seconds


@pytest.fixture
def signer(monkeypatch: pytest.MonkeyPatch) -> FakeSigner:
    fake = FakeSigner()
    monkeypatch.delenv("DMT_GCS_BUCKET", raising=False)
    monkeypatch.setattr(private_bucket_fetch, "configured_signer", lambda: fake)
    return fake


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, str]]]:
    seen: list[tuple[str, dict[str, str]]] = []

    def urlopen(request, timeout):  # noqa: ANN001
        seen.append((request.full_url, dict(request.header_items())))
        return _Response(b"payload")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return seen


def test_only_private_bucket_urls_name_an_object(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DMT_GCS_BUCKET", raising=False)
    assert private_object_name(f"{PRIVATE}/{RASTER_KEY}") == RASTER_KEY
    assert private_object_name(f"{PRIVATE}/a%20b/c.tif") == "a b/c.tif"
    assert private_object_name(f"{PUBLIC}/{RASTER_KEY}") is None
    assert private_object_name("https://aagibolq28slyfof.public.blob.vercel-storage.com/x.tif") is None
    assert private_object_name(f"http://storage.googleapis.com/pnn-priorizando-la-naturaleza/x.tif") is None
    assert private_object_name(f"{PRIVATE}/x.tif?alt=media") is None
    monkeypatch.setenv("DMT_GCS_BUCKET", "other-bucket")
    assert private_object_name(f"{PRIVATE}/{RASTER_KEY}") is None


def test_private_url_is_signed_and_public_url_is_not(signer: FakeSigner, requests) -> None:  # noqa: ANN001
    with open_url(f"{PRIVATE}/{RASTER_KEY}", timeout=5, headers={"User-Agent": "t"}) as response:
        assert response.read() == b"payload"
    with open_url(f"{PUBLIC}/{RASTER_KEY}", timeout=5) as response:
        assert response.read() == b"payload"

    assert signer.signed == [RASTER_KEY]
    assert requests[0][0] == f"{PRIVATE}/{RASTER_KEY}?{SECRET_QUERY}"
    assert requests[1][0] == f"{PUBLIC}/{RASTER_KEY}"


def test_failed_private_read_never_names_the_signed_url(signer: FakeSigner, monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(request, timeout):  # noqa: ANN001
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    with pytest.raises(PrivateFetchError) as raised:
        open_url(f"{PRIVATE}/{RASTER_KEY}", timeout=5)

    assert str(raised.value) == f"HTTP 403 reading {PRIVATE}/{RASTER_KEY}"
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
    assert private_object_readable(f"{PRIVATE}/{RASTER_KEY}") is False


def test_readable_check_asks_for_one_byte(signer: FakeSigner, requests) -> None:  # noqa: ANN001
    assert private_object_readable(f"{PRIVATE}/{RASTER_KEY}") is True
    url, headers = requests[0]
    assert url.endswith(SECRET_QUERY)
    assert headers.get("Range") == "bytes=0-0"


def test_missing_key_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DMT_GCS_SERVICE_ACCOUNT_FILE", "DMT_GCS_SERVICE_ACCOUNT_JSON", "DMT_GCS_BUCKET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(private_bucket_fetch, "_SIGNER", None)
    with pytest.raises(PrivateFetchError, match="DMT_GCS_SERVICE_ACCOUNT_FILE"):
        open_url(f"{PRIVATE}/{RASTER_KEY}", timeout=5)


def test_hydrate_download_signs_private_files_and_logs_no_query(
    signer: FakeSigner, requests, tmp_path: Path, capsys  # noqa: ANN001
) -> None:
    downloaded = build_runtime_artifact.download_source(
        f"{PRIVATE}/releases/sirap-2026-12-08-v8/source-summaries/eje-cafetero-001.summary.csv",
        tmp_path / "summary.csv",
        force=True,
    )

    assert downloaded.path.read_bytes() == b"payload"
    assert signer.signed == ["releases/sirap-2026-12-08-v8/source-summaries/eje-cafetero-001.summary.csv"]
    captured = capsys.readouterr()
    assert "X-Goog" not in captured.out + captured.err


def test_sirap_reachability_check_uses_the_signed_read(signer: FakeSigner, requests, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("DMT_PUBLIC_DATA_HOST", PUBLIC)
    sirap_builder.require_readable_solution_rasters([{"id": "a", "displayUrl": f"{PRIVATE}/{RASTER_KEY}"}])

    assert signer.signed == [RASTER_KEY]
    assert requests[0][1].get("Range") == "bytes=0-0"


def test_sirap_summaries_are_read_next_to_the_private_rasters() -> None:
    release = sirap_builder.SirapReleaseManifest(
        url=f"{PUBLIC}/releases/sirap-2026-12-08-v8-test-site-stage-b/manifest.json",
        release_id="sirap-2026-12-08-v8",
        public_blob_host=PUBLIC,
        solutions=[{"id": "eje-cafetero-001", "displayUrl": f"{PRIVATE}/{RASTER_KEY}"}],
    )
    assert sirap_builder.published_source_summary_url(release, "eje-cafetero-001") == (
        f"{PRIVATE}/releases/sirap-2026-12-08-v8/source-summaries/eje-cafetero-001.summary.csv"
    )


def test_sirap_release_manifest_comes_from_the_catalog_release_index(monkeypatch: pytest.MonkeyPatch) -> None:
    stage_b = f"{PUBLIC}/releases/sirap-2026-12-08-v8-test-site-stage-b/manifest.json"
    index = {"batches": [{"id": "national"}, {"id": "sirap-2026-12-08-v8", "manifestUrl": stage_b}]}
    monkeypatch.setattr(sirap_builder, "fetch_json", lambda url: index)
    monkeypatch.setattr(sirap_builder, "_INDEXED_MANIFEST_URLS", {})

    import argparse

    release_id, _ = sirap_builder.resolve_release_id(
        argparse.Namespace(release_id=None, catalog_release_index_url="https://host.test/index.json")
    )

    assert sirap_builder.release_manifest_url(release_id) == stage_b
    assert sirap_builder.release_manifest_url("sirap-other").endswith("/releases/sirap-other/manifest.json")


def test_solution_registry_reads_private_rasters_signed_and_records_no_query(
    signer: FakeSigner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:  # noqa: ANN001
    source = tmp_path / "source.tif"
    _write_solution(source)
    payload = source.read_bytes()
    fetched: list[str] = []

    def urlopen(request, timeout):  # noqa: ANN001
        fetched.append(request.full_url)
        return _Response(payload)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    registry = build_solution_registry(
        [{"solution_id": "eje-cafetero-001", "source_url": f"{PRIVATE}/{RASTER_KEY}"}],
        cache_dir=tmp_path / "cache",
        reference_fingerprint=_fingerprint(),
        public_blob_host=PUBLIC,
        release_id="release-1",
    )
    assert registry is not None

    with caplog.at_level(logging.DEBUG):
        registry.load("eje-cafetero-001")

    assert fetched == [f"{PRIVATE}/{RASTER_KEY}?{SECRET_QUERY}"]
    metadata = [json.loads(path.read_text(encoding="utf-8")) for path in (tmp_path / "cache").glob("*.json")]
    assert metadata and metadata[0]["source_url"] == f"{PRIVATE}/{RASTER_KEY}"
    assert "X-Goog" not in caplog.text


def test_solution_registry_error_names_only_the_unsigned_url(
    signer: FakeSigner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def urlopen(request, timeout):  # noqa: ANN001
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    registry = build_solution_registry(
        [{"solution_id": "eje-cafetero-001", "source_url": f"{PRIVATE}/{RASTER_KEY}"}],
        cache_dir=tmp_path / "cache",
        reference_fingerprint=_fingerprint(),
        public_blob_host=PUBLIC,
        release_id="release-1",
    )
    assert registry is not None

    with pytest.raises(SolutionRegistryError) as raised:
        registry.load("eje-cafetero-001")

    assert "X-Goog" not in str(raised.value)
    assert f"{PRIVATE}/{RASTER_KEY}" in str(raised.value)
