"""Stage 1 plan: decide which scenarios of the batch to compute.

National: plan_solution_release.py turns the solution catalog (the 172 scenarios) into a release plan.
SIRAP (regional): prepare_packet_manifest.py upgrades a regional packet manifest.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "plan", "national", "PIPE/plan_solution_release.py",
        reads="solution catalog (--catalog), optional baseline catalog and input-signature inventories",
        writes="release plan JSON (--output; default data/metrics/generated/solution-release-plan.json, inside the shared junction)",
        note="Always pass --output. 3.8.0 has a release-plan.json but no recorded launcher for it. main.py treats the plan as an optional filter (--release-plan).",
    ),
    Step(
        "packet-manifest", "sirap", "PY/sirap_release/prepare_packet_manifest.py",
        reads="a retained regional packet manifest (--input-manifest) plus 6 hand-placed source files (regional carbon, land cover and legend, species lookup, national RUNAP and legend)",
        writes="--output-manifest (sirap-approved-packet-manifest-v2)",
        note="The 3.8.0 SIRAP run did not run this: it copied the existing v6 packet manifests (see check_inputs.py --packet-manifest-dir).",
    ),
]

if __name__ == "__main__":
    sys.exit(run_stage("Stage 1 plan", __doc__, STEPS))
