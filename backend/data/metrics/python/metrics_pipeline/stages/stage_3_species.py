"""Stage 3 species: fill the species metrics and write the species coverage breakdown files (national batch).

Order: goals files first, then the species-goals breakdown (it reads the goals files and the stage 2 documents), then reconcile (it reads the breakdown and patches the stage 2 documents).
SIRAP (regional): done in stage 2.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "goals", "national", "PIPE/conservation_goals.py",
        reads="scenario manifest (--manifest-file or --manifest-url) and each scenario's summary CSV plus the species lookup CSV (downloaded into --cache-dir)",
        writes="<output-dir>/cache/<solutionId>.goals.json and <output-dir>/goals-publish-report.json",
        note="3.8.0 ran this as launcher step 2, before the breakdown. The exact 3.8.0 flags are not recorded (only logs/step2-goals.log).",
    ),
    Step(
        "breakdown", "national", "PY/run_species_goals_full_build.py",
        reads="goals files (--goals-dir), stage 2 documents (--release-cache), summary CSVs, species exception, solution catalog, the 5 Calculator A matrices, the terrestrial template and the published parity release",
        writes="<output-root>/catalog/v1/catalog.json and <output-root>/compact/v1/<solutionId>/<level>.json (+ .complete.json), species-goals-full-build-report.json",
        note="Needs 60 GiB free disk. 3.8.0 took 5 h 46 m with --workers 8. Requires the goals step first (code: --goals-dir is read per scenario).",
    ),
    Step(
        "reconcile", "national", "PY/reconcile_species_summaries.py",
        reads="stage 2 documents (--metrics-dir), species-goals breakdown (--species-goals-root), pinned species metadata, summary CSVs, species exception contract",
        writes="the same documents patched in place (or <output-dir>/cache with --output-dir) and an optional --report JSON",
        note="Patches only derivation_needed rows, so a second run changes nothing.",
    ),
]
EMPTY = {"sirap": "the species pass runs inside stage 2 (main.py --species-goals-output-dir); run stage_2_core.py --batch sirap"}

if __name__ == "__main__":
    sys.exit(run_stage("Stage 3 species", __doc__, STEPS, EMPTY))
