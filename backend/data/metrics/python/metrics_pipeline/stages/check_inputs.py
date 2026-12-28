"""Read-only check of the hand-placed and tracked inputs of the metrics pipeline (standard library only).

    python stages/check_inputs.py --batch national|sirap|all [--release catalog-v3-8-0] [--packet-manifest-dir DIR]

One line per input: OK, MISSING, WRONG VERSION or PRESENT, NO PIN, then the input's name and path; a problem adds one line on how to get it.
Pins are read from tracked files (release contract, solution catalog, parity contract, matrix list, marine boundary metadata), except the two SIRAP packet manifest pins, which exist only in run notes (constants below).
Paths derive from this file's location, so the working directory does not matter. Environment overrides are honoured like the pipeline does:
METRICS_SPECIES_GOALS_SMSP_DIR, METRICS_PINNED_SPECIES_METADATA_PATH, METRICS_SPECIES_GOALS_TEMPLATE (a relative override is relative to the working directory, as in the pipeline).
Exit code 1 if anything required is MISSING or WRONG VERSION.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

PIPE = Path(__file__).resolve().parents[1]
PY = PIPE.parent
BE = PY.parents[2]  # backend/ (same parents[4]-of-a-PIPE-module convention as species_goals.py)
CACHE = BE / "data/metrics/cache"

DEFAULT_RELEASE = "catalog-v3-8-0"
EXPECTED_SMSP_STEMS = ("amphibians", "birds", "mammals", "plants", "reptiles")  # species_goals.EXPECTED_SMSP_STEMS
PINNED_METADATA_FORMAT = "species-pinned-metadata-v1"

# sha256 of the two retained SIRAP packet manifests (the v6 copies the 3.8.0 SIRAP run used).
# Source: UCS-410 worktree, generated/releases/sirap-2026-12-08-v8/PLAN.md "Pinned inputs"; re-checked with sha256sum on inputs/packet-manifests/*.json.
# They exist nowhere in tracked files. Origin: releases/sirap-2026-09-02-v6/packet-manifests/<region>.json (identical on Vercel Blob and GCS public).
PACKET_MANIFEST_SHA256 = {
    "eje-cafetero": "fc05ab3b6cab454599ec2d87aa3746c762f3cdcbc6bf343cdbc9cbcacbf2e4d6",
    "orinoquia": "50543e42dfe251e99d5deb58f41b79c23c769a232c8dea5b4e802be00adde116",
}

OK, MISSING, WRONG, NO_PIN = "OK", "MISSING", "WRONG VERSION", "PRESENT, NO PIN"


@dataclass
class Result:
    status: str
    name: str
    path: str
    how: str = ""  # one line on how to get it, for MISSING / WRONG VERSION
    detail: str = ""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dir_env(name: str, default: Path) -> Path:
    return Path(os.environ.get(name) or default)


def canonical_sha256_of(path: Path) -> str:
    """Same hash as species_exception.canonical_sha256 (sorted keys, compact separators, UTF-8), which the catalog's policySha256 pins."""
    text = json.dumps(load_json(path), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_file(name: str, path: Path, expected: str | None, how: str, pin_source: str = "", hasher=sha256_of) -> Result:
    """File present? Compare its sha256 with `expected`, or report PRESENT, NO PIN when there is none."""
    if not path.is_file():
        return Result(MISSING, name, str(path), how)
    actual = hasher(path)
    if expected is None:
        return Result(NO_PIN, name, str(path), detail=f"sha256 {actual[:12]}")
    if actual != expected:
        return Result(WRONG, name, str(path), f"sha256 {actual[:12]} but {pin_source} pins {expected[:12]}; {how}")
    return Result(OK, name, str(path), detail=f"sha256 {actual[:12]} = {pin_source}")


def common_inputs(release: str) -> tuple[list[Result], dict[str, str]]:
    """Tracked inputs both batches use. Also returns the tracked CSV hashes for the pinned-metadata consistency check."""
    results: list[Result] = []
    contract_path = BE / "layer-manifest/release-contract.json"
    contract = load_json(contract_path) if contract_path.is_file() else {}
    git = "tracked in git: restore with `git checkout -- <path>`"
    if not contract:
        results.append(Result(MISSING, "release contract", str(contract_path), git))
    else:
        results.append(Result(OK, "release contract", str(contract_path)))
    for key, label in (("speciesUniverse", "species universe"), ("speciesZeroRange", "zero-range species list")):
        pin = contract.get(key, {})
        path = BE / pin.get("path", f"layer-manifest/species-universe/{key}.json")
        results.append(check_file(label, path, pin.get("sha256"), git, "release-contract.json"))
    csv_dir = PIPE / "artifacts/species"
    csv_hashes: dict[str, str] = {}
    for filename, label in (
        ("biomod_spp_ranges_updatedIUCN.csv", "species list CSV"),
        ("biomod_spp_responsibilidad_national.csv", "endemic flags CSV"),
    ):
        path = csv_dir / filename
        result = check_file(label, path, None, git)
        results.append(result)
        if path.is_file():
            csv_hashes[label] = sha256_of(path)
    return results, csv_hashes


def marine_extent() -> Result:
    path = BE / "data/boundaries/sirap/siraps_marine_caribe_pacifico_v1.geojson"
    meta_path = path.with_name("siraps_marine_caribe_pacifico_v1.metadata.json")
    pin = load_json(meta_path).get("sha256") if meta_path.is_file() else None
    return check_file(
        "marine SIRAP extents", path, pin, "tracked in git: restore with `git checkout -- <path>`", "siraps_marine_caribe_pacifico_v1.metadata.json"
    )


def national_inputs(release: str, csv_hashes: dict[str, str]) -> list[Result]:
    results: list[Result] = []
    specs = BE / "data/metrics/release-specs" / release
    git = "tracked in git: restore with `git checkout -- <path>`"

    catalog_path = specs / "solution-catalog.json"
    catalog = load_json(catalog_path) if catalog_path.is_file() else None
    if catalog is None:
        results.append(Result(MISSING, "solution catalog", str(catalog_path), git))
    elif catalog.get("releaseId") != release:
        results.append(Result(WRONG, "solution catalog", str(catalog_path), f"releaseId is {catalog.get('releaseId')!r}, expected {release!r}; check --release"))
    else:
        results.append(Result(OK, "solution catalog", str(catalog_path), detail=f"releaseId {release}; file sha256 is not pinned in tracked files"))

    binding = (catalog or {}).get("speciesException", {})
    results.append(
        check_file(
            "species exception", specs / "species-exception.json", binding.get("policySha256"), git,
            "solution catalog speciesException.policySha256 (canonical JSON hash)", hasher=canonical_sha256_of,
        )
    )

    results.append(marine_extent())

    # Calculator A matrices (hand-placed): pins from the tracked matrix list.
    smsp_dir = _dir_env("METRICS_SPECIES_GOALS_SMSP_DIR", CACHE / "mesa-v3/species-goals-calculator-a")
    how_smsp = (
        f"hand-placed: copy the 5 files from GCS gs://pnn-priorizando-la-naturaleza/species-goals-calculator-a/smtx-20261207/ "
        f"(or from another checkout's cache) into {smsp_dir}"
    )
    listing_path = specs / "calculator-a-sparse-matrices.json"
    listing = load_json(listing_path) if listing_path.is_file() else None
    if listing is None:
        results.append(Result(MISSING, "SMSP matrix list", str(listing_path), git))
    pins = {Path(f["name"]).name: f for f in (listing or {}).get("files", [])}
    for stem in EXPECTED_SMSP_STEMS:
        filename = f"{stem}.smtx.gz"
        path = smsp_dir / filename
        pin = pins.get(filename)
        label = f"SMSP matrix {stem}"
        if not path.is_file():
            results.append(Result(MISSING, label, str(path), how_smsp))
        elif pin is None:
            results.append(check_file(label, path, None, how_smsp))
        elif path.stat().st_size != pin["bytes"]:
            results.append(Result(WRONG, label, str(path), f"{path.stat().st_size} bytes but calculator-a-sparse-matrices.json lists {pin['bytes']}; {how_smsp}"))
        else:
            results.append(check_file(label, path, pin["sha256"], how_smsp, "calculator-a-sparse-matrices.json"))
    if smsp_dir.is_dir():
        extra = sorted(p.name for p in smsp_dir.glob("*.smtx.gz") if p.name.removesuffix(".smtx.gz") not in EXPECTED_SMSP_STEMS)
        if extra:
            results.append(Result(WRONG, "SMSP matrix directory", str(smsp_dir), f"unexpected matrices {extra}: the pipeline requires exactly the 5 stems"))

    # Pinned species metadata (hand-placed): self-consistency with the tracked CSVs.
    meta_path = Path(os.environ.get("METRICS_PINNED_SPECIES_METADATA_PATH") or CACHE / "mesa-v3/species-pinned-metadata/pinned-species-metadata.json")
    how_meta = "hand-placed: copy it from a checkout that has it (3.8.0 used version species-metadata-20261207) or build it with PY/build_pinned_species_metadata.py (read --help first)"
    if not meta_path.is_file():
        results.append(Result(MISSING, "pinned species metadata", str(meta_path), how_meta))
    else:
        try:
            doc = load_json(meta_path)
        except (OSError, ValueError) as error:
            doc = None
            results.append(Result(WRONG, "pinned species metadata", str(meta_path), f"not readable JSON ({error}); {how_meta}"))
        if doc is not None:
            sources = doc.get("sourceSha256s", {})
            expected = {"speciesCsv": csv_hashes.get("species list CSV"), "endemicCsv": csv_hashes.get("endemic flags CSV")}
            mismatched = [k for k, v in expected.items() if v and sources.get(k) != v]
            if doc.get("format") != PINNED_METADATA_FORMAT:
                results.append(Result(WRONG, "pinned species metadata", str(meta_path), f"format is {doc.get('format')!r}, expected {PINNED_METADATA_FORMAT!r}; {how_meta}"))
            elif mismatched:
                results.append(Result(WRONG, "pinned species metadata", str(meta_path), f"sourceSha256s differ from the tracked CSVs for {mismatched}; rebuild it from the tracked CSVs"))
            else:
                results.append(Result(NO_PIN, "pinned species metadata", str(meta_path), detail=f"version {doc.get('version')}; matches the tracked CSV hashes; the file itself has no pin"))

    # Terrestrial template (hand-placed): pin from the tracked parity contract.
    template_path = Path(os.environ.get("METRICS_SPECIES_GOALS_TEMPLATE") or CACHE / "mesa-v3/parity-inputs/template_terrestre.tif")
    parity_path = BE / "data/metrics/release-specs/solutions-v3-0-0/coverage-parity-contract.json"
    pin = load_json(parity_path).get("grid", {}).get("template", {}).get("sha256") if parity_path.is_file() else None
    results.append(
        check_file(
            "species-goals template", template_path, pin,
            "hand-placed: origin URL is in coverage-parity-contract.json (template.url); copy it from a checkout that has it",
            "coverage-parity-contract.json",
        )
    )
    return results


def sirap_inputs(packet_dir: Path | None) -> list[Result]:
    results = [marine_extent()]
    for region, pin in PACKET_MANIFEST_SHA256.items():
        name = f"SIRAP packet manifest {region}"
        if packet_dir is None:
            results.append(Result(MISSING, name, "path not given", "pass --packet-manifest-dir <dir holding the original <region>.json files, not the file:// rewritten copies>"))
            continue
        path = packet_dir / f"{region}.json"
        results.append(
            check_file(name, path, pin, f"hand-placed: copy releases/sirap-2026-09-02-v6/packet-manifests/{region}.json from Vercel Blob or the GCS public bucket", "constant in check_inputs.py (PLAN.md)")
        )
    return results


def shared_hand_placed() -> list[Result]:
    path = CACHE / "mesa-v3/parity-inputs/ecosistemas_IDs_IAVH_2024.csv"
    return [check_file("Mesa ecosystem catalog CSV", path, None, "hand-placed: copy it from a checkout that has it (default of run_sirap_mesa_ecosystem_coverage.py --mesa-catalog)")]


def run_checks(batch: str, release: str, packet_dir: Path | None) -> list[Result]:
    common, csv_hashes = common_inputs(release)
    results = list(common)
    if batch in ("national", "all"):
        results += national_inputs(release, csv_hashes)
    if batch in ("sirap", "all"):
        results += sirap_inputs(packet_dir)
    results += shared_hand_placed()
    seen: set[tuple[str, str]] = set()
    unique = []
    for result in results:  # marine extents and shared files appear once even for --batch all
        key = (result.name, result.path)
        if key not in seen:
            seen.add(key)
            unique.append(result)
    return unique


def format_results(results: list[Result]) -> str:
    lines = []
    for r in results:
        tail = f"  ({r.detail})" if r.detail else ""
        lines.append(f"{r.status:<16} {r.name}: {r.path}{tail}")
        if r.how:
            lines.append(f"{'':<16} -> {r.how}")
    problems = [r for r in results if r.status in (MISSING, WRONG)]
    counts = {s: sum(r.status == s for r in results) for s in (OK, MISSING, WRONG, NO_PIN)}
    lines += [
        "",
        f"Summary: {counts[OK]} OK, {counts[MISSING]} MISSING, {counts[WRONG]} WRONG VERSION, {counts[NO_PIN]} PRESENT, NO PIN.",
        "NOT checked: layer rasters and national summary CSVs (no pin anywhere); scenario rasters, AOI boundaries, MEC rasters, manifests (the pipeline downloads and checks these itself);",
        "  Mesa run inputs placed by hand under sirap-*/inputs/mesa (no pin); the aligned-raster cache; free disk space; credentials.",
        "  PRESENT, NO PIN means the file exists but no tracked file pins its bytes; it is not a verified version.",
        "RESULT: " + (f"{len(problems)} problem(s), exit 1" if problems else "no required input missing or wrong"),
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only check of hand-placed and tracked pipeline inputs.")
    parser.add_argument("--batch", choices=("national", "sirap", "all"), required=True)
    parser.add_argument("--release", default=DEFAULT_RELEASE, help="catalog release folder under data/metrics/release-specs")
    parser.add_argument("--packet-manifest-dir", type=Path, default=None, help="folder with eje-cafetero.json and orinoquia.json (SIRAP packet manifests; no default path exists)")
    args = parser.parse_args(argv)
    results = run_checks(args.batch, args.release, args.packet_manifest_dir)
    print(format_results(results))
    return 1 if any(r.status in (MISSING, WRONG) for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
