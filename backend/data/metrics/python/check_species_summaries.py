"""Post-run check: are the ten species summary metrics plausible?

Run after step 3 (``reconcile_species_summaries.py``), on the regular metrics
documents the run produced (detailed ``<output-dir>/cache/*.metrics.json``, or
compact documents after step 6). Pass one or more files or directories;
directories are searched recursively and non-metrics JSON is ignored.

    python check_species_summaries.py <output-dir>/cache --report species-check.json

Exits 1 if any document fails, 0 otherwise. See
``metrics_pipeline/species_summary_checks.py`` for the exact checks. This
complements ``verify_artifacts.py`` (which proves step 3 ran and the published
files match local ones): it proves the values step 3 wrote make sense.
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

_MAX_ISSUES_PRINTED_PER_DOCUMENT = 10


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+", type=Path, help="Metrics files or directories.")
    parser.add_argument("--report", type=Path, default=None, help="Write a JSON report here.")
    args = parser.parse_args(argv)

    results = check_paths(args.paths)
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
