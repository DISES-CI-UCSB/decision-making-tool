"""Stage 9 publish: upload the assembled release (this changes remote stores).

National: publish.py (Vercel Blob). SIRAP (regional): sirap_release/publish.py and the Mesa shard publisher.
Every step here refuses to start when nothing follows --, so it cannot run by accident; read its flags with -- --help.
"""

from __future__ import annotations

import sys

from stage_runner import Step, run_stage

STEPS = [
    Step(
        "publish", "national", "PIPE/publish.py",
        reads="<output-dir>/publish-report.json (or --report) and the local files it lists; BLOB_READ_WRITE_TOKEN from .env.local; needs the vercel CLI on PATH",
        writes="objects in Vercel Blob through the Vercel CLI (nothing with --dry-run)",
        note="Runs the stage 6 inspection first unless --skip-inspect. In 3.8.0 species goals and the whole GCS upload used untracked run-local upload tools instead.",
        refuse_without_flags=True,
    ),
    Step(
        "publish", "sirap", "PY/sirap_release/publish.py",
        reads="--release-root (validated first) and BLOB_READ_WRITE_TOKEN from the environment or <repo-root>/.env.local",
        writes="objects in Vercel Blob, then <release-root>/remote-verification.json after re-downloading and hashing every uploaded byte",
        note="This also verifies the upload (the SIRAP counterpart of stage 10).",
        needs_pythonpath=True,
        refuse_without_flags=True,
    ),
    Step(
        "mesa-publish", "sirap", "PY/scripts/publish_sirap_mesa_ecosystem_coverage.py",
        reads="<output-root>/publish/ Mesa shards from stage 4 and the live manifest of --release-id",
        writes="with --upload, missing shards in Vercel Blob; with --manifest, the live manifest patched with precomputedMetricUrls.mesaEcosystemByGeography",
        note="Needs one of --dry-run, --upload, --manifest, --all.",
        refuse_without_flags=True,
    ),
]

if __name__ == "__main__":
    sys.exit(run_stage("Stage 9 publish", __doc__, STEPS))
