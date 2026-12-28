"""Stage 5 compact: shrink the verbose metrics documents into the compact files the app downloads (national batch).

SIRAP (regional): done inside sirap_release/main.py, which is stage 7.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "compact", "national", "PIPE/compact_metrics.py",
        reads="<input-dir>/publish-report.json and the verbose documents <input-dir>/cache/<solutionId>.metrics.json; optional solution catalog and release plan",
        writes="<output-dir>/cache/<solutionId>.metrics.compact.json and <output-dir>/publish-report.json",
        note="Pass --output-dir: the code default is a stale May 2026 folder name. 3.8.0: 172 files in 518 s.",
    ),
]
EMPTY = {"sirap": "compact files are made inside stage 7 (sirap_release/main.py); run stage_7_assemble.py --batch sirap"}

if __name__ == "__main__":
    sys.exit(run_stage("Stage 5 compact", __doc__, STEPS, EMPTY))
