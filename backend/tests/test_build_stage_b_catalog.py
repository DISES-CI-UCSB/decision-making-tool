from __future__ import annotations

import base64
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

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


class FakeBlob:
    """The parts of storage.Blob that upload() uses. Like GCS, its MD5 covers the stored bytes."""

    def __init__(self, objects: dict[str, FakeBlob], name: str) -> None:
        self.objects = objects
        self.name = name
        self.stored = b""
        self.content_encoding: str | None = None
        self.cache_control: str | None = None

    @property
    def md5_hash(self) -> str:
        return base64.b64encode(hashlib.md5(self.stored).digest()).decode()

    def download_as_bytes(self, timeout: int) -> bytes:
        return gzip.decompress(self.stored) if self.content_encoding == "gzip" else self.stored

    def upload_from_string(self, data: bytes, content_type: str, if_generation_match: int, timeout: int) -> None:
        assert if_generation_match == 0 and self.name not in self.objects
        self.stored = data
        self.objects[self.name] = self


class FakeBucket:
    def __init__(self) -> None:
        self.objects: dict[str, FakeBlob] = {}

    def get(self) -> FakeBucket:
        return self

    def get_blob(self, name: str) -> FakeBlob | None:
        return self.objects.get(name)

    def blob(self, name: str, chunk_size: int) -> FakeBlob:
        return FakeBlob(self.objects, name)


def test_upload_stores_json_gzipped_and_accepts_only_the_same_json_again() -> None:
    bucket = FakeBucket()
    data = json.dumps({"solutions": ["abarema_adenophora"] * 1000}).encode()

    assert stage_b.upload(bucket, "releases/x/manifest.json", data) == "uploaded"  # type: ignore[arg-type]

    stored = bucket.objects["releases/x/manifest.json"]
    assert stored.content_encoding == "gzip"
    assert len(stored.stored) < len(data) / 10
    assert gzip.decompress(stored.stored) == data
    # Another zlib build compresses to other bytes; the JSON is still the same.
    stored.stored = gzip.compress(data, compresslevel=1, mtime=1)
    assert stage_b.upload(bucket, "releases/x/manifest.json", data) == "already present"  # type: ignore[arg-type]
    with pytest.raises(stage_b.StageBError, match="refusing to overwrite"):
        stage_b.upload(bucket, "releases/x/manifest.json", b"{}")  # type: ignore[arg-type]


def test_upload_accepts_the_same_json_published_plain_before_gzip() -> None:
    bucket = FakeBucket()
    plain = FakeBlob(bucket.objects, "releases/x/manifest.json")
    plain.stored = b'{"solutions": []}'
    bucket.objects[plain.name] = plain

    assert stage_b.upload(bucket, plain.name, b'{"solutions": []}') == "already present"  # type: ignore[arg-type]
    with pytest.raises(stage_b.StageBError, match="refusing to overwrite"):
        stage_b.upload(bucket, plain.name, b'{"solutions": [1]}')  # type: ignore[arg-type]
