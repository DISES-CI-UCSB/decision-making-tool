"""Stage 4 ecosystem: ecosystem coverage breakdown files (MEC, and Mesa for the SIRAP batch).

National: mec_compact.py. SIRAP (regional): mec_compact.py per region, the Colombia-wide MEC denominator, and the Mesa ecosystem coverage run.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "mec", "national", "PIPE/mec_compact.py",
        reads="scenario manifest (--manifest-url), solution catalog and release plan, scenario rasters, MEC raster, crosswalk, provenance and AOI boundaries (downloaded into --cache-dir)",
        writes="<output-dir>/cache/<solutionId>/<level>.mec.compact.json and <output-dir>/publish-report.json",
        note="3.8.0: 1,008 files (168 land scenarios x 6 levels). Default --output-dir is data/metrics/generated/mec (shared junction): pass --output-dir.",
    ),
    Step(
        "mec", "sirap", "PIPE/mec_compact.py",
        reads="regional packet manifest (--manifest-url), MEC raster, crosswalk, provenance, scenario rasters and AOI boundaries",
        writes="<output-dir>/cache/<solutionId>/<level>.mec.compact.json and publish-report.json",
        note="Run once per region (eje-cafetero, orinoquia).",
    ),
    Step(
        "national-denominator", "sirap", "PIPE/mec_national_denominator.py",
        reads="MEC composite raster, crosswalk, provenance and the national boundary",
        writes="--output (national-denominator.mec.json): Colombia-wide MEC class areas for --release-id",
        note="Read by stage 7 (sirap_release/main.py --mec-national-denominator).",
    ),
    Step(
        "mesa", "sirap", "PY/scripts/run_sirap_mesa_ecosystem_coverage.py",
        reads="SIRAP release manifest (--manifest-url), scenario rasters (--local-tif-dir), the national summary CSV with 417 Mesa rows, packet sources, the Mesa catalog CSV and the boundary cache",
        writes="<output-root>/publish/<solutionId>/<level>.mesa-ecosystem-coverage.compact.json and STATUS.json",
        note="Code defaults are stale (--release-id sirap-2026-09-09-v7-endemic, inputs under ~/Downloads): 3.8.0 passed five input flags explicitly.",
    ),
]

if __name__ == "__main__":
    sys.exit(run_stage("Stage 4 ecosystem", __doc__, STEPS))
