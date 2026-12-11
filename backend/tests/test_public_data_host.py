"""DMT_PUBLIC_DATA_HOST moves every URL the hydration modules build off Vercel Blob (UCS-410).

The modules read the host when they are imported, so each case imports them in a fresh
interpreter with the environment it needs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
METRICS_PIPELINE = BACKEND_ROOT / "data" / "metrics" / "python" / "metrics_pipeline"
sys.path.insert(0, str(METRICS_PIPELINE))

import public_data_host  # noqa: E402

GCS_HOST = "https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public"
VERCEL_HOST = "https://aagibolq28slyfof.public.blob.vercel-storage.com"

# Prints every public URL the hydration path builds without a catalog document to read it from.
_LIST_HYDRATION_URLS = r"""
import json, os, sys
for name in ("MANIFEST_BLOB_URL", "DMT_MANIFEST_URL", "DMT_CATALOG_RELEASE_INDEX_URL"):
    os.environ.pop(name, None)
from scripts import build_runtime_artifact as national
from scripts import build_sirap_runtime_artifact as sirap
from scripts import build_download_catalog as registry
from scripts.land_solution_inputs import LAND_SOLUTION_REFERENCE_PIN
import blob_manifest, mec_compact, metric_definitions

urls = {
    "national.public_blob_host": national.PUBLIC_BLOB_HOST,
    "national.mesa_ecosystem_catalog": national.MESA_ECOSYSTEM_CATALOG_URL,
    "national.reference_raster_pin": LAND_SOLUTION_REFERENCE_PIN.url,
    "blob_manifest.default_manifest": blob_manifest.DEFAULT_MANIFEST_URL,
    "registry.fallback_release_index": registry.FALLBACK_RELEASE_INDEX_URL,
    "sirap.public_blob_host": sirap.PUBLIC_BLOB_HOST,
    "sirap.runtime_manifest": sirap.runtime_manifest_url(),
}
for grid, sources in national.ECOSYSTEM_SOURCE_URLS_BY_GRID.items():
    for name, url in sources.items():
        urls[f"national.ecosystem.{grid}.{name}"] = url
    for group in national.SPECIES_MATRIX_GROUPS:
        urls[f"national.species.{grid}.{group}"] = national.SPECIES_MATRIX_URL_BUILDERS[grid](group)
for spec in national.build_layer_specs({}, "land-solution", None, None):
    urls[f"national.layer.{spec.layer_id}"] = spec.url
for metric in metric_definitions.METRIC_CATALOG:
    if metric.off_manifest_url:
        urls[f"metric.{metric.metric_id}"] = metric.off_manifest_url
for name in dir(mec_compact):
    if name.startswith("DEFAULT_") and name.endswith(("_URL", "_SUMMARY")):
        urls[f"mec_compact.{name}"] = getattr(mec_compact, name)
release_id = "sirap-2026-12-08-v8"
urls["sirap.release_manifest"] = sirap.release_manifest_url(release_id)
for sirap_id in sorted(sirap.SUPPORTED_SIRAP_IDS):
    urls[f"sirap.packet_manifest.{sirap_id}"] = sirap.default_packet_manifest_url(release_id, sirap_id)
for layer_id, filename, _ in sirap.STRATEGIC_LAYER_SPECS:
    urls[f"sirap.strategic.{layer_id}"] = sirap.strategic_layer_url(filename)
json.dump(urls, sys.stdout)
"""


def _hydration_urls(public_host: str | None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != public_data_host.PUBLIC_DATA_HOST_ENV}
    if public_host is not None:
        env[public_data_host.PUBLIC_DATA_HOST_ENV] = public_host
    env.pop("DMT_METRICS_PIPELINE_PATH", None)
    completed = subprocess.run(
        [sys.executable, "-c", _LIST_HYDRATION_URLS],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def default_urls() -> dict[str, str]:
    return _hydration_urls(None)


@pytest.fixture(scope="module")
def gcs_urls() -> dict[str, str]:
    return _hydration_urls(GCS_HOST)


def test_gcs_host_leaves_no_vercel_url_in_the_hydration_modules(gcs_urls: dict[str, str]) -> None:
    assert len(gcs_urls) > 40
    leaks = {name: url for name, url in gcs_urls.items() if "vercel-storage" in url}
    assert leaks == {}
    assert all(url.startswith(f"{GCS_HOST}/") or url == GCS_HOST for url in gcs_urls.values())


def test_unset_host_keeps_every_vercel_url_and_the_same_paths(
    default_urls: dict[str, str], gcs_urls: dict[str, str]
) -> None:
    assert default_urls.keys() == gcs_urls.keys()
    assert all(url.startswith(VERCEL_HOST) for url in default_urls.values())
    for name, url in default_urls.items():
        assert gcs_urls[name] == GCS_HOST + url[len(VERCEL_HOST):], name
    assert default_urls["national.layer.biomasa"] == (
        f"{VERCEL_HOST}/inputs/features/biomass/biomasa_areara+subterranea_1km.tif"
    )


def test_rebase_moves_only_vercel_urls(monkeypatch) -> None:
    document = {
        "publicBlobHost": VERCEL_HOST,
        "solutions": [{"displayUrl": f"{VERCEL_HOST}/releases/r/solutions/a+b.tif", "id": "x"}],
        "other": "https://example.test/keep.json",
    }
    monkeypatch.delenv(public_data_host.PUBLIC_DATA_HOST_ENV, raising=False)
    assert public_data_host.rebase_vercel_urls(document) == document

    monkeypatch.setenv(public_data_host.PUBLIC_DATA_HOST_ENV, f"{GCS_HOST}/")
    rebased = public_data_host.rebase_vercel_urls(document)
    assert rebased["publicBlobHost"] == GCS_HOST
    assert rebased["solutions"][0] == {"displayUrl": f"{GCS_HOST}/releases/r/solutions/a+b.tif", "id": "x"}
    assert rebased["other"] == "https://example.test/keep.json"
    assert document["publicBlobHost"] == VERCEL_HOST
