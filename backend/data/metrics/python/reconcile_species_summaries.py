"""Stage 3 species (national batch; derives the ten species summary metrics).
Reads: stage 2 metrics documents <metrics-dir>/cache/<id>.metrics.json, the species-goals catalog and compact sidecars (--species-goals-root, from run_species_goals_full_build.py), the pinned species metadata snapshot, and summary CSVs (cached under --cache-dir).
Writes: the same metrics documents, patched in place (or copied to <output-dir>/cache/ with --output-dir), and an optional --report JSON.
Next: stage 4 ecosystem (mec_compact.py).
Pipeline overview: metrics_pipeline/README.md

Step 3 (older numbering; stage 3 here): fill sparse-calculator species summaries from Calculator A sidecars.

Run after ``main.py`` (default ``--species-calculator sparse``) and
``run_species_goals_full_build.py``. For each land solution's detailed metrics
document under ``<metrics-dir>/cache/<id>.metrics.json``, replaces the
``derivation_needed`` species rows (#3, #21-#28, species groups protected) with
values derived from the species-goals catalog + compact sidecars and the
pinned species metadata snapshot, then stamps
``metricsProvenance.speciesSummaryReconciliation``. Non-species rows are left
untouched. No GeoTIFF and no network access is used.

See ``metrics_pipeline/species_summary_reconciliation.py`` for the contract.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

PIPELINE_DIR = Path(__file__).resolve().parent / "metrics_pipeline"
sys.path.insert(0, str(PIPELINE_DIR))

from console_encoding import use_utf8_console_streams  # noqa: E402
from local_io import (  # noqa: E402
    CACHE_SUFFIX,
    DEFAULT_CACHE_DIR,
    _write_json_atomic,
    cache_solution_path,
)
from metric_output import status_counts  # noqa: E402
from metrics_contract import PROVENANCE_KEY  # noqa: E402
from species_exception import SpeciesExceptionError, load_species_exception  # noqa: E402
from species_goals import GEOGRAPHY_LEVELS, SpeciesGoalsContractError  # noqa: E402
from species_pinned_metadata import default_pinned_metadata_path  # noqa: E402
from species_summary_reconciliation import (  # noqa: E402
    SpeciesSummaryReconciliationError,
    reconcile_solution_file,
    resolve_solution_coverage_filter,
)
from summary_metadata import SummaryMetadataError  # noqa: E402


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--metrics-dir",
        type=Path,
        required=True,
        help="main.py --output-dir; documents are read from <dir>/cache/.",
    )
    parser.add_argument(
        "--species-goals-root",
        type=Path,
        required=True,
        help="Calculator A --output-root holding species-goals/catalog and compact sidecars.",
    )
    parser.add_argument(
        "--pinned-metadata",
        type=Path,
        default=None,
        help=(
            "Pinned species metadata JSON (default: "
            "$METRICS_PINNED_SPECIES_METADATA_PATH or the repo cache path)."
        ),
    )
    parser.add_argument(
        "--solution-id",
        action="append",
        default=[],
        help="Reconcile only these solutions (repeatable). Default: every cache document.",
    )
    parser.add_argument(
        "--geography-level",
        action="append",
        choices=GEOGRAPHY_LEVELS,
        default=[],
        help=(
            "Reconcile only these levels (repeatable; national is always "
            "included). Default: every level in the document."
        ),
    )
    parser.add_argument(
        "--species-exception-contract",
        type=Path,
        default=None,
        help="Release species exception contract the sidecars were built with, if any.",
    )
    parser.add_argument(
        "--solution-manifest",
        type=Path,
        default=None,
        help=(
            "Runtime manifest / solution catalog JSON with a 'solutions' array "
            "carrying finderInputs. When given, each solution's species target "
            "policy is resolved exactly like main.py and verified against the "
            "sidecar targetPolicySha256. Required for per-species (EspRN) "
            "solutions whose targets cannot be recovered from compact rows."
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Write reconciled documents to <dir>/cache/ instead of in place.",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=(
            "Download cache holding each solution's summary CSV (main.py "
            f"--cache-dir; default: {DEFAULT_CACHE_DIR}). Species counts follow "
            "the summary CSV, as in main.py."
        ),
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Force re-download of summary CSVs even if cached.",
    )
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON report path.")
    return parser.parse_args(argv)


def _solution_entries(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    solutions = raw.get("solutions") if isinstance(raw, dict) else None
    if not isinstance(solutions, list):
        raise ValueError(f"{path} has no 'solutions' array")
    entries: dict[str, dict[str, Any]] = {}
    for entry in solutions:
        if not isinstance(entry, dict):
            continue
        solution_id = entry.get("id") or entry.get("solutionId")
        if isinstance(solution_id, str) and solution_id:
            entries[solution_id] = {"id": solution_id, **entry}
    return entries


def _solution_ids(metrics_dir: Path, requested: list[str]) -> list[str]:
    if requested:
        return sorted(set(requested))
    cache_dir = metrics_dir / "cache"
    return sorted(
        path.name.removesuffix(CACHE_SUFFIX)
        for path in cache_dir.glob(f"*{CACHE_SUFFIX}")
        if not path.name.startswith(".")
    )


def _solution_domain(path: Path) -> str | None:
    document = json.loads(path.read_text(encoding="utf-8"))
    provenance = document.get(PROVENANCE_KEY) if isinstance(document, dict) else None
    return provenance.get("solutionDomain") if isinstance(provenance, dict) else None


def _refresh_publish_report(metrics_dir: Path, solution_ids: list[str]) -> int:
    """Re-sync main.py's publish report with documents rewritten in place.

    The report pins each document's sha256 and species counts. Reconciling in
    place changes both, so without this the publisher rejects every land
    document ("local artifact checksum differs from publish inventory").
    """

    report_path = metrics_dir / "publish-report.json"
    if not solution_ids or not report_path.is_file():
        return 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    wanted = set(solution_ids)
    refreshed = 0
    for entry in report.get("entries") or []:
        solution_id = entry.get("solutionId")
        if solution_id not in wanted:
            continue
        path = cache_solution_path(metrics_dir, solution_id)
        content = path.read_bytes()
        document = json.loads(content.decode("utf-8"))
        completeness = document.get("speciesCompleteness") or {}
        national = (document.get("geographies") or {}).get("national") or {}
        national_metrics = [
            metric
            for scope in national.values()
            for metric in (scope or {}).get("metrics") or []
        ]
        entry["artifactSha256"] = hashlib.sha256(content).hexdigest()
        entry["nationalMetricStatusCounts"] = status_counts(national_metrics)
        for entry_key, completeness_key in (
            ("speciesExpected", "expected"),
            ("speciesAligned", "aligned"),
            ("speciesProcessed", "processed"),
        ):
            if completeness_key in completeness:
                entry[entry_key] = completeness[completeness_key]
        refreshed += 1
    _write_json_atomic(report_path, report)
    return refreshed


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    pinned_path = args.pinned_metadata or default_pinned_metadata_path()
    binding: dict[str, Any] | None = None
    if args.species_exception_contract is not None:
        try:
            binding = load_species_exception(args.species_exception_contract).binding
        except SpeciesExceptionError as exc:
            print(f"[species-summaries] ERROR: {exc}", file=sys.stderr)
            return 2

    try:
        solution_entries = _solution_entries(args.solution_manifest)
    except (OSError, ValueError) as exc:
        print(f"[species-summaries] ERROR: {exc}", file=sys.stderr)
        return 2
    solution_ids = _solution_ids(args.metrics_dir, args.solution_id)
    if not solution_ids:
        print(
            f"[species-summaries] ERROR: no metrics documents under {args.metrics_dir / 'cache'}",
            file=sys.stderr,
        )
        return 2
    results: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    for solution_id in solution_ids:
        source = cache_solution_path(args.metrics_dir, solution_id)
        try:
            if not source.is_file():
                raise SpeciesSummaryReconciliationError(f"metrics document is missing: {source}")
            domain = _solution_domain(source)
            if domain != "land" and not args.solution_id:
                # A full release directory also holds marine solutions, which
                # have no species summaries; only an explicit request for one
                # is an error.
                skipped.append({"solutionId": solution_id, "reason": f"domain={domain}"})
                print(f"[species-summaries] skipped {solution_id}: not a land solution")
                continue
            result = reconcile_solution_file(
                source,
                species_goals_root=args.species_goals_root,
                pinned_metadata_path=pinned_path,
                species_exception_binding=binding,
                coverage_species_filter=resolve_solution_coverage_filter(
                    solution_id,
                    solution_entries.get(solution_id),
                    args.cache_dir,
                    args.no_cache,
                ),
                levels=args.geography_level or None,
                solution_entry=solution_entries.get(solution_id),
                output_path=(
                    cache_solution_path(args.output_dir, solution_id)
                    if args.output_dir is not None
                    else None
                ),
            )
        except (
            OSError,
            SpeciesSummaryReconciliationError,
            SummaryMetadataError,
            SpeciesGoalsContractError,
            ValueError,
        ) as exc:
            failures.append({"solutionId": solution_id, "error": str(exc)})
            print(f"[species-summaries] FAILED {solution_id}: {exc}", file=sys.stderr)
            continue
        results.append(result)
        print(
            f"[species-summaries] {solution_id}: patched "
            f"{result['patchedMetricRows']} species row(s) "
            f"(policy={result['targetPolicyKind']}, "
            f"{result['targetPolicyVerification']})"
        )
    refreshed = 0
    if args.output_dir is None:
        refreshed = _refresh_publish_report(
            args.metrics_dir, [result["solutionId"] for result in results]
        )
    report = {
        "results": results,
        "skipped": skipped,
        "failures": failures,
        "publishReportEntriesRefreshed": refreshed,
    }
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"[species-summaries] done: {len(results)} reconciled, {len(skipped)} skipped, "
        f"{len(failures)} failed; {refreshed} publish-report entries refreshed"
    )
    return 2 if failures else 0


if __name__ == "__main__":
    use_utf8_console_streams()
    raise SystemExit(main())
