"""Server-side reads of Private Layer Bucket objects through short-lived V4 signed URLs (UCS-410).

The GTIC regional SIRAP release files (solution rasters, source summaries) stay in the private
bucket ($DMT_GCS_BUCKET, default pnn-priorizando-la-naturaleza). Hydrate and the API's solution
raster registry read them with a signed GET minted by the same signer and service-account key as
the Blob URL Signing Service (app.downloads: DMT_GCS_SERVICE_ACCOUNT_FILE, else
DMT_GCS_SERVICE_ACCOUNT_JSON). These are reads by the server itself, so there is no user token
and no Signable File Registry check. Every other URL is fetched unsigned, exactly as before.

A signed URL carries a credential in its query string. It is never logged, recorded or put in an
exception message: errors name the unsigned URL.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping

from .downloads.credentials import load_service_account_info
from .downloads.errors import BrokerError
from .downloads.settings import get_download_settings
from .downloads.signer import GcsV4Signer, ObjectSigner

GCS_HTTPS_HOST = "storage.googleapis.com"

_SIGNER_LOCK = threading.Lock()
_SIGNER: tuple[tuple[object, ...], ObjectSigner] | None = None


class PrivateFetchError(OSError):
    """A Private Layer Bucket read failed. The message names the unsigned URL only."""


def private_object_name(url: str, bucket: str | None = None) -> str | None:
    """The object key of an https://storage.googleapis.com/<private bucket>/<key> URL, else None."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != GCS_HTTPS_HOST:
        return None
    if parsed.query or parsed.fragment:
        return None
    bucket_name, separator, key = parsed.path.lstrip("/").partition("/")
    if not separator or not key or bucket_name != (bucket or get_download_settings().gcs_bucket):
        return None
    # GCS names an object by the unquoted URL path, so "+" stays "+".
    return urllib.parse.unquote(key)


def configured_signer() -> ObjectSigner:
    """The Private Layer Bucket signer, built once per bucket and key."""
    global _SIGNER
    settings = get_download_settings()
    key = (
        settings.gcs_bucket,
        _file_identity(settings.gcs_service_account_file),
        hashlib.sha256((settings.gcs_service_account_json or "").encode("utf-8")).hexdigest(),
    )
    with _SIGNER_LOCK:
        if _SIGNER is not None and _SIGNER[0] == key:
            return _SIGNER[1]
        try:
            info = load_service_account_info(
                json_env="DMT_GCS_SERVICE_ACCOUNT_JSON",
                file_env="DMT_GCS_SERVICE_ACCOUNT_FILE",
            )
        except BrokerError:
            raise PrivateFetchError(
                f"Reading gs://{settings.gcs_bucket} needs DMT_GCS_SERVICE_ACCOUNT_FILE "
                "(or DMT_GCS_SERVICE_ACCOUNT_JSON) set to a valid key."
            ) from None
        signer = GcsV4Signer(settings.gcs_bucket, info)
        _SIGNER = (key, signer)
        return signer


def fetch_url(url: str, signer: ObjectSigner | None = None) -> str:
    """The URL to request for *url*: a fresh signed URL for a private object, else *url* itself."""
    object_name = private_object_name(url)
    if object_name is None:
        return url
    active = signer or configured_signer()
    ttl_seconds = get_download_settings().signed_url_ttl_seconds
    try:
        signed, _expires = active.sign(object_name, ttl_seconds, time.time())
    except Exception:  # noqa: BLE001 - a bad key must not surface its parse error
        raise PrivateFetchError(f"Could not sign a read of {url}.") from None
    return signed


def open_url(
    url: str,
    *,
    timeout: float,
    headers: Mapping[str, str] | None = None,
    signer: ObjectSigner | None = None,
) -> Any:
    """urllib.request.urlopen for *url*, signing private-bucket URLs first.

    Public URLs behave exactly as a plain urlopen, errors included. A failed private read raises
    PrivateFetchError (an OSError) naming the unsigned URL.
    """
    target = fetch_url(url, signer)
    request = urllib.request.Request(target, headers=dict(headers or {}))
    if target is url:
        return urllib.request.urlopen(request, timeout=timeout)
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise PrivateFetchError(f"HTTP {exc.code} reading {url}") from None
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", None) or type(exc).__name__
        raise PrivateFetchError(f"Could not read {url}: {reason}") from None


def private_object_readable(url: str, *, timeout: float = 60, signer: ObjectSigner | None = None) -> bool:
    """Whether a private-bucket object can be read, by a signed one-byte GET.

    A V4 signed GET URL cannot be used for HEAD, so this asks for byte 0 only. False on 403/404.
    """
    if private_object_name(url) is None:
        raise ValueError("private_object_readable only checks Private Layer Bucket URLs.")
    try:
        with open_url(url, timeout=timeout, headers={"Range": "bytes=0-0"}, signer=signer) as response:
            return 200 <= response.status < 300
    except PrivateFetchError as exc:
        if str(exc).startswith(("HTTP 403 ", "HTTP 404 ")):
            return False
        raise


def _file_identity(path: str | None) -> tuple[str | None, int | None]:
    if not path:
        return (None, None)
    try:
        return (path, os.stat(path).st_mtime_ns)
    except OSError:
        return (path, None)
