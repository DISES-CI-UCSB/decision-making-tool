"""Stage 2 core: compute the metrics of every scope (one AOI in one scenario).

main.py writes one verbose metrics document per scenario; the national batch runs it in chunks and merges them.
In the SIRAP (regional) batch the species pass runs inside this stage, so stage 3 has no script there.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "core", "national", "PIPE/main.py",
        reads="scenario manifest (--manifest-url), solution catalog, release plan, species exception contract; scenario rasters, layers and AOI boundaries are downloaded into --cache-dir",
        writes="<output-dir>/cache/<solutionId>.metrics.json and <output-dir>/publish-report.json",
        note="Pass both --output-dir and --cache-dir: both defaults point into the shared junctions. 3.8.0 ran 8 workers (--chunk-count 8 --chunk-index i) with --release-id catalog-v3-8-0.",
    ),
    Step(
        "merge", "national", "PIPE/merge_release_workers.py",
        reads="solution catalog, release plan and the worker output directories (--worker-output, repeated)",
        writes="<output-dir>/cache/<solutionId>.metrics.json and a merged publish-report.json",
        note="Only after main.py ran with --chunk-count above 1. Fails closed on overlap or gaps.",
    ),
    Step(
        "core", "sirap", "PIPE/main.py",
        reads="regional packet manifest (--manifest-url file:///...); every packet asset is downloaded into --cache-dir and checked against its sha256",
        writes="<output-dir>/cache/<solutionId>.metrics.json, publish-report.json and, with --species-goals-output-dir, species-goals sidecars",
        note="3.8.0 exported METRICS_BOUNDARY_FANOUT=grouped and PYTHONUTF8=1 first; this wrapper sets neither.",
    ),
]

if __name__ == "__main__":
    sys.exit(run_stage("Stage 2 core", __doc__, STEPS))
