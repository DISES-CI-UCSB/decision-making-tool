"""Pinned species universe: the species the science team's summary CSVs list.

Species Coverage Breakdown counts follow each solution's summary CSV. A solution
that does not target species (national ecosystem-only scenarios) has a summary
CSV with no species rows, yet the app still reports species as a post-hoc
"additional outcome". Those solutions count the species in this pinned list,
the union of species rows across the release's species-bearing summary CSVs,
never the wider range catalog (UCS-205).

Build it once per change in the science team's species list:

    python species_universe.py --summary-csv-list urls.txt --output <path>

then pin the output's path and SHA-256 under ``speciesUniverse`` in
``layer-manifest/release-contract.json``.

Zero-range species (UCS-410): a few universe species have a total range of
0 km2 in every summary CSV that lists them (6 in the 3.8.0 universe). No
species total the UI shows counts them. National solutions drop them through
their range rasters; SIRAP's national species lookup still gives them a
range, so the SIRAP path drops the names in a second pinned file, built from
the pinned universe's own (checksummed) source CSVs:

    python species_universe.py --zero-range-of-pinned-universe --output <path>

then pin its path and SHA-256 under ``speciesZeroRange``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from local_io import DEFAULT_CACHE_DIR, cached_download
from release_config import _find_release_config
from species_taxonomy import BUCKET_LABELS, class_bucket, normalize_class_name
from summary_species_coverage import SummaryCsvSpeciesCoverage, normalize_species_name

SPECIES_UNIVERSE_FORMAT = "summary-csv-species-universe-v1"
ZERO_RANGE_FORMAT = "summary-csv-zero-range-species-v1"


class SpeciesUniverseError(RuntimeError):
    """The pinned species universe is missing, altered, or malformed."""


def build_species_universe(sources: list[tuple[str, Path]]) -> dict:
    """Union the species rows of (source label, local CSV path) pairs."""
    species: dict[str, dict[str, str]] = {}
    source_entries = []
    for label, path in sources:
        count = 0
        with path.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                declared_type = row.get("feature_type") or row.get("type") or ""
                if declared_type.strip().lower() != "species":
                    continue
                taxon_class = normalize_class_name(row.get("class"))
                name = (row.get("feature") or "").strip()
                key = normalize_species_name(name)
                if class_bucket(taxon_class) is None or not key:
                    continue
                count += 1
                known = species.setdefault(key, {"scientificName": name, "class": taxon_class})
                if class_bucket(known["class"]) != class_bucket(taxon_class):
                    raise SpeciesUniverseError(
                        f"{name!r} is {known['class']} in one summary CSV and "
                        f"{taxon_class} in {label}."
                    )
        if count:
            source_entries.append(
                {
                    "source": label,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "speciesCount": count,
                }
            )
    if not species:
        raise SpeciesUniverseError("none of the summary CSVs lists any species.")
    by_group = {group: 0 for group in BUCKET_LABELS}
    for entry in species.values():
        by_group[class_bucket(entry["class"])] += 1
    return {
        "format": SPECIES_UNIVERSE_FORMAT,
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rule": (
            "Union of species rows (feature_type species, mapped taxonomic class) "
            "across the species-bearing summary CSVs listed in sources."
        ),
        "speciesCount": len(species),
        "byGroup": by_group,
        "sources": sorted(source_entries, key=lambda entry: entry["source"]),
        "species": [species[key] for key in sorted(species)],
    }


def render_species_universe(document: dict) -> bytes:
    """JSON with one species per line, so list changes review as line diffs."""
    head = json.dumps(
        {key: value for key, value in document.items() if key != "species"},
        indent=1,
        ensure_ascii=False,
    )
    rows = ",\n".join("  " + json.dumps(entry, ensure_ascii=False) for entry in document["species"])
    return (head[: -len("\n}")] + ',\n "species": [\n' + rows + "\n ]\n}\n").encode("utf-8")


def load_species_universe(path: Path, expected_sha256: str) -> SummaryCsvSpeciesCoverage:
    try:
        payload = path.read_bytes()
    except OSError as exc:
        raise SpeciesUniverseError(f"cannot read pinned species universe {path}: {exc}") from exc
    observed = hashlib.sha256(payload).hexdigest()
    if observed != expected_sha256:
        raise SpeciesUniverseError(
            f"pinned species universe {path} has SHA-256 {observed}; the release "
            f"contract pins {expected_sha256}."
        )
    document = json.loads(payload.decode("utf-8"))
    if document.get("format") != SPECIES_UNIVERSE_FORMAT:
        raise SpeciesUniverseError(f"{path} is not {SPECIES_UNIVERSE_FORMAT}.")
    names = frozenset(normalize_species_name(entry["scientificName"]) for entry in document["species"])
    if len(names) != document.get("speciesCount"):
        raise SpeciesUniverseError(f"{path} speciesCount does not match its species list.")
    return SummaryCsvSpeciesCoverage(included_names=names, contradictory_names=frozenset())


@lru_cache(maxsize=1)
def load_pinned_species_universe() -> SummaryCsvSpeciesCoverage:
    """The universe pinned by ``speciesUniverse`` in the release contract."""
    config_path = _find_release_config()
    pin = json.loads(config_path.read_text(encoding="utf-8")).get("speciesUniverse")
    if not isinstance(pin, dict) or not pin.get("path") or not pin.get("sha256"):
        raise SpeciesUniverseError(f"{config_path} pins no speciesUniverse path and sha256.")
    backend_dir = config_path.parent.parent
    return load_species_universe(backend_dir / pin["path"], pin["sha256"])


def _pin(key: str) -> tuple[Path, str]:
    config_path = _find_release_config()
    pin = json.loads(config_path.read_text(encoding="utf-8")).get(key)
    if not isinstance(pin, dict) or not pin.get("path") or not pin.get("sha256"):
        raise SpeciesUniverseError(f"{config_path} pins no {key} path and sha256.")
    return config_path.parent.parent / pin["path"], pin["sha256"]


def total_range_is_zero(row: dict) -> bool:
    """``total_amount`` present and exactly 0; NA or missing is not zero.

    The same rule as ``conservation_goals._has_zero_range``.
    """
    text = str(row.get("total_amount") or "").strip()
    if not text or text.upper() == "NA":
        return False
    try:
        return float(text) == 0.0
    except ValueError:
        return False


def universe_zero_range_names(universe: dict, source_paths: dict[str, Path]) -> frozenset[str]:
    """Universe species whose every row in the universe's sources has 0 km2 range.

    ``source_paths`` maps each ``universe["sources"][i]["source"]`` to a local
    copy whose SHA-256 must match the one the universe recorded. A regional
    (SIRAP) CSV can show 0 for a species that has a range elsewhere, so a
    species is zero-range only when no source gives it a range.
    """
    names = {normalize_species_name(entry["scientificName"]) for entry in universe["species"]}
    seen: set[str] = set()
    has_range: set[str] = set()
    for source in universe.get("sources") or []:
        path = source_paths[source["source"]]
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        if observed != source["sha256"]:
            raise SpeciesUniverseError(
                f"species-universe source {source['source']} has SHA-256 {observed}; "
                f"the universe pins {source['sha256']}."
            )
        with path.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                declared_type = row.get("feature_type") or row.get("type") or ""
                if declared_type.strip().lower() != "species":
                    continue
                if class_bucket(normalize_class_name(row.get("class"))) is None:
                    continue
                key = normalize_species_name(row.get("feature") or "")
                if not key:
                    continue
                seen.add(key)
                if not total_range_is_zero(row):
                    has_range.add(key)
    unlisted = names - seen
    if unlisted:
        raise SpeciesUniverseError(
            f"{len(unlisted)} universe species appear in none of its sources "
            f"(e.g. {sorted(unlisted)[0]!r})."
        )
    return frozenset(names - has_range)


def build_zero_range_species(
    universe: dict, universe_sha256: str, source_paths: dict[str, Path]
) -> dict:
    zero = universe_zero_range_names(universe, source_paths)
    by_name = {
        normalize_species_name(entry["scientificName"]): entry for entry in universe["species"]
    }
    return {
        "format": ZERO_RANGE_FORMAT,
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rule": (
            "Species of the pinned species universe whose every species row in the "
            "universe's source summary CSVs has total_amount exactly 0 (no modelled "
            "range in Colombia). No species total shown in the UI counts them."
        ),
        "universeSha256": universe_sha256,
        "speciesCount": len(zero),
        "species": [by_name[key] for key in sorted(zero)],
    }


@lru_cache(maxsize=1)
def load_pinned_zero_range_species() -> frozenset[str]:
    """Normalized names pinned by ``speciesZeroRange`` in the release contract.

    Fails closed when the file is missing, altered, or built from a different
    universe than the one ``speciesUniverse`` pins.
    """
    path, expected_sha256 = _pin("speciesZeroRange")
    _universe_path, universe_sha256 = _pin("speciesUniverse")
    return load_zero_range_species(path, expected_sha256, universe_sha256)


def load_zero_range_species(
    path: Path, expected_sha256: str, universe_sha256: str
) -> frozenset[str]:
    """Normalized names in a zero-range list, checked against its pins.

    Fails closed when the file is missing, altered, or built from a universe
    other than ``universe_sha256``.
    """
    try:
        payload = path.read_bytes()
    except OSError as exc:
        raise SpeciesUniverseError(f"cannot read pinned zero-range species {path}: {exc}") from exc
    observed = hashlib.sha256(payload).hexdigest()
    if observed != expected_sha256:
        raise SpeciesUniverseError(
            f"pinned zero-range species {path} has SHA-256 {observed}; the release "
            f"contract pins {expected_sha256}."
        )
    document = json.loads(payload.decode("utf-8"))
    if document.get("format") != ZERO_RANGE_FORMAT:
        raise SpeciesUniverseError(f"{path} is not {ZERO_RANGE_FORMAT}.")
    if document.get("universeSha256") != universe_sha256:
        raise SpeciesUniverseError(
            f"{path} was built from universe {document.get('universeSha256')}; the "
            f"release contract pins universe {universe_sha256}."
        )
    names = frozenset(normalize_species_name(entry["scientificName"]) for entry in document["species"])
    if len(names) != document.get("speciesCount"):
        raise SpeciesUniverseError(f"{path} speciesCount does not match its species list.")
    return names


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--summary-csv", action="append", default=[], help="Summary CSV URL or path.")
    parser.add_argument("--summary-csv-list", type=Path, help="File with one summary CSV URL or path per line.")
    parser.add_argument(
        "--zero-range-of-pinned-universe",
        action="store_true",
        help="Write the pinned universe's zero-range species instead of a universe.",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    return parser.parse_args(argv)


def _write_zero_range(output: Path, cache_dir: Path) -> int:
    universe_path, universe_sha256 = _pin("speciesUniverse")
    payload = universe_path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != universe_sha256:
        raise SpeciesUniverseError(f"{universe_path} does not match its pinned SHA-256.")
    universe = json.loads(payload.decode("utf-8"))
    source_paths = {
        source["source"]: cached_download(source["source"], cache_dir).path
        for source in universe["sources"]
    }
    document = build_zero_range_species(universe, universe_sha256, source_paths)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(
        (json.dumps(document, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    )
    print(f"{document['speciesCount']} zero-range species of {len(universe['species'])}")
    print(f"sha256 {hashlib.sha256(output.read_bytes()).hexdigest()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.zero_range_of_pinned_universe:
        return _write_zero_range(args.output, args.cache_dir)
    references = list(args.summary_csv)
    if args.summary_csv_list:
        references += [
            line.strip()
            for line in args.summary_csv_list.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    if not references:
        raise SystemExit("give at least one --summary-csv or a --summary-csv-list")
    sources = [
        (
            reference,
            cached_download(reference, args.cache_dir).path
            if "://" in reference
            else Path(reference),
        )
        for reference in dict.fromkeys(references)
    ]
    document = build_species_universe(sources)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(render_species_universe(document))
    sha256 = hashlib.sha256(args.output.read_bytes()).hexdigest()
    print(f"{document['speciesCount']} species from {len(document['sources'])} species-bearing CSVs")
    print(f"sha256 {sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
