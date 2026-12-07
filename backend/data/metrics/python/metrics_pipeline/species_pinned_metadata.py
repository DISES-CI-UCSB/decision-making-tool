"""Versioned, checksummed snapshot of species taxonomy/IUCN/endemic metadata.

Production species processing (main.py's sparse-matrix calculator and the
Step 3 summary-reconciliation stage) must not depend on the live, mutable
species CSV fetched from Vercel Blob at run time. This module builds,
validates, and loads a small pinned snapshot instead: one row per species
with just the fields the ten summary metrics need (taxonomic bucket, IUCN
status, threatened, endemic, range), plus a version id, a generation
timestamp, and the source files' checksums.

This is NOT the Prioritizr summary CSV, and NOT Calculator A's own catalog
(``species_goals.py``) — that catalog has no endemic column, which is exactly
the gap this snapshot fills (metric #27, Endemic Species Count).
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from species_data import SpeciesPoolSizes, SpeciesRecord
from species_goals import species_id
from species_taxonomy import CLASS_BUCKETS

PINNED_METADATA_FORMAT = "species-pinned-metadata-v1"

PINNED_ROW_LAYOUT: tuple[str, ...] = (
    "speciesId",
    "scientificName",
    "bucket",
    "iucnStatus",
    "threatened",
    "endemic",
    "rangeKm2",
)

_REQUIRED_TOP_KEYS = {
    "format",
    "version",
    "generatedAt",
    "sourceSha256s",
    "summary",
    "rowLayout",
    "rows",
}


class PinnedSpeciesMetadataError(ValueError):
    """Raised when a pinned species metadata document violates its contract."""


@dataclass(frozen=True)
class PinnedSpeciesRecord:
    species_id: str
    scientific_name: str
    bucket: str | None
    iucn_status: str
    threatened: bool
    endemic: bool
    range_km2: float


def _default_pinned_metadata_root() -> Path:
    """Repo-local pinned-metadata cache dir.

    Mirrors ``species_goals._default_terrestrial_template_path``'s
    ``parents[4]`` convention for modules that live under
    ``metrics_pipeline/``. Docker copies this module to ``/metrics_pipeline``,
    which is too shallow for ``parents[4]``; callers already check existence
    before relying on the result.
    """
    try:
        backend_root = Path(__file__).resolve().parents[4]
    except IndexError:
        return Path("/nonexistent/mesa-v3/species-pinned-metadata")
    return backend_root / "data/metrics/cache/mesa-v3/species-pinned-metadata"


def default_pinned_metadata_path() -> Path:
    """Pinned-metadata JSON path, overridable the same way as
    ``METRICS_SPECIES_GOALS_SMSP_DIR`` (run_species_goals_full_build.py)."""
    return Path(
        os.environ.get(
            "METRICS_PINNED_SPECIES_METADATA_PATH",
            str(_default_pinned_metadata_root() / "pinned-species-metadata.json"),
        )
    )


def build_pinned_species_metadata(
    records: list[SpeciesRecord],
    *,
    version: str,
    source_sha256s: dict[str, str],
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build the versioned pinned species metadata document.

    ``records`` should be the full non-fish species list from
    ``species_data.load_species_records`` — one row per species.
    """
    if not records:
        raise PinnedSpeciesMetadataError(
            "pinned species metadata requires at least one record"
        )
    if not version:
        raise PinnedSpeciesMetadataError("version is required")
    if not source_sha256s:
        raise PinnedSpeciesMetadataError("source_sha256s is required")

    rows: list[list[Any]] = []
    seen: set[str] = set()
    counts_by_bucket: dict[str, int] = {bucket: 0 for bucket in CLASS_BUCKETS}
    for record in sorted(records, key=species_id):
        identifier = species_id(record)
        if identifier in seen:
            raise PinnedSpeciesMetadataError(f"duplicate speciesId {identifier!r}")
        seen.add(identifier)
        if record.bucket is not None:
            counts_by_bucket[record.bucket] += 1
        range_km2 = float(record.range_km2) if record.range_km2 is not None else 0.0
        rows.append(
            [
                identifier,
                record.scientific_name,
                record.bucket,
                record.iucn_status,
                bool(record.threatened),
                bool(record.endemic),
                range_km2,
            ]
        )

    document = {
        "format": PINNED_METADATA_FORMAT,
        "version": version,
        "generatedAt": generated_at or datetime.now(timezone.utc).isoformat(),
        "sourceSha256s": dict(source_sha256s),
        "summary": {
            "totalSpecies": len(rows),
            "countsByBucket": counts_by_bucket,
        },
        "rowLayout": list(PINNED_ROW_LAYOUT),
        "rows": rows,
    }
    validate_pinned_species_metadata(document)
    return document


def validate_pinned_species_metadata(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict) or document.get("format") != PINNED_METADATA_FORMAT:
        raise PinnedSpeciesMetadataError("unsupported pinned species metadata format")
    if set(document) != _REQUIRED_TOP_KEYS:
        raise PinnedSpeciesMetadataError("pinned species metadata fields are invalid")
    if not document.get("version") or not isinstance(document.get("version"), str):
        raise PinnedSpeciesMetadataError("pinned species metadata version is required")
    if not document.get("generatedAt") or not isinstance(document.get("generatedAt"), str):
        raise PinnedSpeciesMetadataError("pinned species metadata generatedAt is required")
    if document.get("rowLayout") != list(PINNED_ROW_LAYOUT):
        raise PinnedSpeciesMetadataError("pinned species metadata rowLayout is invalid")
    source_sha256s = document.get("sourceSha256s")
    if (
        not isinstance(source_sha256s, dict)
        or not source_sha256s
        or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in source_sha256s.items()
        )
    ):
        raise PinnedSpeciesMetadataError("pinned species metadata sourceSha256s is invalid")

    rows = document.get("rows")
    if not isinstance(rows, list) or not rows:
        raise PinnedSpeciesMetadataError("pinned species metadata rows must be non-empty")

    counts_by_bucket: dict[str, int] = {bucket: 0 for bucket in CLASS_BUCKETS}
    ids: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != len(PINNED_ROW_LAYOUT):
            raise PinnedSpeciesMetadataError(f"pinned species metadata row {index} is invalid")
        identifier, name, bucket, iucn_status, threatened, endemic, range_km2 = row
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in ids
            or not isinstance(name, str)
            or not name
            or (bucket is not None and bucket not in CLASS_BUCKETS)
            or not isinstance(iucn_status, str)
            or not isinstance(threatened, bool)
            or not isinstance(endemic, bool)
            or isinstance(range_km2, bool)
            or not isinstance(range_km2, (int, float))
            or not math.isfinite(range_km2)
            or range_km2 < 0
        ):
            raise PinnedSpeciesMetadataError(f"pinned species metadata row {index} is invalid")
        ids.add(identifier)
        if bucket is not None:
            counts_by_bucket[bucket] += 1

    summary = document.get("summary")
    expected_summary = {
        "totalSpecies": len(rows),
        "countsByBucket": counts_by_bucket,
    }
    if summary != expected_summary:
        raise PinnedSpeciesMetadataError(
            "pinned species metadata summary does not match rows"
        )

    return document


def load_pinned_species_metadata(
    path: Path,
) -> tuple[dict[str, Any], list[PinnedSpeciesRecord]]:
    """Load, validate, and parse a pinned species metadata document.

    Fails closed with a specific, actionable message when the file is
    missing — this is the production preflight's "name exactly what's
    missing" requirement for this input.
    """
    if not path.exists():
        raise FileNotFoundError(
            f"Pinned species metadata not found at {path}. Build it with "
            "build_pinned_species_metadata.py before running production "
            "species processing."
        )
    document = json.loads(path.read_text(encoding="utf-8"))
    validate_pinned_species_metadata(document)
    records = [
        PinnedSpeciesRecord(
            species_id=row[0],
            scientific_name=row[1],
            bucket=row[2],
            iucn_status=row[3],
            threatened=row[4],
            endemic=row[5],
            range_km2=row[6],
        )
        for row in document["rows"]
    ]
    return document, records


def pinned_species_pool_sizes(records: list[PinnedSpeciesRecord]) -> SpeciesPoolSizes:
    """Static pool-size denominators from pinned records.

    Mirrors ``species_data.compute_pool_sizes`` exactly (same per-record
    loop over ``bucket``/``threatened``), so a pinned snapshot produces the
    same pool sizes as feeding the equivalent ``SpeciesRecord`` list through
    that function directly.
    """
    by_bucket: dict[str, int] = {b: 0 for b in CLASS_BUCKETS}
    threatened = 0
    for sp in records:
        if sp.bucket is not None:
            by_bucket[sp.bucket] += 1
        if sp.threatened:
            threatened += 1
    return SpeciesPoolSizes(
        total_non_fish=len(records),
        threatened_total=threatened,
        by_bucket=by_bucket,
    )
