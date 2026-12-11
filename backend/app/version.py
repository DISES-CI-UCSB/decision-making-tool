"""What a deployed backend is running, for hosts without log access (GET /version).

The commit and build time are baked into the image: the Dockerfile turns the
GIT_SHA build arg into $DMT_GIT_SHA and writes the build time to
.build-time. The rest is read from the runtime folder on each request: the
catalog release the registry and SIRAP kits were built from, and the national
artifact being served with the catalog manifest it was built from. Nothing here is secret; URL query strings are dropped
anyway, because that is where signatures would live.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .artifacts import loaded_runtime_artifact_manifest_url, loaded_runtime_artifact_version
from .config import SIRAP_SOLUTION_ID_PREFIXES, Settings
from .models import SirapKitVersion, VersionResponse
from .runtime_bootstrap import configured_release_index_url, recorded_release_index_urls

GIT_SHA_ENV = "DMT_GIT_SHA"
BUILD_TIME_FILE = Path(__file__).resolve().parents[1] / ".build-time"
UNKNOWN = "unknown"


def _without_query(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _build_time() -> str | None:
    try:
        text = BUILD_TIME_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text or None


def _read_json_object(path: Path) -> dict | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _sirap_kit_version(manifest_path: Path) -> SirapKitVersion | None:
    document = _read_json_object(manifest_path)
    if document is None:
        return None
    release_id = document.get("release_id")
    artifact_version = document.get("artifact_version")
    return SirapKitVersion(
        release_id=release_id if isinstance(release_id, str) else None,
        artifact_version=artifact_version if isinstance(artifact_version, str) else None,
    )


def version_info(settings: Settings, catalog_path: str | None) -> VersionResponse:
    catalog = _read_json_object(Path(catalog_path)) if catalog_path else None
    return VersionResponse(
        git_sha=os.getenv(GIT_SHA_ENV, "").strip() or UNKNOWN,
        build_time=_build_time(),
        catalog_release_index_url=_without_query(configured_release_index_url()),
        download_catalog_release_index_urls=[
            url for url in (_without_query(url) for url in recorded_release_index_urls(catalog)) if url
        ],
        national_artifact_version=loaded_runtime_artifact_version(),
        national_artifact_manifest_url=_without_query(loaded_runtime_artifact_manifest_url()),
        sirap_kits={
            sirap_id: _sirap_kit_version(settings.sirap_artifact_root / sirap_id / "manifest.json")
            for sirap_id in dict.fromkeys(sirap_id for _, sirap_id in SIRAP_SOLUTION_ID_PREFIXES)
        },
    )
