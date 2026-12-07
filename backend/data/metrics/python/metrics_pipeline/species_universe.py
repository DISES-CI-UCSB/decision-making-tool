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


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--summary-csv", action="append", default=[], help="Summary CSV URL or path.")
    parser.add_argument("--summary-csv-list", type=Path, help="File with one summary CSV URL or path per line.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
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
