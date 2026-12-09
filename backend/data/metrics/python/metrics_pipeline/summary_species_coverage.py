"""Species-group target coverage from per-solution summary CSVs."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from species_taxonomy import BUCKET_LABELS as _GROUP_LABELS, class_bucket

if TYPE_CHECKING:
    from species_data import SpeciesRecord

IUCN_STATUS_ORDER: tuple[str, ...] = ("CR", "EN", "VU", "NT", "LC", "DD", "other", "unknown")


@dataclass
class _Count:
    met: int = 0
    total: int = 0

    def record(self, met: bool) -> None:
        self.total += 1
        if met:
            self.met += 1

    def as_dict(self) -> dict[str, int]:
        return {
            "metSpeciesCount": self.met,
            "totalSpeciesCount": self.total,
        }


@dataclass
class _GroupCount:
    total: _Count = field(default_factory=_Count)
    by_status: dict[str, _Count] = field(
        default_factory=lambda: {status: _Count() for status in IUCN_STATUS_ORDER}
    )

    def record(self, met: bool, iucn_status: str) -> None:
        self.total.record(met)
        self.by_status[iucn_status].record(met)


def normalize_summary_class(class_name: str) -> str | None:
    """Map summary CSV taxonomic classes onto existing species bucket names."""
    return class_bucket(class_name)


@dataclass(frozen=True)
class SummaryCsvSpeciesCoverage:
    """Which species the per-solution summary CSV counts for coverage breakdowns.

    The summary CSV is the source of truth for the Species Coverage Breakdown
    species count (metric #2): a species the Mesa species list carries but the
    summary CSV omits must not be counted. A summary CSV row with ``met`` true
    but zero held coverage is a contradictory "met-target-yet-0-km2-coverage"
    state — an upstream data error, not real coverage — so it is tracked
    separately and excluded by ``should_include``.
    """

    included_names: frozenset[str]
    contradictory_names: frozenset[str]

    def should_include(self, scientific_name: str) -> bool:
        normalized = normalize_species_name(scientific_name)
        return (
            normalized in self.included_names
            and normalized not in self.contradictory_names
        )


def load_summary_csv_species_membership(
    summary_csv_path: Path,
) -> SummaryCsvSpeciesCoverage:
    """Read which species rows the summary CSV counts, flagging 0-km² contradictions.

    Only rows mapping to a known taxonomic bucket are counted, matching the
    bucket-gated counting already done on the species-record side (a species
    without a mapped class never contributes to the breakdown either way).
    """
    if not summary_csv_path.exists():
        raise FileNotFoundError(f"Summary CSV not found at {summary_csv_path}")

    included: set[str] = set()
    contradictory: set[str] = set()

    with summary_csv_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if (row.get("feature_type") or "").strip().lower() != "species":
                continue
            if normalize_summary_class(row.get("class") or "") is None:
                continue
            name = normalize_species_name(row.get("feature") or "")
            if not name:
                continue
            included.add(name)
            if is_met_with_zero_held(row):
                contradictory.add(name)

    return SummaryCsvSpeciesCoverage(
        included_names=frozenset(included),
        contradictory_names=frozenset(contradictory),
    )


def is_met_with_zero_held(row: dict[str, Any]) -> bool:
    """A summary CSV row claiming its target was met while holding no coverage.

    This is a science-team data error, not a real result: such a species is
    left out of species counts entirely, neither met nor not met (UCS-205).
    """
    return _parse_bool(row.get("met")) and _held_is_zero(row)


def _held_is_zero(row: dict[str, Any]) -> bool:
    # absolute_held_km2 is the real area held; absolute_held is a Mesa
    # planning-unit cell count, not an area, so it's not usable for a "0 km2"
    # check. relative_held (a 0-1 fraction) is the fallback for formats that
    # carry no km2 column at all.
    held = _parse_optional_float(row.get("absolute_held_km2"))
    if held is None:
        held = _parse_optional_float(row.get("relative_held"))
    return held is not None and held <= 0


def _parse_optional_float(value: Any) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def species_lookup_by_name(records: list[SpeciesRecord]) -> dict[str, SpeciesRecord]:
    """Build a lookup keyed like summary CSV feature names."""
    return {normalize_species_name(record.scientific_name): record for record in records}


def compute_species_group_coverage_details(
    summary_csv_path: Path,
    species_records: list[SpeciesRecord],
) -> dict[str, Any] | None:
    """Return per-group met/total counts and nested IUCN status counts.

    The per-solution summary CSV has one row per feature. Species rows are
    counted by normalized taxonomic class, with ``met`` interpreted per row.
    IUCN status comes from the existing species lookup CSV by scientific name.
    """
    if not summary_csv_path.exists():
        raise FileNotFoundError(f"Summary CSV not found at {summary_csv_path}")

    lookup = species_lookup_by_name(species_records)
    groups = {group: _GroupCount() for group in _GROUP_LABELS}
    total = _Count()
    unmatched_species_count = 0
    ignored_species_row_count = 0

    with summary_csv_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if (row.get("feature_type") or "").strip().lower() != "species":
                continue

            group = normalize_summary_class(row.get("class") or "")
            if group is None:
                ignored_species_row_count += 1
                continue

            met = _parse_bool(row.get("met"))
            status = "unknown"
            record = lookup.get(normalize_species_name(row.get("feature") or ""))
            if record is None:
                unmatched_species_count += 1
            else:
                status = _normalize_iucn_status(record.iucn_status)

            total.record(met)
            groups[group].record(met, status)

    if total.total == 0:
        return None

    return {
        "summary": total.as_dict(),
        "groups": {
            group: {
                "label": _GROUP_LABELS[group],
                **count.total.as_dict(),
                "iucnStatusBreakdown": {
                    status: status_count.as_dict()
                    for status, status_count in count.by_status.items()
                    if status_count.total > 0
                },
            }
            for group, count in groups.items()
            if count.total.total > 0
        },
        "unmatchedSpeciesCount": unmatched_species_count,
        "ignoredSpeciesRowCount": ignored_species_row_count,
    }


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"true", "1", "yes", "y"}


def _normalize_iucn_status(value: str) -> str:
    status = value.strip().upper()
    if status in {"CR", "EN", "VU", "NT", "LC", "DD"}:
        return status
    if status:
        return "other"
    return "unknown"


def normalize_species_name(value: str) -> str:
    normalized = value.replace("_", " ").strip().lower()
    return re.sub(r"\s+", " ", normalized)
