"""Stage 7 assemble: gather the checked artifacts of a batch into one release folder with its inventory.

National: assemble_solution_release.py. SIRAP (regional): sirap_release/main.py builds the catalog, manifest and inventory and makes the compact files.
Stage 8 compare is not built, so there is no stage_8 file.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "assemble", "national", "PIPE/assemble_solution_release.py",
        reads="solution catalog (--catalog), release plan, recomputed artifacts under the release root, reused artifacts from --baseline-root via --baseline-inventory",
        writes="<release-root> (default data/metrics/generated/releases/<releaseId>): release-artifact-inventory.json, release-publish-summary.json, publish-report.json; no upload",
        note="3.8.0 national was NOT assembled with this script: its manifest, catalog release index and upload plans came from untracked run-local tools (catalog-v3-8-0/tools/build_publish_plans.py).",
    ),
    Step(
        "assemble", "sirap", "PY/sirap_release/main.py",
        reads="--sidecar-root (stage 2 documents), --packet-manifest (repeat, the 56 scenarios), --species-goals-root, --mec-root, --mec-national-denominator",
        writes="<output-root>/<release-id>/ with catalog.json, manifest.json, release-artifact-inventory.json, compact, species-goals and MEC artifacts",
        note="Argparse defaults for --release-id, --catalog-version and --generated-at are stale: pass all three. 3.8.0 set PYTHONPATH to PY and PIPE, as this wrapper does.",
        needs_pythonpath=True,
    ),
]

if __name__ == "__main__":
    sys.exit(run_stage("Stage 7 assemble", __doc__, STEPS))
