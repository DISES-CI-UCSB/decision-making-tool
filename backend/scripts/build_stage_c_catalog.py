"""Publish a Stage C Runtime Catalog release: a Stage B release whose manifests are small.

A Stage B national batch manifest (for example releases/catalog-v3-8-0-test-site-stage-b/manifest.json)
is about 69 MB, and about 99% of that is solutions[].finderInputs.structuredTargets. Each solution carries
its own copy of its target lists: 8,123 species rows for a 17% or 30% species target, about 8,000 rows
for national responsibility, and hundreds of ecosystem rows. Across the 172 national solutions there
are only 16 distinct lists.

Stage C changes how the manifests are stored, not what they say:

* Target lists are stored once. Each batch manifest gets a top-level "targetSets" object
  ({id: list}), and every non-empty list in a solution's structuredTargets is replaced by an entry in
  structuredTargets.targetSetIds ({field: id}). An ID is "<field>-<first 12 hex chars of the list's
  SHA-256>", so the same list always gets the same ID. The web app expands the IDs back into lists
  when it loads a batch (LayerManifestService). Empty lists stay inline.
* Every file is uploaded gzip-compressed (Content-Encoding: gzip). The bucket sends compressed bytes
  to browsers and decompresses for clients that do not accept gzip.
* The species manifest the national manifest names is copied the same way, compressed, because the
  app preloads it when a solution opens.

Every other file (metrics, goals, rasters, GeoJSON, private files) keeps its Stage B address. A Stage C object's key is its Stage B key with "-stage-b" at the end of the parent folder replaced by
"-<suffix>" (default "stage-c"); a parent folder without it gets "-<suffix>" appended. The release
index follows the same rule: catalog-releases/3.8.0-test-site-stage-b/ becomes
catalog-releases/3.8.0-test-site-stage-c/.

--goals-dir publishes new goals files with the release (Stage D, UCS-241): each <solutionId>.goals.json
in the folder is uploaded beside the Stage B file it replaces (goals/v4-stage-b/ becomes
goals/v4-<suffix>/) and the manifest names the new address. Start Stage D from the Stage B index too,
with --suffix stage-d. The files come from metrics_pipeline/conservation_goals.py.

--regional-dir publishes new ecosystem files for the regional (SIRAP) scenarios (UCS-241). The folder
holds mec/<solutionId>/<level>.mec.compact.json and
mesa/<solutionId>/<level>.mesa-ecosystem-coverage.compact.json for every regional solution and level.
Regional files are private, so they go to the private bucket, uncompressed like the files they replace.
The GTIC API signs only files its catalog release index lists: set DMT_CATALOG_RELEASE_INDEX_URL in
backend/Dockerfile to the new index and deploy the API, or the app gets 404 for these files.

Before anything is uploaded, every rewritten manifest is expanded back and compared with its Stage B
source. The only allowed differences are the species manifest address and the addresses of the files in
--goals-dir and --regional-dir. Nothing is overwritten or
deleted: uploads use if_generation_match=0, and a target that already exists is accepted only when
its stored bytes match.

Needs the backend virtual environment (google-cloud-storage, requests). Reading uses public HTTPS,
so a --dry-run needs no credentials:
    backend/.venv/Scripts/python.exe backend/scripts/build_stage_c_catalog.py \\
        --source-index-key catalog-releases/3.8.0-test-site-stage-b/catalog-release-index.json \\
        --release-id catalog-v3-8-0-test-site-stage-c --work-dir <folder> --dry-run
A real run adds --credentials <service-account-key.json> and drops --dry-run.
"""

from __future__ import annotations

import argparse
import base64
import copy
import gzip
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import requests

PUBLIC_BUCKET = "pnn-priorizando-la-naturaleza-public"
PUBLIC_HOST = f"https://storage.googleapis.com/{PUBLIC_BUCKET}"
PRIVATE_BUCKET = "pnn-priorizando-la-naturaleza"
PRIVATE_HOST = f"https://storage.googleapis.com/{PRIVATE_BUCKET}"
# precomputedMetricUrls field -> (--regional-dir subfolder, file name suffix)
REGIONAL_FILES = {
    "mecV2ByGeography": ("mec", ".mec.compact.json"),
    "mesaEcosystemByGeography": ("mesa", ".mesa-ecosystem-coverage.compact.json"),
}
CACHE_CONTROL = "public, max-age=3600"
DEFAULT_SUFFIX = "stage-c"
SOURCE_SUFFIX = "-stage-b"
TARGET_SETS_FORMAT = "shared-target-sets-v1"


class StageCError(Exception):
    pass


@dataclass
class PlannedObject:
    key: str
    data: bytes
    gzipped: bytes
    note: str
    private: bool = False

    @property
    def stored(self) -> bytes:
        return self.data if self.private else self.gzipped


def object_key_of(url: str) -> str:
    prefix = f"{PUBLIC_HOST}/"
    if not url.startswith(prefix):
        raise StageCError(f"{url} is not on the public bucket {PUBLIC_HOST}")
    return unquote(urlsplit(url).path.removeprefix(f"/{PUBLIC_BUCKET}/"))


def public_url_of(key: str) -> str:
    return f"{PUBLIC_HOST}/{quote(key)}"


def stage_c_key(key: str, suffix: str) -> str:
    parent, _, name = key.rpartition("/")
    if not parent:
        raise StageCError(f"{key} has no parent folder")
    folders = parent.split("/")
    last = folders[-1]
    folders[-1] = (
        last.removesuffix(SOURCE_SUFFIX) + f"-{suffix}"
        if last.endswith(SOURCE_SUFFIX)
        else f"{last}-{suffix}"
    )
    return "/".join(folders) + "/" + name


def release_index_key(source_index_key: str, suffix: str) -> str:
    match = re.fullmatch(r"catalog-releases/(.+)-stage-b/catalog-release-index\.json", source_index_key)
    if not match:
        raise StageCError(f"{source_index_key} is not a Stage B catalog release index key")
    return f"catalog-releases/{match.group(1)}-{suffix}/catalog-release-index.json"


def fetch_json_bytes(url: str) -> bytes:
    response = requests.get(url, timeout=600)
    response.raise_for_status()
    return response.content


def canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def serialize(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def gzip_bytes(data: bytes) -> bytes:
    return gzip.compress(data, compresslevel=9, mtime=0)


def share_target_sets(manifest: dict) -> int:
    """Moves every non-empty structuredTargets list into manifest["targetSets"]; returns the set count."""
    target_sets: dict[str, list] = {}
    for solution in manifest.get("solutions") or []:
        targets = (solution.get("finderInputs") or {}).get("structuredTargets")
        if not isinstance(targets, dict):
            continue
        if "targetSetIds" in targets:
            raise StageCError(f"solution {solution.get('id')} already has targetSetIds")
        ids: dict[str, str] = {}
        for field, value in list(targets.items()):
            if not isinstance(value, list) or not value:
                continue
            set_id = f"{field}-{hashlib.sha256(canonical(value)).hexdigest()[:12]}"
            existing = target_sets.get(set_id)
            if existing is not None and canonical(existing) != canonical(value):
                raise StageCError(f"target set ID collision: {set_id}")
            target_sets[set_id] = value
            ids[field] = set_id
            del targets[field]
        if ids:
            targets["targetSetIds"] = ids
    if target_sets:
        if "targetSets" in manifest:
            raise StageCError("manifest already has targetSets")
        manifest["targetSetsFormat"] = TARGET_SETS_FORMAT
        manifest["targetSets"] = target_sets
    return len(target_sets)


def expand_target_sets(manifest: dict) -> dict:
    """The inverse of share_target_sets, as the web app does it; used to verify a rewrite."""
    expanded = copy.deepcopy(manifest)
    target_sets = expanded.pop("targetSets", {})
    expanded.pop("targetSetsFormat", None)
    for solution in expanded.get("solutions") or []:
        targets = (solution.get("finderInputs") or {}).get("structuredTargets")
        if not isinstance(targets, dict) or "targetSetIds" not in targets:
            continue
        for field, set_id in targets.pop("targetSetIds").items():
            if set_id not in target_sets:
                raise StageCError(f"solution {solution.get('id')} names unknown target set {set_id}")
            targets[field] = target_sets[set_id]
    return expanded


def replace_strings(value: object, replacements: dict[str, str]) -> object:
    if isinstance(value, str):
        return replacements.get(value, value)
    if isinstance(value, list):
        return [replace_strings(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: replace_strings(item, replacements) for key, item in value.items()}
    return value


def species_manifest_urls(manifest: dict) -> list[str]:
    urls = []
    for layer in manifest.get("layers") or []:
        url = layer.get("speciesManifestUrl")
        if isinstance(url, str) and url.startswith(f"{PUBLIC_HOST}/"):
            urls.append(url)
    return sorted(set(urls))


def read_goals_files(goals_dir: Path) -> dict[str, bytes]:
    """{solution ID: file bytes} for every land goals file, each with the pre-existing/new split."""
    files: dict[str, bytes] = {}
    for path in sorted(goals_dir.rglob("*.goals.json")):
        data = path.read_bytes()
        document = json.loads(data)
        solution_id = document.get("solutionId")
        if path.name != f"{solution_id}.goals.json" or solution_id in files:
            raise StageCError(f"{path} does not match its solutionId {solution_id!r}, or is a duplicate")
        if (document.get("source") or {}).get("solutionDomain") != "land":
            continue  # marine goals have no split, so they keep their Stage B address
        for row in document["features"]["ecosystems"]:
            parts = row.get("absolutePreExisting"), row.get("absoluteNewPrioritizr")
            if None in parts or sum(parts) != row["absoluteHeld"]:
                raise StageCError(f"{path}: {row.get('featureName')} has no split that adds up to absoluteHeld")
        files[solution_id] = data
    if not files:
        raise StageCError(f"{goals_dir} holds no land goals files")
    return files


def goals_replacements(manifest: dict, goals: dict[str, bytes], suffix: str) -> tuple[dict[str, str], list[PlannedObject]]:
    """New address for each land solution's goals file, plus the files to upload."""
    replacements: dict[str, str] = {}
    planned: list[PlannedObject] = []
    for solution in manifest.get("solutions") or []:
        if solution.get("domain") != "land":
            continue
        solution_id = solution.get("id")
        if solution_id not in goals:
            raise StageCError(f"--goals-dir has no goals file for {solution_id}")
        url = solution["precomputedMetricUrls"]["goals"]
        if url in replacements:
            raise StageCError(f"two solutions share the goals file {url}")
        key = stage_c_key(object_key_of(url), suffix)
        if not key.endswith(f"/{solution_id}.goals.json"):
            raise StageCError(f"{url} is not named after {solution_id}")
        replacements[url] = public_url_of(key)
        planned.append(PlannedObject(key, goals[solution_id], gzip_bytes(goals[solution_id]), "goals file"))
    unused = sorted(set(goals) - {item.key.rpartition("/")[2].removesuffix(".goals.json") for item in planned})
    if unused:
        raise StageCError(f"--goals-dir has files for solutions the manifest does not list: {unused[:5]}")
    return replacements, planned


def regional_replacements(manifest: dict, regional_dir: Path, suffix: str) -> tuple[dict[str, str], list[PlannedObject]]:
    """New private address for each regional ecosystem file, plus the files to upload."""
    replacements: dict[str, str] = {}
    planned: list[PlannedObject] = []
    used: set[Path] = set()
    for solution in manifest.get("solutions") or []:
        solution_id = solution["id"]
        for field, (folder, ending) in REGIONAL_FILES.items():
            for level, url in solution["precomputedMetricUrls"][field].items():
                path = regional_dir / folder / solution_id / f"{level}{ending}"
                if not url.startswith(f"{PRIVATE_HOST}/") or url in replacements:
                    raise StageCError(f"{url} is not a private file that only {solution_id} uses")
                if not path.is_file():
                    raise StageCError(f"--regional-dir has no {path.relative_to(regional_dir)}")
                data = path.read_bytes()
                document = json.loads(data)
                if document.get("solutionId") != solution_id or document.get("geographyLevel") != level:
                    raise StageCError(f"{path} is not the {level} file of {solution_id}")
                if not any(key in document for key in ("regionalPlanningArea", "planningCellAreaKm2")):
                    raise StageCError(f"{path} was not counted on the region's planning area")
                key = stage_c_key(unquote(url.removeprefix(f"{PRIVATE_HOST}/")), suffix)
                replacements[url] = f"{PRIVATE_HOST}/{quote(key)}"
                planned.append(PlannedObject(key, data, gzip_bytes(data), "regional ecosystem file", private=True))
                used.add(path)
    unused = {path for path in regional_dir.rglob("*.compact.json")} - used
    if unused:
        raise StageCError(f"--regional-dir has files the manifest does not list: {sorted(map(str, unused))[:3]}")
    return replacements, planned


def plan_release(
    source_index_key: str,
    release_id: str,
    suffix: str,
    work_dir: Path,
    goals_dir: Path | None = None,
    regional_dir: Path | None = None,
) -> list[PlannedObject]:
    goals = read_goals_files(goals_dir) if goals_dir else {}
    source_index = json.loads(fetch_json_bytes(public_url_of(source_index_key)))
    if source_index.get("format") != "runtime-catalog-release-v1":
        raise StageCError(f"{source_index_key} is not a runtime-catalog-release-v1 index")
    planned: list[PlannedObject] = []
    copied_species: dict[str, str] = {}
    new_index = copy.deepcopy(source_index)
    shared_total = 0

    for batch in new_index["batches"]:
        source_key = object_key_of(batch["manifestUrl"])
        print(f"reading {source_key}", flush=True)
        source_bytes = fetch_json_bytes(batch["manifestUrl"])
        source = json.loads(source_bytes)
        manifest = copy.deepcopy(source)

        replacements: dict[str, str] = {}
        for url in species_manifest_urls(manifest):
            if url not in copied_species:
                species_key = object_key_of(url)
                new_species_key = stage_c_key(species_key, suffix)
                print(f"reading {species_key}", flush=True)
                species = json.loads(fetch_json_bytes(url))
                data = serialize(species)
                planned.append(PlannedObject(new_species_key, data, gzip_bytes(data), "species manifest, compressed"))
                copied_species[url] = public_url_of(new_species_key)
            replacements[url] = copied_species[url]
        if goals and batch["id"] == "national":
            goals_urls, goals_objects = goals_replacements(manifest, goals, suffix)
            replacements.update(goals_urls)
            planned.extend(goals_objects)
        if regional_dir and batch["id"].startswith("sirap-"):
            regional_urls, regional_objects = regional_replacements(manifest, regional_dir, suffix)
            replacements.update(regional_urls)
            planned.extend(regional_objects)
        manifest = replace_strings(manifest, replacements)

        set_count = share_target_sets(manifest)
        shared_total += set_count
        expected = replace_strings(source, replacements)
        if canonical(expand_target_sets(manifest)) != canonical(expected):
            raise StageCError(f"{source_key}: the Stage C manifest does not expand back to its source")

        new_key = stage_c_key(source_key, suffix)
        data = serialize(manifest)
        note = f"batch {batch['id']}, {set_count} shared target sets" if set_count else f"batch {batch['id']}"
        planned.append(PlannedObject(new_key, data, gzip_bytes(data), note))
        batch["manifestUrl"] = public_url_of(new_key)
        (work_dir / Path(new_key).name.replace(".json", f".{batch['id']}.json")).write_bytes(data)
        print(f"  {len(source_bytes) / 1048576:.2f} MB -> {len(data) / 1048576:.2f} MB "
              f"({len(gzip_bytes(data)) / 1048576:.2f} MB compressed)", flush=True)

    new_index["releaseId"] = release_id
    new_index["generatedAt"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    new_index["stageC"] = {
        "sourceIndex": source_index_key,
        "sharedTargetSetCount": shared_total,
        "targetSetsFormat": TARGET_SETS_FORMAT,
        "contentEncoding": "gzip",
    }
    if goals:
        new_index["stageD"] = {
            "replacedGoalsFileCount": sum(item.note == "goals file" for item in planned),
            "reason": "UCS-241: ecosystem goals carry pre-existing and new held cells",
        }
        if not new_index["stageD"]["replacedGoalsFileCount"]:
            raise StageCError("--goals-dir was given, but the release has no national batch")
    if regional_dir:
        regional_count = sum(item.private for item in planned)
        if not regional_count:
            raise StageCError("--regional-dir was given, but the release has no sirap- batch")
        new_index.setdefault("stageD", {"reason": "UCS-241"})["replacedRegionalEcosystemFileCount"] = regional_count
    index_key = release_index_key(source_index_key, suffix)
    data = json.dumps(new_index, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    planned.append(PlannedObject(index_key, data, gzip_bytes(data), "catalog release index"))
    (work_dir / "catalog-release-index.json").write_bytes(data)
    return planned


def md5_of(data: bytes) -> str:
    return base64.b64encode(hashlib.md5(data).digest()).decode()


def upload(bucket, item: PlannedObject) -> str:
    from google.api_core.exceptions import PreconditionFailed

    existing = bucket.get_blob(item.key)
    if existing is not None:
        if existing.md5_hash == md5_of(item.stored):
            return "already present"
        raise StageCError(f"{item.key} already exists with different content; refusing to overwrite.")
    blob = bucket.blob(item.key)
    blob.cache_control = CACHE_CONTROL
    if not item.private:
        blob.content_encoding = "gzip"
    try:
        blob.upload_from_string(item.stored, content_type="application/json", if_generation_match=0, timeout=900)
    except PreconditionFailed as error:
        raise StageCError(f"{item.key} appeared during the upload; refusing to overwrite.") from error
    return "uploaded"


def verify_private(bucket, item: PlannedObject) -> None:
    """Reads a private object back, and checks that it cannot be read without signing."""
    if bucket.blob(item.key).download_as_bytes() != item.data:
        raise StageCError(f"{item.key} does not hold the planned bytes")
    status = requests.head(f"{PRIVATE_HOST}/{quote(item.key)}", timeout=60).status_code
    if status not in (401, 403):
        raise StageCError(f"{item.key} should be private, but an unsigned request got {status}")


def verify_published(item: PlannedObject) -> None:
    """Reads the object back the way a browser does and the way a plain client does."""
    url = public_url_of(item.key)
    compressed = requests.get(url, headers={"Accept-Encoding": "gzip"}, timeout=600, stream=True)
    compressed.raise_for_status()
    raw = compressed.raw.read(decode_content=False)
    if compressed.headers.get("Content-Encoding") != "gzip" or gzip.decompress(raw) != item.data:
        raise StageCError(f"{url} is not served gzip-compressed with the planned bytes")
    plain = requests.get(url, headers={"Accept-Encoding": "identity"}, timeout=600)
    plain.raise_for_status()
    if plain.content != item.data:
        raise StageCError(f"{url} does not decompress to the planned bytes for clients without gzip")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-index-key", required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--suffix", default=DEFAULT_SUFFIX)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--goals-dir", type=Path, help="folder of new <solutionId>.goals.json files")
    parser.add_argument("--regional-dir", type=Path, help="folder of new regional mec/ and mesa/ files")
    parser.add_argument("--credentials", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.dry_run and not args.credentials:
        parser.error("--credentials is required unless --dry-run is given")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    planned = plan_release(
        args.source_index_key, args.release_id, args.suffix, args.work_dir, args.goals_dir, args.regional_dir
    )
    print("\nplanned objects:")
    for item in planned:
        if item.private:
            print(f"  private: {item.key}")
            continue
        exists = requests.head(public_url_of(item.key), timeout=60).status_code == 200
        print(f"  {item.key}\n    {len(item.data) / 1048576:.2f} MB, {len(item.gzipped) / 1048576:.2f} MB compressed; "
              f"{item.note}; {'ALREADY EXISTS' if exists else 'new'}")
    (args.work_dir / "plan.json").write_text(
        json.dumps([{"key": i.key, "bytes": len(i.data), "gzippedBytes": len(i.gzipped), "note": i.note} for i in planned], indent=2),
        encoding="utf-8",
    )
    if args.dry_run:
        print("\ndry run: nothing uploaded.")
        return 0

    from google.cloud import storage

    client = storage.Client.from_service_account_json(str(args.credentials))
    bucket, private_bucket = client.bucket(PUBLIC_BUCKET), client.bucket(PRIVATE_BUCKET)
    # The index goes last, so a release is never visible before its manifests are.
    for item in planned:
        print(f"{upload(private_bucket if item.private else bucket, item)}: {item.key}", flush=True)
        if item.private:
            verify_private(private_bucket, item)
        else:
            verify_published(item)
    print("\nverified: public objects are served compressed, private ones need signing, and all hold the planned bytes.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except StageCError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
