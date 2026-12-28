"""Stage 6 checks (national batch; species summary checks and the summary-CSV species-total gate).
Reads: metrics documents (files or directories, detailed or compact); with --solution-manifest and --species-goals-root, also each scenario's summary CSV (cached under --cache-dir).
Writes: optional --report JSON; exits 1 if any document fails.
Next: stage 7 assemble (assemble_solution_release.py).
Pipeline overview: metrics_pipeline/README.md

Post-run check: are the ten species summary metrics plausible?

Run after step 3 (older numbering; ``reconcile_species_summaries.py``, stage 3 here), on the regular metrics
documents the run produced (detailed ``<output-dir>/cache/*.metrics.json``, or
compact documents after step 6). Pass one or more files or directories;
directories are searched recursively and non-metrics JSON is ignored.

    python check_species_summaries.py <output-dir>/cache --report species-check.json

Exits 1 if any document fails, 0 otherwise. See
``metrics_pipeline/species_summary_checks.py`` for the exact checks. This
complements ``verify_artifacts.py`` (which proves step 3 ran and the published
files match local ones): it proves the values step 3 wrote make sense.

Release gate (UCS-410): pass ``--solution-manifest`` (the manifest step 3
reconciled with) to also check every land document against its own summary
CSV. The national species total of #2 must equal the CSV's species minus rows
with total range 0 km2, and #28 must divide by that same total in every scope,
never by the species catalog count (8,300). See
``metrics_pipeline/species_summary_csv_gate.py``. A release run must pass it:

    python check_species_summaries.py <output-dir>/cache
        --solution-manifest <manifest.json> --species-goals-root <calc-a-root>
        --report species-check.json

It also fails a solution whose summary CSV lists a species with a nonzero
range that has no species matrix in the species-goals catalog.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PIPELINE_DIR = Path(__file__).resolve().parent / "metrics_pipeline"
sys.path.insert(0, str(PIPELINE_DIR))

from console_encoding import use_utf8_console_streams  # noqa: E402
from species_summary_checks import check_paths  # noqa: E402
from local_io import DEFAULT_CACHE_DIR  # noqa: E402

_MAX_ISSUES_PRINTED_PER_DOCUMENT = 10


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+", type=Path, help="Metrics files or directories.")
    parser.add_argument("--report", type=Path, default=None, help="Write a JSON report here.")
    parser.add_argument(
        "--solution-manifest",
        type=Path,
        default=None,
        help=(
            "Runtime manifest / solution catalog JSON with a 'solutions' array "
            "carrying each solution's metadataUrl (the one step 3 reconciled "
            "with). Turns on the summary-CSV release gate."
        ),
    )
    parser.add_argument(
        "--species-goals-root",
        type=Path,
        default=None,
        help=(
            "Calculator A --output-root (as for reconcile_species_summaries.py). "
            "Required with --solution-manifest: every summary-CSV species with a "
            "nonzero range must have a species matrix in its catalog."
        ),
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=f"Download cache holding the summary CSVs (default: {DEFAULT_CACHE_DIR}).",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Force re-download of summary CSVs even if cached.",
    )
    args = parser.parse_args(argv)

    if args.solution_manifest is None:
        results = check_paths(args.paths)
        print(
            "[species-check] summary-CSV gate NOT run (no --solution-manifest): species "
            "totals were not compared with the summary CSVs; this is not a release check"
        )
    else:
        # Imported only for a gate run: it pulls in the summary-CSV readers.
        from species_summary_csv_gate import (
            check_paths_with_summary_csvs,
            load_matrix_species,
            load_solution_entries,
        )

        if args.species_goals_root is None:
            print(
                "[species-check] ERROR: --solution-manifest needs --species-goals-root "
                "to check that every summary-CSV species has a species matrix",
                file=sys.stderr,
            )
            return 1
        try:
            entries = load_solution_entries(args.solution_manifest)
            matrix_species = load_matrix_species(args.species_goals_root)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"[species-check] ERROR: {exc}", file=sys.stderr)
            return 1
        results = check_paths_with_summary_csvs(
            args.paths, entries, args.cache_dir, args.no_cache,
            matrix_species=matrix_species,
        )
    checked = [r for r in results if r.skipped is None]
    failed = [r for r in checked if not r.ok]
    skipped = [r for r in results if r.skipped is not None]

    for result in failed:
        print(f"[species-check] FAIL {result.solution_id or result.path}: {len(result.issues)} issue(s)")
        for issue in result.issues[:_MAX_ISSUES_PRINTED_PER_DOCUMENT]:
            print(f"[species-check]   - {issue}")
        if len(result.issues) > _MAX_ISSUES_PRINTED_PER_DOCUMENT:
            print(
                f"[species-check]   ... and "
                f"{len(result.issues) - _MAX_ISSUES_PRINTED_PER_DOCUMENT} more (see --report)"
            )
    print(
        f"[species-check] {len(checked)} document(s) checked, {len(failed)} failed, "
        f"{len(skipped)} skipped, {sum(r.scopes_checked for r in checked):,} scope(s) checked"
    )
    if not results:
        print("[species-check] ERROR: no regular metrics documents found", file=sys.stderr)
        return 1

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(
                {
                    "format": "species-summary-check-report-v1",
                    "summaryCsvGate": args.solution_manifest is not None,
                    "checked": len(checked),
                    "failed": len(failed),
                    "skipped": len(skipped),
                    "documents": [
                        {
                            "path": r.path,
                            "solutionId": r.solution_id,
                            "ok": r.ok,
                            "skipped": r.skipped,
                            "scopesChecked": r.scopes_checked,
                            "issues": r.issues,
                        }
                        for r in results
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return 1 if failed else 0


if __name__ == "__main__":
    use_utf8_console_streams()
    raise SystemExit(main())
