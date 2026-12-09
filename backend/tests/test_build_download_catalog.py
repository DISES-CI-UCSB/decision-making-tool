from __future__ import annotations

import json
from pathlib import Path

from app.downloads.catalog import FileObjectCatalog
from scripts.build_download_catalog import main

PUBLIC_HOST = "https://aagibolq28slyfof.public.blob.vercel-storage.com"
NATIONAL_LAYER = "inputs/reference/ramsar/v0.1.0/ramsar.geojson"
SHARED_LAYER = "inputs/reference/orinoquia_savannas/v0.1.0/orinoquia_savannas.metadata.json"
ORINOQUIA_SOLUTION = "releases/sirap-test/orinoquia/solution.tif"
UNLISTED = "releases/catalog-v3-7-1/manifest.json"


def _write(path: Path, document: dict[str, object]) -> str:
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def _manifests(tmp_path: Path) -> list[str]:
    national = _write(
        tmp_path / "national.json",
        {
            "layers": [
                {"blobPath": NATIONAL_LAYER},
                {"metadataUrl": f"{PUBLIC_HOST}/{SHARED_LAYER}"},
            ],
            "solutions": [],
        },
    )
    sirap = _write(
        tmp_path / "sirap.json",
        {
            "solutions": [
                {
                    "scope": "sirap",
                    "sirapId": "orinoquia",
                    "blobPath": ORINOQUIA_SOLUTION,
                    "metadataUrl": f"{PUBLIC_HOST}/{SHARED_LAYER}",
                }
            ]
        },
    )
    return [national, sirap]


def test_merged_catalog_keeps_national_and_restricted_tags(tmp_path: Path) -> None:
    national, sirap = _manifests(tmp_path)
    output = tmp_path / "out" / "download-catalog.json"

    exit_code = main(["--manifest", national, "--manifest", sirap, "--output", str(output)])

    assert exit_code == 0
    catalog = FileObjectCatalog(output)
    assert catalog.lookup(NATIONAL_LAYER).sirap_id is None
    assert catalog.lookup(ORINOQUIA_SOLUTION).sirap_id == "orinoquia"
    assert catalog.lookup(SHARED_LAYER).sirap_id == "orinoquia"
    assert catalog.lookup(UNLISTED) is None
    assert json.loads(output.read_text(encoding="utf-8"))["sources"] == [national, sirap]


def test_empty_manifests_write_no_catalog(tmp_path: Path) -> None:
    empty = _write(tmp_path / "empty.json", {"layers": [], "solutions": []})
    output = tmp_path / "download-catalog.json"

    assert main(["--manifest", empty, "--output", str(output)]) == 1
    assert not output.exists()


def test_release_index_url_comes_from_the_environment_first(monkeypatch) -> None:
    from scripts.build_download_catalog import default_release_index_url

    monkeypatch.setenv("DMT_CATALOG_RELEASE_INDEX_URL", "https://storage.test/stage-a/catalog-release-index.json")

    assert default_release_index_url() == "https://storage.test/stage-a/catalog-release-index.json"


def test_repeated_release_index_urls_build_one_registry_for_both_releases(tmp_path: Path, monkeypatch) -> None:
    """The live site's older release keeps its downloads while a newer release is added."""
    import scripts.build_download_catalog as builder

    old_regional = "releases/sirap-v7/eje-cafetero/solution.tif"
    new_regional = "releases/sirap-v8/eje-cafetero/solution.tif"
    documents = {
        "https://host.test/old/index.json": {
            "batches": [
                {"id": "national", "manifestUrl": "https://host.test/shared/national.json"},
                {"id": "sirap-v7", "manifestUrl": "https://host.test/old/sirap.json"},
            ]
        },
        "https://host.test/new/index.json": {
            "batches": [
                {"id": "national", "manifestUrl": "https://host.test/shared/national.json"},
                {"id": "sirap-v8", "manifestUrl": "https://host.test/new/sirap.json"},
            ]
        },
        "https://host.test/shared/national.json": {"layers": [{"blobPath": NATIONAL_LAYER}], "solutions": []},
        "https://host.test/old/sirap.json": {
            "solutions": [{"scope": "sirap", "sirapId": "eje-cafetero", "blobPath": old_regional}]
        },
        "https://host.test/new/sirap.json": {
            "solutions": [{"scope": "sirap", "sirapId": "eje-cafetero", "blobPath": new_regional}]
        },
    }
    fetched: list[str] = []

    def fake_fetch(url: str) -> dict[str, object]:
        fetched.append(url)
        return documents[url]

    monkeypatch.setattr(builder, "fetch_json", fake_fetch)
    output = tmp_path / "download-catalog.json"

    exit_code = main(
        [
            "--release-index-url",
            "https://host.test/old/index.json",
            "--release-index-url",
            "https://host.test/new/index.json",
            "--output",
            str(output),
        ]
    )

    assert exit_code == 0
    catalog = FileObjectCatalog(output)
    assert catalog.lookup(NATIONAL_LAYER).sirap_id is None
    assert catalog.lookup(old_regional).sirap_id == "eje-cafetero"
    assert catalog.lookup(new_regional).sirap_id == "eje-cafetero"
    document = json.loads(output.read_text(encoding="utf-8"))
    assert document["releaseIndexUrls"] == ["https://host.test/old/index.json", "https://host.test/new/index.json"]
    assert document["releaseIndexUrl"] == "https://host.test/old/index.json"
    # A manifest listed by both indexes is read once.
    assert fetched.count("https://host.test/shared/national.json") == 1
    assert len(document["sources"]) == 3


def test_single_release_index_url_still_works(tmp_path: Path, monkeypatch) -> None:
    import scripts.build_download_catalog as builder

    documents = {
        "https://host.test/index.json": {"batches": [{"id": "national", "manifestUrl": "https://host.test/n.json"}]},
        "https://host.test/n.json": {"layers": [{"blobPath": NATIONAL_LAYER}], "solutions": []},
    }
    monkeypatch.setattr(builder, "fetch_json", lambda url: documents[url])
    monkeypatch.setenv("DMT_CATALOG_RELEASE_INDEX_URL", "https://host.test/index.json")
    output = tmp_path / "download-catalog.json"

    assert main(["--output", str(output)]) == 0
    document = json.loads(output.read_text(encoding="utf-8"))
    assert document["releaseIndexUrl"] == "https://host.test/index.json"
    assert document["releaseIndexUrls"] == ["https://host.test/index.json"]
