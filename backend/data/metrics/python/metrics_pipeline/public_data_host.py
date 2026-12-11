"""The public data host that runtime hydration downloads from (UCS-410).

``DMT_PUBLIC_DATA_HOST`` names the host the backend joins public object paths onto when it
builds runtime artifacts: the national custom-AOI artifact, the regional SIRAP kits, and the
Signable File Registry fallback index. Unset, it is Vercel Blob, so the DigitalOcean VM is
unchanged. The GTIC image (backend/Dockerfile) sets the GCS public bucket, because Vercel Blob
is being shut down.

Object paths are identical on both hosts: GCS names each object by ``urllib.parse.unquote`` of
the URL path, so ``inputs/features/biomass/biomasa_areara+subterranea_1km.tif`` keeps its ``+``.

Publishing scripts that upload to Vercel Blob keep their own host constant; this setting is
only for reading.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

PUBLIC_DATA_HOST_ENV = "DMT_PUBLIC_DATA_HOST"
VERCEL_BLOB_HOST = "https://aagibolq28slyfof.public.blob.vercel-storage.com"
GCS_PUBLIC_BUCKET_HOST = "https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public"


def public_data_host() -> str:
    """$DMT_PUBLIC_DATA_HOST without a trailing slash, else the Vercel Blob host."""
    configured = os.environ.get(PUBLIC_DATA_HOST_ENV, "").strip().rstrip("/")
    return configured or VERCEL_BLOB_HOST


def public_data_url(pathname: str) -> str:
    """The public URL of one object path on the configured host."""
    return f"{public_data_host()}/{pathname.lstrip('/')}"


def rebase_vercel_url(url: str) -> str:
    """Move a Vercel Blob URL onto the configured host, keeping its path. Other URLs are unchanged.

    For documents that still record Vercel Blob URLs, such as a release manifest copied
    byte for byte into the GCS public bucket.
    """
    host = public_data_host()
    if host == VERCEL_BLOB_HOST:
        return url
    if url == VERCEL_BLOB_HOST or url.startswith(f"{VERCEL_BLOB_HOST}/"):
        return f"{host}{url[len(VERCEL_BLOB_HOST):]}"
    return url


def rebase_vercel_urls(value: Any) -> Any:
    """A copy of a JSON value with every Vercel Blob URL string rebased (see rebase_vercel_url)."""
    if isinstance(value, str):
        return rebase_vercel_url(value)
    if isinstance(value, Mapping):
        return {key: rebase_vercel_urls(item) for key, item in value.items()}
    if isinstance(value, list):
        return [rebase_vercel_urls(item) for item in value]
    return value
