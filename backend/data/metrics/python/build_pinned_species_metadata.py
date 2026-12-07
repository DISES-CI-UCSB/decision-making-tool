"""Build and publish the pinned species metadata snapshot.

Production species processing (``main.py``'s default sparse-matrix calculator
and the Step 3 ``reconcile_species_summaries.py`` stage) requires this
versioned, checksummed snapshot instead of fetching the live species CSV at
run time. Run this once per species-data version — see UCS-412 for the
rebuild-cadence doc and UCS-411 for sparse-matrix verification — never as
part of a routine metrics-pipeline run.

Note on "publish": the org is migrating its release storage from Vercel Blob
to GTIC-managed Google Cloud Storage (bucket ``pnn-priorizando-la-naturaleza``,
already used by ``backend/app/downloads`` and
``backend/scripts/copy_public_files_to_public_bucket.py``). ``--publish``
therefore uploads to GCS by default; pass ``--publish-target vercel-blob`` to
use the legacy Vercel Blob path instead during the migration window. Migrating
the *main* release pipeline (``publish.py`` / ``assemble_solution_release.py``)
to the same GCS pathway is separate, out-of-scope work tracked as UCS-413.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

PIPELINE_DIR = Path(__file__).resolve().parent / "metrics_pipeline"
sys.path.insert(0, str(PIPELINE_DIR))

from console_encoding import use_utf8_console_streams  # noqa: E402
from local_io import DownloadError, cached_download  # noqa: E402
from species_data import DEFAULT_ENDEMIC_CSV, SPECIES_CSV_URL, load_species_records  # noqa: E402
from species_pinned_metadata import (  # noqa: E402
    build_pinned_species_metadata,
    default_pinned_metadata_path,
)
from sparse.vercel_blob import BLOB_TOKEN_ENV_VAR, BlobError, upload_blob  # noqa: E402

DEFAULT_DOWNLOAD_CACHE_DIR = Path(
    "data/metrics/cache/mesa-v3/species-pinned-metadata/download-cache"
)
DEFAULT_BLOB_PATHNAME_TEMPLATE = "inputs/metadata/species-pinned-metadata/{version}/pinned-species-metadata.json"

# GCS is the new default publish target (see module docstring). Env var names
# match backend/app/downloads/settings.py's DownloadSettings convention so the
# same deployment secret covers both: DMT_GCS_BUCKET, and either
# DMT_GCS_SERVICE_ACCOUNT_JSON (inline service-account JSON, for a secret
# manager/CI variable) or DMT_GCS_SERVICE_ACCOUNT_FILE (a path to one).
GCS_BUCKET_ENV_VAR = "DMT_GCS_BUCKET"
GCS_SERVICE_ACCOUNT_JSON_ENV_VAR = "DMT_GCS_SERVICE_ACCOUNT_JSON"
GCS_SERVICE_ACCOUNT_FILE_ENV_VAR = "DMT_GCS_SERVICE_ACCOUNT_FILE"
DEFAULT_GCS_BUCKET = "pnn-priorizando-la-naturaleza"
DEFAULT_GCS_OBJECT_NAME_TEMPLATE = (
    "species-pinned-metadata/{version}/pinned-species-metadata.json"
)


class GcsPublishError(RuntimeError):
    """Raised when publishing the pinned metadata snapshot to GCS fails."""


def _gcs_client():
    # Imported lazily so --publish-target vercel-blob (and all non-publish
    # runs) never require google-cloud-storage to be importable.
    from google.cloud import storage
    from google.oauth2 import service_account

    service_account_json = os.environ.get(GCS_SERVICE_ACCOUNT_JSON_ENV_VAR)
    service_account_file = os.environ.get(GCS_SERVICE_ACCOUNT_FILE_ENV_VAR)
    if service_account_json:
        info = json.loads(service_account_json)
        credentials = service_account.Credentials.from_service_account_info(info)
        return storage.Client(credentials=credentials, project=credentials.project_id)
    if service_account_file:
        return storage.Client.from_service_account_json(service_account_file)
    # No explicit credential configured: fall back to application-default
    # credentials (e.g. a workload identity in CI) rather than failing closed
    # here, since that failure is already clear enough from the client call.
    return storage.Client()


def upload_to_gcs(path: Path, object_name: str, *, bucket_name: str) -> str:
    try:
        client = _gcs_client()
        bucket = client.bucket(bucket_name)
        blob = bucket.blob(object_name)
        blob.upload_from_filename(str(path), content_type="application/json")
    except Exception as exc:  # google-cloud-storage's own exception tree
        raise GcsPublishError(f"GCS upload failed: {exc}") from exc
    return f"https://storage.googleapis.com/{bucket_name}/{object_name}"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--species-csv-url", default=SPECIES_CSV_URL)
    parser.add_argument(
        "--endemic-csv-path",
        type=Path,
        default=DEFAULT_ENDEMIC_CSV if DEFAULT_ENDEMIC_CSV.is_file() else None,
    )
    parser.add_argument(
        "--version",
        default=None,
        help="Version id; defaults to a UTC date stamp (species-metadata-YYYYMMDD).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Local output path; defaults to the METRICS_PINNED_SPECIES_METADATA_PATH convention.",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_DOWNLOAD_CACHE_DIR,
        help="Download cache for the species CSV fetch.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Force re-download of the species CSV instead of reusing a cached copy.",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help=(
            "Also upload the built snapshot, to the target selected by "
            "--publish-target (default: gcs)."
        ),
    )
    parser.add_argument(
        "--publish-target",
        choices=("gcs", "vercel-blob"),
        default="gcs",
        help=(
            "Where --publish uploads to. 'gcs' (default) is the GTIC-managed "
            f"bucket (${GCS_BUCKET_ENV_VAR}, default {DEFAULT_GCS_BUCKET}; "
            f"credentials via ${GCS_SERVICE_ACCOUNT_JSON_ENV_VAR} or "
            f"${GCS_SERVICE_ACCOUNT_FILE_ENV_VAR}). 'vercel-blob' is the "
            f"legacy path (requires ${BLOB_TOKEN_ENV_VAR}), kept during the "
            "migration window."
        ),
    )
    parser.add_argument(
        "--gcs-bucket",
        default=None,
        help=f"GCS bucket name; defaults to ${GCS_BUCKET_ENV_VAR} or {DEFAULT_GCS_BUCKET}.",
    )
    parser.add_argument(
        "--gcs-object-name",
        default=None,
        help=(
            "GCS object name to publish to; defaults to "
            f"{DEFAULT_GCS_OBJECT_NAME_TEMPLATE}"
        ),
    )
    parser.add_argument(
        "--blob-pathname",
        default=None,
        help=(
            "Vercel Blob pathname to publish to (only with "
            f"--publish-target vercel-blob); defaults to "
            f"{DEFAULT_BLOB_PATHNAME_TEMPLATE}"
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    version = args.version or datetime.now(timezone.utc).strftime(
        "species-metadata-%Y%m%d"
    )
    output_path = args.output or default_pinned_metadata_path()

    try:
        species_csv_download = cached_download(
            args.species_csv_url, args.cache_dir, force=args.no_cache
        )
    except DownloadError as exc:
        print(f"[build-pinned-species-metadata] failed to fetch species CSV: {exc}", file=sys.stderr)
        return 1

    records = load_species_records(
        species_csv_download.path,
        endemic_csv_path=args.endemic_csv_path,
    )

    source_sha256s = {"speciesCsv": species_csv_download.sha256}
    if args.endemic_csv_path is not None and args.endemic_csv_path.is_file():
        source_sha256s["endemicCsv"] = _sha256_file(args.endemic_csv_path)

    document = build_pinned_species_metadata(
        records,
        version=version,
        source_sha256s=source_sha256s,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(document, indent=2, sort_keys=False) + "\n", encoding="utf-8"
    )
    print(
        "[build-pinned-species-metadata] wrote "
        f"{output_path} (version={version}, species={document['summary']['totalSpecies']}, "
        f"countsByBucket={document['summary']['countsByBucket']})"
    )

    if not args.publish:
        print(
            "[build-pinned-species-metadata] local only; pass --publish "
            "(--publish-target gcs|vercel-blob, default gcs) to upload."
        )
        return 0

    if args.publish_target == "vercel-blob":
        token = os.environ.get(BLOB_TOKEN_ENV_VAR)
        if not token:
            print(
                f"[build-pinned-species-metadata] --publish-target vercel-blob "
                f"requires ${BLOB_TOKEN_ENV_VAR}; not set, skipping upload.",
                file=sys.stderr,
            )
            return 1
        pathname = args.blob_pathname or DEFAULT_BLOB_PATHNAME_TEMPLATE.format(version=version)
        try:
            url = upload_blob(output_path, pathname, token=token)
        except BlobError as exc:
            print(f"[build-pinned-species-metadata] upload failed: {exc}", file=sys.stderr)
            return 1
        print(f"[build-pinned-species-metadata] published to {url} (vercel-blob)")
        return 0

    bucket_name = args.gcs_bucket or os.environ.get(GCS_BUCKET_ENV_VAR, DEFAULT_GCS_BUCKET)
    object_name = args.gcs_object_name or DEFAULT_GCS_OBJECT_NAME_TEMPLATE.format(version=version)
    try:
        url = upload_to_gcs(output_path, object_name, bucket_name=bucket_name)
    except GcsPublishError as exc:
        print(f"[build-pinned-species-metadata] upload failed: {exc}", file=sys.stderr)
        return 1
    print(f"[build-pinned-species-metadata] published to {url} (gcs)")
    return 0


if __name__ == "__main__":
    use_utf8_console_streams()
    raise SystemExit(main())
