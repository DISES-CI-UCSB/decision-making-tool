"""Stage 5 compact (national batch; the SIRAP batch does this inside sirap_release/main.py).
Reads: <input-dir>/publish-report.json and the verbose <input-dir>/cache/<solution_id>.metrics.json documents; optional solution catalog, release plan and release selection.
Writes: <output-dir>/cache/<solution_id>.metrics.compact.json and <output-dir>/publish-report.json.
Next: stage 6 checks (inspect_metrics.py).
Pipeline overview: metrics_pipeline/README.md

Production pipeline: compact cached metric documents for Blob delivery.

Lifecycle: standard metrics release workflow (root README step 6, older numbering), after verbose
regular metrics pass inspection. Also imported as a library by release assembly,
backfill scripts, and patch-release utilities.

The verbose app-facing metrics shape is intentionally readable, but it repeats
the same metric keys and metadata thousands of times across boundary scopes.
This module provides a compact wire format plus a round-trip expander so the
frontend can keep consuming the existing verbose shape after download.

Safe reuse: format conversion and validation only; it does not compute or repair
metric values. Use ``--cache-policy use-cache`` for incremental per-solution runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cli_utils import find_repo_root, resolve_output_dir
from metrics_contract import (
    PROVENANCE_KEY,
    provenance_issues,
    regular_artifact_completeness_issues,
)
from path_contracts import (
    solution_artifact_name,
    solution_blob_path,
    solution_public_url,
)
from release_config import load_release_config
from solution_catalog import (
    SolutionCatalog,
    SolutionCatalogError,
    bind_release_output,
    load_release_plan,
    load_solution_catalog,
    release_plan_cache_policy,
    validate_catalog_binding,
)

COMPACT_METRICS_FORMAT = "metrics-compact-v1"
COMPACT_CACHE_SUFFIX = ".metrics.compact.json"
DEFAULT_COMPACT_OUTPUT_DIR = Path("data/metrics/generated/nick-runs-2026-05-27-compact")
DEFAULT_COMPACT_BLOB_DIRECTORY = "metrics/nick-runs/2026-05-27/compact-cache"

MetricCatalogEntry = list[Any]
CompactMetricRow = list[Any]


@dataclass(frozen=True)
class ReleaseSelection:
    release_id: str
    catalog_solution_ids: tuple[str, ...]
    selected_solution_ids: tuple[str, ...]
    mode: str

    def as_report_metadata(self) -> dict[str, Any]:
        catalog_ids = sorted(self.catalog_solution_ids)
        selected_ids = sorted(self.selected_solution_ids)
        return {
            "releaseId": self.release_id,
            "mode": self.mode,
            "catalogSolutionIds": catalog_ids,
            "catalogSolutionIdsSha256": _solution_ids_sha256(catalog_ids),
            "selectedSolutionIds": selected_ids,
            "selectedSolutionIdsSha256": _solution_ids_sha256(selected_ids),
        }


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _solution_ids_sha256(solution_ids: list[str] | tuple[str, ...]) -> str:
    return hashlib.sha256(
        json.dumps(
            sorted(solution_ids),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _validated_solution_ids(value: Any, *, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} must be a non-empty JSON array")
    solution_ids = tuple(str(item).strip() for item in value)
    if any(not solution_id for solution_id in solution_ids):
        raise ValueError(f"{field} must not contain empty solution ids")
    duplicates = sorted({
        solution_id for solution_id in solution_ids
        if solution_ids.count(solution_id) > 1
    })
    if duplicates:
        raise ValueError(f"{field} contains duplicate solution ids: {duplicates}")
    return solution_ids


def _validate_release_selection(selection: ReleaseSelection) -> None:
    if selection.mode not in {"partial", "final", "recompute"}:
        raise ValueError(f"unknown release selection mode {selection.mode!r}")
    catalog_ids = _validated_solution_ids(
        list(selection.catalog_solution_ids),
        field="catalogSolutionIds",
    )
    selected_ids = _validated_solution_ids(
        list(selection.selected_solution_ids),
        field="selectedSolutionIds",
    )
    unknown_ids = sorted(set(selected_ids) - set(catalog_ids))
    if unknown_ids:
        raise ValueError(
            f"selectedSolutionIds contains ids outside the release catalog: {unknown_ids}"
        )
    if selection.mode == "partial" and len(selected_ids) >= len(catalog_ids):
        raise ValueError(
            "partial release selection must contain fewer ids than its catalog"
        )
    if selection.mode == "final" and set(selected_ids) != set(catalog_ids):
        raise ValueError(
            "final release selection must select the complete solution catalog"
        )


def load_release_selection(
    path: Path,
    *,
    expected_release_id: str,
    partial: bool,
) -> ReleaseSelection:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError("release selection contract must be a JSON object")
    release_id = raw.get("releaseId")
    if release_id != expected_release_id:
        raise ValueError(
            f"release selection has releaseId {release_id!r}; "
            f"expected {expected_release_id!r}"
        )
    catalog_ids = _validated_solution_ids(
        raw.get("catalogSolutionIds"),
        field="catalogSolutionIds",
    )
    selected_ids = _validated_solution_ids(
        raw.get("selectedSolutionIds"),
        field="selectedSolutionIds",
    )
    selection = ReleaseSelection(
        release_id=expected_release_id,
        catalog_solution_ids=catalog_ids,
        selected_solution_ids=selected_ids,
        mode="partial" if partial else "final",
    )
    _validate_release_selection(selection)
    return selection


def reconcile_release_selections(
    reports: list[dict[str, Any]],
    *,
    expected_release_id: str,
) -> dict[str, Any]:
    """Validate that partial reports form one complete catalog-driven release."""
    if not reports:
        raise ValueError("at least one compact publish report is required")

    selections = [report.get("releaseSelection") for report in reports]
    if any(not isinstance(selection, dict) for selection in selections):
        raise ValueError("every report must contain releaseSelection metadata")
    first = selections[0]
    assert isinstance(first, dict)
    catalog_ids = _validated_solution_ids(
        first.get("catalogSolutionIds"),
        field="catalogSolutionIds",
    )
    combined: list[str] = []
    for selection in selections:
        assert isinstance(selection, dict)
        if selection.get("releaseId") != expected_release_id:
            raise ValueError("compact report release id mismatch")
        report_catalog = _validated_solution_ids(
            selection.get("catalogSolutionIds"),
            field="catalogSolutionIds",
        )
        if selection.get("catalogSolutionIdsSha256") != _solution_ids_sha256(
            report_catalog
        ):
            raise ValueError("compact report catalog solution id hash mismatch")
        if set(report_catalog) != set(catalog_ids):
            raise ValueError("compact reports do not declare the same release catalog")
        selected_ids = _validated_solution_ids(
            selection.get("selectedSolutionIds"),
            field="selectedSolutionIds",
        )
        if selection.get("selectedSolutionIdsSha256") != _solution_ids_sha256(
            selected_ids
        ):
            raise ValueError("compact report selected solution id hash mismatch")
        combined.extend(selected_ids)

    duplicate_ids = sorted({
        solution_id for solution_id in combined
        if combined.count(solution_id) > 1
    })
    if duplicate_ids:
        raise ValueError(f"solution ids occur in multiple compact reports: {duplicate_ids}")
    missing_ids = sorted(set(catalog_ids) - set(combined))
    unknown_ids = sorted(set(combined) - set(catalog_ids))
    if missing_ids or unknown_ids:
        raise ValueError(
            "compact report union does not match the complete release catalog; "
            f"missing={missing_ids}, unknown={unknown_ids}"
        )
    return {
        "releaseId": expected_release_id,
        "solutionCount": len(combined),
        "solutionIdsSha256": _solution_ids_sha256(combined),
    }


def expected_compact_blob_path(
    solution_id: str,
    *,
    cache_blob_directory: str = DEFAULT_COMPACT_BLOB_DIRECTORY,
) -> str:
    return solution_blob_path(
        solution_id,
        blob_directory=cache_blob_directory,
        suffix=COMPACT_CACHE_SUFFIX,
    )


def expected_compact_public_url(
    public_blob_host: str,
    solution_id: str,
    *,
    cache_blob_directory: str = DEFAULT_COMPACT_BLOB_DIRECTORY,
) -> str:
    return solution_public_url(
        public_blob_host,
        solution_id,
        blob_directory=cache_blob_directory,
        suffix=COMPACT_CACHE_SUFFIX,
    )


class _Catalog:
    def __init__(self) -> None:
        self.values: list[Any] = []
        self.index_by_key: dict[str, int] = {}

    def index(self, value: Any) -> int:
        key = json.dumps(value, ensure_ascii=False, sort_keys=True)
        existing = self.index_by_key.get(key)
        if existing is not None:
            return existing
        index = len(self.values)
        self.values.append(value)
        self.index_by_key[key] = index
        return index


def _metric_catalog_entry(metric: dict[str, Any]) -> MetricCatalogEntry:
    return [
        metric.get("metricId"),
        metric.get("unit"),
        metric.get("labelKey"),
        metric.get("formatHint"),
    ]


def _metric_from_catalog(
    row: CompactMetricRow,
    *,
    metric_catalog: list[MetricCatalogEntry],
    status_catalog: list[str],
    source_catalog: list[str],
    notes_catalog: list[str | None],
) -> dict[str, Any]:
    metric_index, value, status_index, source_index, notes_index = row[:5]
    metric_id, unit, label_key, format_hint = metric_catalog[metric_index]
    metric = {
        "metricId": metric_id,
        "value": value,
        "unit": unit,
        "status": status_catalog[status_index],
        "source": source_catalog[source_index],
        "notes": notes_catalog[notes_index],
        "labelKey": label_key,
        "formatHint": format_hint,
    }
    if len(row) > 5:
        metric["details"] = row[5]
    return metric


def to_compact_document(doc: dict[str, Any]) -> dict[str, Any]:
    metric_catalog = _Catalog()
    status_catalog = _Catalog()
    source_catalog = _Catalog()
    notes_catalog = _Catalog()
    geographies: dict[str, Any] = {}

    for level, scopes in (doc.get("geographies") or {}).items():
        if not isinstance(scopes, dict):
            continue
        compact_scopes: dict[str, Any] = {}
        for scope_id, scope in scopes.items():
            if not isinstance(scope, dict):
                continue
            compact_scope = {
                key: value for key, value in scope.items()
                if key != "metrics"
            }
            compact_metrics: list[CompactMetricRow] = []
            for metric in scope.get("metrics") or []:
                if not isinstance(metric, dict):
                    continue
                compact_row = [
                    metric_catalog.index(_metric_catalog_entry(metric)),
                    metric.get("value"),
                    status_catalog.index(metric.get("status")),
                    source_catalog.index(metric.get("source")),
                    notes_catalog.index(metric.get("notes")),
                ]
                if "details" in metric:
                    compact_row.append(metric.get("details"))
                compact_metrics.append(compact_row)
            compact_scope["metrics"] = compact_metrics
            compact_scopes[scope_id] = compact_scope
        geographies[level] = compact_scopes

    compact_document = {
        "format": COMPACT_METRICS_FORMAT,
        "solutionId": doc.get("solutionId"),
        "generatedAt": doc.get("generatedAt"),
        "metricCatalog": metric_catalog.values,
        "statusCatalog": status_catalog.values,
        "sourceCatalog": source_catalog.values,
        "notesCatalog": notes_catalog.values,
        "geographies": geographies,
    }
    if "primaryGeography" in doc:
        compact_document["primaryGeography"] = doc["primaryGeography"]
    if PROVENANCE_KEY in doc:
        compact_document[PROVENANCE_KEY] = doc[PROVENANCE_KEY]
        compact_document["metricsProvenanceSha256"] = hashlib.sha256(
            json.dumps(
                doc[PROVENANCE_KEY],
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
    for field in (
        "solutionRaster",
        "solutionInputSignature",
        "solutionCatalogBinding",
        "speciesCompleteness",
    ):
        if field in doc:
            compact_document[field] = doc[field]
    return compact_document


def is_compact_document(doc: dict[str, Any]) -> bool:
    return doc.get("format") == COMPACT_METRICS_FORMAT


def to_verbose_document(doc: dict[str, Any]) -> dict[str, Any]:
    if not is_compact_document(doc):
        return doc

    metric_catalog = doc.get("metricCatalog") or []
    status_catalog = doc.get("statusCatalog") or []
    source_catalog = doc.get("sourceCatalog") or []
    notes_catalog = doc.get("notesCatalog") or []
    geographies: dict[str, Any] = {}

    for level, scopes in (doc.get("geographies") or {}).items():
        if not isinstance(scopes, dict):
            continue
        verbose_scopes: dict[str, Any] = {}
        for scope_id, scope in scopes.items():
            if not isinstance(scope, dict):
                continue
            verbose_scope = {
                key: value for key, value in scope.items()
                if key != "metrics"
            }
            verbose_scope["metrics"] = [
                _metric_from_catalog(
                    row,
                    metric_catalog=metric_catalog,
                    status_catalog=status_catalog,
                    source_catalog=source_catalog,
                    notes_catalog=notes_catalog,
                )
                for row in scope.get("metrics") or []
            ]
            verbose_scopes[scope_id] = verbose_scope
        geographies[level] = verbose_scopes

    verbose_document = {
        "solutionId": doc.get("solutionId"),
        "generatedAt": doc.get("generatedAt"),
        "geographies": geographies,
    }
    if "primaryGeography" in doc:
        verbose_document["primaryGeography"] = doc["primaryGeography"]
    if PROVENANCE_KEY in doc:
        verbose_document[PROVENANCE_KEY] = doc[PROVENANCE_KEY]
    for field in (
        "solutionRaster",
        "solutionInputSignature",
        "solutionCatalogBinding",
        "speciesCompleteness",
    ):
        if field in doc:
            verbose_document[field] = doc[field]
    return verbose_document


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data/metrics/generated/nick-runs-2026-05-27"),
        help="Directory containing verbose publish-report.json and cache/.",
    )
    parser.add_argument(
        "--release-id",
        default=None,
        help="Use the immutable regular compact prefix for this explicit release id.",
    )
    parser.add_argument(
        "--solution-catalog",
        type=Path,
        default=None,
        help="Versioned solution-catalog-v1 contract (required with --release-id).",
    )
    parser.add_argument(
        "--release-selection",
        type=Path,
        default=None,
        help=(
            "JSON contract declaring releaseId, the complete catalogSolutionIds, "
            "and selectedSolutionIds."
        ),
    )
    parser.add_argument("--release-plan", type=Path, default=None)
    parser.add_argument(
        "--cache-policy",
        choices=("use-cache", "recompute-all"),
        default="use-cache",
    )
    parser.add_argument(
        "--partial-release",
        action="store_true",
        help=(
            "Compact an explicitly declared release subset. Requires --release-id "
            "and --release-selection."
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_COMPACT_OUTPUT_DIR,
        help=f"Directory to write compact cache files into (default: {DEFAULT_COMPACT_OUTPUT_DIR}).",
    )
    parser.add_argument(
        "--cache-blob-directory",
        default=DEFAULT_COMPACT_BLOB_DIRECTORY,
        help=(
            "Vercel Blob prefix recorded in the compact publish report "
            f"(default: {DEFAULT_COMPACT_BLOB_DIRECTORY})."
        ),
    )
    args = parser.parse_args(argv)
    if args.partial_release and not args.release_id:
        parser.error("--partial-release requires --release-id")
    if args.partial_release and args.release_selection is None:
        parser.error("--partial-release requires --release-selection")
    if args.release_selection is not None and not args.release_id:
        parser.error("--release-selection requires --release-id")
    if args.release_id and args.solution_catalog is None:
        parser.error("--release-id requires --solution-catalog")
    if args.release_plan is not None and not args.release_id:
        parser.error("--release-plan requires --release-id")
    if args.release_plan is not None and args.release_selection is not None:
        parser.error("--release-plan cannot be combined with --release-selection")
    return args


def _resolve_path(repo_root: Path, raw_path: str) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path
    return repo_root / path


def _validate_release_verbose_document(
    document: dict[str, Any],
    *,
    catalog: SolutionCatalog,
    solution_id: str,
) -> None:
    catalog_entry = catalog.by_id[solution_id]
    if document.get("solutionId") != solution_id:
        raise ValueError(f"verbose document solutionId mismatch for {solution_id!r}")
    try:
        validate_catalog_binding(
            document.get("solutionCatalogBinding"),
            catalog=catalog,
        )
    except SolutionCatalogError as exc:
        raise ValueError(
            f"verbose document {solution_id!r} has a stale catalog binding"
        ) from exc
    raster = document.get("solutionRaster")
    if not isinstance(raster, dict):
        raise ValueError(
            f"verbose document {solution_id!r} has no solution raster provenance"
        )
    if raster.get("solutionBasename") != catalog_entry.solution_basename:
        raise ValueError(
            f"verbose document {solution_id!r} solution basename mismatch"
        )
    if raster.get("sha256") != catalog_entry.raster_sha256:
        raise ValueError(
            f"verbose document {solution_id!r} raster SHA-256 mismatch"
        )
    input_signature = document.get("solutionInputSignature")
    if (
        not isinstance(input_signature, dict)
        or input_signature.get("format")
        not in {
            "solution-input-signature-v1",
            "solution-input-signature-v2",
            "solution-input-signature-v3",
        }
        or not isinstance(input_signature.get("sha256"), str)
        or len(input_signature["sha256"]) != 64
    ):
        raise ValueError(
            f"verbose document {solution_id!r} has invalid input signature"
        )
    issues = provenance_issues(
        document,
        expected_domain=catalog_entry.domain,
        expected_release_id=catalog.release_id,
    )
    if issues:
        raise ValueError(
            f"verbose document {solution_id!r} has invalid provenance: {issues[0]}"
        )
    provenance = document[PROVENANCE_KEY]
    completeness_issues = regular_artifact_completeness_issues(
        document,
        national_only=bool(
            provenance.get("generationConfig", {}).get("nationalOnly")
        ),
        domain=catalog_entry.domain,
        skip_species=False,
    )
    if completeness_issues:
        raise ValueError(
            f"verbose document {solution_id!r} is incomplete: "
            f"{completeness_issues[0]}"
        )


def convert_publish_report(
    *,
    input_dir: Path,
    output_dir: Path,
    repo_root: Path,
    cache_blob_directory: str,
    release_id: str | None = None,
    release_selection: ReleaseSelection | None = None,
    catalog_solution_ids: tuple[str, ...] | None = None,
    solution_catalog: SolutionCatalog | None = None,
    cache_policy: str = "use-cache",
) -> dict[str, Any]:
    input_report_path = input_dir / "publish-report.json"
    input_report = json.loads(input_report_path.read_text(encoding="utf-8"))
    input_entries = input_report.get("entries") or []
    input_ids = [str(entry.get("solutionId") or "").strip() for entry in input_entries]
    verbose_inputs: dict[str, tuple[Path, dict[str, Any]]] = {}
    if release_id:
        if solution_catalog is None:
            raise ValueError("release compact conversion requires the full solution catalog")
        if solution_catalog.release_id != release_id:
            raise ValueError(
                f"solution catalog has releaseId {solution_catalog.release_id!r}; "
                f"expected {release_id!r}"
            )
        catalog_solution_ids = solution_catalog.solution_ids
        source_catalog = input_report.get("solutionCatalog")
        if (
            not isinstance(source_catalog, dict)
            or source_catalog.get("releaseId") != solution_catalog.release_id
            or source_catalog.get("sha256") != solution_catalog.sha256
        ):
            raise ValueError(
                "source publish report solution catalog SHA does not match"
            )
        if any(not solution_id for solution_id in input_ids):
            raise ValueError("release publish report contains an entry without a solutionId")
        duplicate_ids = sorted({
            solution_id for solution_id in input_ids
            if input_ids.count(solution_id) > 1
        })
        if duplicate_ids:
            raise ValueError(
                f"release publish report contains duplicate solution ids: {duplicate_ids}"
            )
        if release_selection is None:
            if catalog_solution_ids is None:
                raise ValueError(
                    "release compact conversion requires a solution catalog"
                )
            if set(input_ids) != set(catalog_solution_ids):
                missing = sorted(set(catalog_solution_ids) - set(input_ids))
                unexpected = sorted(set(input_ids) - set(catalog_solution_ids))
                raise ValueError(
                    "final release inputs do not exactly match the solution catalog; "
                    f"missing={missing[:8]}, unexpected={unexpected[:8]}"
                )
            release_selection = ReleaseSelection(
                release_id=release_id,
                catalog_solution_ids=catalog_solution_ids,
                selected_solution_ids=tuple(input_ids),
                mode="final",
            )
        else:
            if release_selection.release_id != release_id:
                raise ValueError(
                    f"release selection has releaseId {release_selection.release_id!r}; "
                    f"expected {release_id!r}"
                )
            _validate_release_selection(release_selection)
            if (
                catalog_solution_ids is not None
                and set(release_selection.catalog_solution_ids)
                != set(catalog_solution_ids)
            ):
                raise ValueError(
                    "release selection catalog does not match --solution-catalog"
                )
            missing_ids = sorted(set(release_selection.selected_solution_ids) - set(input_ids))
            unknown_ids = sorted(set(input_ids) - set(release_selection.selected_solution_ids))
            if missing_ids or unknown_ids:
                raise ValueError(
                    "release publish report does not match selectedSolutionIds; "
                    f"missing={missing_ids}, unknown={unknown_ids}"
                )

        for entry in input_entries:
            solution_id = str(entry["solutionId"])
            verbose_path = _resolve_path(repo_root, str(entry.get("cachePath")))
            verbose_doc = json.loads(verbose_path.read_text(encoding="utf-8"))
            _validate_release_verbose_document(
                verbose_doc,
                catalog=solution_catalog,
                solution_id=solution_id,
            )
            verbose_inputs[solution_id] = (verbose_path, verbose_doc)

        bind_release_output(
            output_dir,
            catalog=solution_catalog,
            component="regular-compact",
        )

    output_cache_dir = output_dir / "cache"
    output_cache_dir.mkdir(parents=True, exist_ok=True)

    entries: list[dict[str, Any]] = []
    total_verbose_bytes = 0
    total_compact_bytes = 0

    for entry in input_entries:
        solution_id = str(entry.get("solutionId"))
        if solution_id in verbose_inputs:
            verbose_path, verbose_doc = verbose_inputs[solution_id]
        else:
            verbose_path = _resolve_path(repo_root, str(entry.get("cachePath")))
            verbose_doc = json.loads(verbose_path.read_text(encoding="utf-8"))
        compact_doc = to_compact_document(verbose_doc)
        compact_path = output_cache_dir / solution_artifact_name(
            solution_id,
            suffix=COMPACT_CACHE_SUFFIX,
        )
        resume_skipped = False
        if cache_policy == "use-cache" and compact_path.is_file():
            try:
                resume_skipped = (
                    json.loads(compact_path.read_text(encoding="utf-8"))
                    == compact_doc
                )
            except (OSError, json.JSONDecodeError):
                resume_skipped = False
        if not resume_skipped:
            compact_path.write_text(
                json.dumps(compact_doc, ensure_ascii=False, separators=(",", ":")) + "\n",
                encoding="utf-8",
                newline="\n",
            )

        verbose_bytes = verbose_path.stat().st_size
        compact_bytes = compact_path.stat().st_size
        total_verbose_bytes += verbose_bytes
        total_compact_bytes += compact_bytes
        entries.append({
            **entry,
            "artifactSha256": _file_sha256(compact_path),
            "cachePath": str(compact_path.relative_to(repo_root)),
            "expectedBlobPath": expected_compact_blob_path(
                solution_id,
                cache_blob_directory=cache_blob_directory,
            ),
            "expectedPublicUrl": expected_compact_public_url(
                input_report.get("publicBlobHost", ""),
                solution_id,
                cache_blob_directory=cache_blob_directory,
            ),
            "metricsFormat": COMPACT_METRICS_FORMAT,
            "verboseCachePath": str(verbose_path.relative_to(repo_root)),
            "verboseBytes": verbose_bytes,
            "compactBytes": compact_bytes,
            "compactRatio": round(compact_bytes / verbose_bytes, 4) if verbose_bytes else None,
            "resumeSkipped": resume_skipped,
        })

    output_report = {
        **input_report,
        "generatedAt": _utc_now_iso(),
        "sourcePublishReport": str(input_report_path.relative_to(repo_root)),
        "outputDir": str(output_dir),
        "cacheBlobDirectory": cache_blob_directory,
        "cachePolicy": cache_policy,
        "metricsFormat": COMPACT_METRICS_FORMAT,
        "compactSummary": {
            "verboseBytes": total_verbose_bytes,
            "compactBytes": total_compact_bytes,
            "compactRatio": round(total_compact_bytes / total_verbose_bytes, 4)
            if total_verbose_bytes else None,
        },
        "entries": entries,
    }
    if release_selection is not None:
        output_report["releaseSelection"] = release_selection.as_report_metadata()
    return output_report


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    solution_catalog = None
    if args.solution_catalog is not None:
        try:
            solution_catalog = load_solution_catalog(args.solution_catalog)
        except SolutionCatalogError as exc:
            raise SystemExit(f"[compact-metrics] ERROR: {exc}") from exc
        if solution_catalog.release_id != args.release_id:
            raise SystemExit(
                "[compact-metrics] ERROR: --release-id must exactly match "
                "solution catalog releaseId"
            )
        if args.release_plan is not None:
            args.cache_policy = release_plan_cache_policy(
                args.release_plan,
                catalog=solution_catalog,
            )
    release_selection = None
    if args.release_id:
        args.cache_blob_directory = load_release_config(
            args.release_id
        ).regular_compact_directory
        if args.output_dir == DEFAULT_COMPACT_OUTPUT_DIR:
            args.output_dir = (
                Path("data/metrics/generated/releases")
                / args.release_id
                / "regular/compact"
            )
    repo_root = find_repo_root()
    if args.release_plan is not None:
        assert solution_catalog is not None
        recompute_ids = load_release_plan(
            args.release_plan,
            catalog=solution_catalog,
            action="recompute",
        )
        input_report = json.loads(
            resolve_output_dir(repo_root, args.input_dir)
            .joinpath("publish-report.json")
            .read_text(encoding="utf-8")
        )
        input_ids = tuple(
            str(entry.get("solutionId"))
            for entry in input_report.get("entries") or []
        )
        if set(input_ids) != set(recompute_ids) or len(input_ids) != len(recompute_ids):
            raise SystemExit(
                "[compact-metrics] ERROR: input report does not match plan recompute IDs"
            )
        release_selection = ReleaseSelection(
            release_id=args.release_id,
            catalog_solution_ids=solution_catalog.solution_ids,
            selected_solution_ids=input_ids,
            mode="recompute",
        )
    else:
        release_selection = None
    if args.release_selection is not None:
        selection_path = _resolve_path(repo_root, str(args.release_selection))
        release_selection = load_release_selection(
            selection_path,
            expected_release_id=args.release_id,
            partial=args.partial_release,
        )
    input_dir = resolve_output_dir(repo_root, args.input_dir)
    output_dir = resolve_output_dir(repo_root, args.output_dir)
    started = time.time()

    report = convert_publish_report(
        input_dir=input_dir,
        output_dir=output_dir,
        repo_root=repo_root,
        cache_blob_directory=args.cache_blob_directory,
        release_id=args.release_id,
        release_selection=release_selection,
        catalog_solution_ids=(
            solution_catalog.solution_ids
            if solution_catalog is not None
            else None
        ),
        solution_catalog=solution_catalog,
        cache_policy=args.cache_policy,
    )
    report_path = output_dir / "publish-report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    summary = report.get("compactSummary") or {}
    print(f"[compact-metrics] wrote {len(report.get('entries') or [])} compact file(s)")
    print(f"[compact-metrics] report -> {report_path}")
    print(
        "[compact-metrics] bytes: "
        f"{summary.get('verboseBytes', 0):,} verbose -> "
        f"{summary.get('compactBytes', 0):,} compact "
        f"(ratio={summary.get('compactRatio')})"
    )
    print(f"[compact-metrics] done in {time.time() - started:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
