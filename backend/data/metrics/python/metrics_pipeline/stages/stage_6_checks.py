"""Stage 6 checks: read-only gates on the computed documents, before assembling.

National: inspect_metrics.py (document validation) and check_species_summaries.py (species totals, 8,123 expected with --solution-manifest).
SIRAP (regional): sirap_release/main.py --validate on the assembled release.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "inspect", "national", "PIPE/inspect_metrics.py",
        reads="<output-dir>/publish-report.json and the documents under <output-dir>/cache/ (default data/metrics/generated/tier1)",
        writes="nothing on disk; prints a summary, exit 1 if any document fails",
    ),
    Step(
        "species-check", "national", "PY/check_species_summaries.py",
        reads="metrics documents (files or directories, verbose or compact); with --solution-manifest and --species-goals-root also each scenario's summary CSV",
        writes="optional --report JSON; exit 1 if any document fails",
        note="3.8.0 ran it on regular/verbose and regular/compact with --solution-manifest (summaryCsvGate).",
    ),
    Step(
        "validate", "sirap", "PY/sirap_release/main.py",
        reads="an assembled SIRAP release folder, passed as: -- --validate <release-root>",
        writes="nothing",
        note="Same script as the stage 7 assemble step; the --validate flag selects the check.",
        needs_pythonpath=True,
    ),
]

if __name__ == "__main__":
    sys.exit(run_stage("Stage 6 checks", __doc__, STEPS))
