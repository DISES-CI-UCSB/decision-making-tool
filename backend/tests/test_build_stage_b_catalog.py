from __future__ import annotations

import base64
import hashlib
import json
from collections import Counter
from pathlib import Path

from scripts import build_stage_b_catalog as stage_b

VERCEL = stage_b.VERCEL_HOST
GCS = stage_b.PUBLIC_BASE


def test_stage_b_paths_for_catalog_3_8_0_do_not_touch_3_7_1() -> None:
    assert stage_b.stage_b_key("catalog-releases/3.8.0/catalog-release-index.json") == (
        "catalog-releases/3.8.0-stage-b/catalog-release-index.json"
    )
    assert stage_b.stage_b_key("releases/catalog-v3-8-0/manifest.json") == (
        "releases/catalog-v3-8-0-stage-b/manifest.json"
    )
    assert stage_b.stage_b_key("releases/sirap-2026-12-08-v8/manifest.json") == (
        "releases/sirap-2026-12-08-v8-stage-b/manifest.json"
    )
    # The 3.7.1 run started from Stage A folders, which keep their old Stage B names.
    assert stage_b.stage_b_key("catalog-releases/3.7.1-test-site-stage-a/catalog-release-index.json") == (
        "catalog-releases/3.7.1-test-site-stage-b/catalog-release-index.json"
    )


def test_rewrite_moves_vercel_addresses_and_repoints_rewritten_json() -> None:
    text = json.dumps(
        {
            "batches": [
                {"manifestUrl": f"{VERCEL}/releases/catalog-v3-8-0/manifest.json"},
                {"manifestUrl": f"{VERCEL}/releases/sirap-2026-12-08-v8/manifest.json"},
            ],
            "raster": f"{VERCEL}/releases/catalog-v3-8-0/solutions/a.tif?download=1",
        }
    )
    new_keys = {
        "releases/catalog-v3-8-0/manifest.json": "releases/catalog-v3-8-0-stage-b/manifest.json",
        "releases/sirap-2026-12-08-v8/manifest.json": "releases/sirap-2026-12-08-v8-stage-b/manifest.json",
    }
    counts: Counter = Counter()

    output = json.loads(stage_b.rewrite_text(text, new_keys, counts))

    assert output["batches"][0]["manifestUrl"] == f"{GCS}/releases/catalog-v3-8-0-stage-b/manifest.json"
    assert output["batches"][1]["manifestUrl"] == f"{GCS}/releases/sirap-2026-12-08-v8-stage-b/manifest.json"
    assert output["raster"] == f"{GCS}/releases/catalog-v3-8-0/solutions/a.tif?download=1"
    assert counts == Counter({"vercel addresses moved": 3, "json references repointed": 2})


def test_finished_index_takes_the_release_id_argument() -> None:
    finished = json.loads(
        stage_b.finish_release_index('{"releaseId": "catalog-v3-8-0", "catalogVersion": "3.8.0"}', 4, "catalog-v3-8-0-stage-b")
    )
    assert finished["releaseId"] == "catalog-v3-8-0-stage-b"
    assert finished["catalogVersion"] == "3.8.0"
    assert finished["stageB"] == {"publicBucket": stage_b.PUBLIC_BUCKET, "rewrittenFileCount": 4}


def test_local_copies_stand_in_only_when_their_md5_matches_the_bucket(tmp_path: Path) -> None:
    local = tmp_path / "data" / "goals.json"
    local.parent.mkdir(parents=True)
    local.write_bytes(b'{"goals": []}')
    record = tmp_path / "national-gcs.json"
    record.write_text(
        json.dumps(
            {
                "objects": [
                    {"key": "releases/catalog-v3-8-0/goals/v4/a.goals.json", "local": "data\\goals.json", "bucket": "public"},
                    {"key": "releases/catalog-v3-8-0/solutions/a.tif", "local": "data\\a.tif", "bucket": "public"},
                ]
            }
        ),
        encoding="utf-8",
    )

    copies = stage_b.load_local_copies([record], tmp_path)

    assert copies == {"releases/catalog-v3-8-0/goals/v4/a.goals.json": tmp_path / "data" / "goals.json"}
    store = stage_b.DocumentStore(bucket=None, listing={}, work_dir=tmp_path / "work", local_copies=copies)  # type: ignore[arg-type]
    matching = base64.b64encode(hashlib.md5(b'{"goals": []}').digest()).decode()
    assert store.local_bytes_matching("releases/catalog-v3-8-0/goals/v4/a.goals.json", matching) == b'{"goals": []}'
    assert store.local_bytes_matching("releases/catalog-v3-8-0/goals/v4/a.goals.json", "stale-md5") is None
    assert store.local_bytes_matching("releases/catalog-v3-8-0/other.json", matching) is None
