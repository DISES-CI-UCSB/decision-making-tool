"""Stage 10 verify: re-read what was published and compare it with the local files (national batch).

SIRAP (regional): verification is part of sirap_release/publish.py (stage 9), which writes remote-verification.json.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "verify", "national", "PIPE/verify_artifacts.py",
        reads="a publish report (positional argument), the local files it lists and the public URL of each entry",
        writes="optional --output JSON (metric-artifact-verification-v1), the same JSON on stdout",
        note="Read-only against the remote store.",
    ),
]
EMPTY = {"sirap": "verification is done by stage 9 (sirap_release/publish.py writes remote-verification.json); verify_artifacts.py on SIRAP is not confirmed"}

if __name__ == "__main__":
    sys.exit(run_stage("Stage 10 verify", __doc__, STEPS, EMPTY))
