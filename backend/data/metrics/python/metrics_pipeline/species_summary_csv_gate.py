"""Release gate: species totals shown in the UI follow each solution's summary CSV.

The scientists' per-solution summary CSV decides which species count (UCS-205,
UCS-410). For every land solution, the species total the UI shows is

    count(species rows in the solution's summary CSV)
      - count(those rows whose total range is 0 km2)

which is about 8,123 for most national solutions (8,129 rows, 6 with no
modelled range). It is never the species catalog / GeoTIFF count (8,300),
which stays internal bookkeeping (speciesCompleteness, the species exception
contract, pool sizes).

This gate reads the summary CSV itself, independently of the pipeline, and
checks each regular metrics document against it:

(a) #2 ``species_groups_protected``: every national species total
    (``details.summary.totalSpeciesCount`` and, for reference-threshold
    solutions, each ``details.thresholdOutcomes[].details.summary``) equals the
    CSV total above.
(b) #28 ``species_pct_of_national``: in every scope, the value equals the
    species present in the scope (the sum of richness #21-#25) divided by that
    same CSV total, times 100. No #2 total, #28 denominator or #28 note equals
    the species catalog count.

Rows that are excluded: ``total_amount`` exactly 0 (the same rule as
``conservation_goals._has_zero_range``; NA or missing is kept) and rows
claiming ``met`` with zero held coverage (``is_met_with_zero_held``, a
science-team data error the pipeline already leaves out of every count).

A summary CSV with no species rows (national ecosystem-only solutions) means
the solution does not target species; the pipeline then counts the pinned
species universe (UCS-205), the union of species rows across the release's
species-bearing summary CSVs. A universe species is excluded when every row
listing it in those source CSVs has a total range of 0 km2.

SIRAP (regional) solutions: the packet summary CSV's ``total_amount`` is the
regional range, and a SIRAP document's "national" scope is the SIRAP region.
#28 still divides by Colombia's species (``sirap_packet.
summary_csv_national_species_total``): the CSV's species, less met-with-zero-
held rows, that have a modelled national range in the pinned species lookup
and are not zero-range universe species (8,123, never 8,129).
The gate checks #28 and the catalog-count rule against that total and does
not compare #2's regional totals with it.

Species matrices: every summary-CSV species with a nonzero total range must
have a Calculator A sparse matrix, i.e. an ``available`` row in the
species-goals catalog step 4 reads (``--species-goals-root``). Otherwise the
pipeline cannot see the species and every total silently comes out short, so
the gate names the solution and the missing species. Ecosystem-only solutions
check the universe species that have a range in some source CSV. SIRAP
packets carry their own regional matrices and are not checked against the
national catalog.

Every failure is reported per solution; anything the gate cannot read (no
manifest entry, no summary CSV, a checksum mismatch) fails closed.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlsplit

from compact_metrics import is_compact_document, to_verbose_document
from conservation_goals import _has_zero_range as has_zero_range
from local_io import cached_download
from metrics_contract import (
    PROVENANCE_KEY,
    SPECIES_RECONCILIATION_KEY,
    release_gate_allows_species_derivation,
)
from release_config import _find_release_config
from sirap_packet import download_pinned
from blob_manifest import is_sirap_solution
from species_summary_checks import (
    GROUPS_PROTECTED,
    PCT_OF_NATIONAL,
    RICHNESS_BY_BUCKET,
    SKIPPED_SCOPE_STATUSES,
    UNFINISHED_STATUSES,
    DocumentCheck,
    _rows_by_id,
    _species_all_unfilled,
    check_document,
    discover_metric_documents,
)
from species_taxonomy import class_bucket
from species_universe import (
    SPECIES_UNIVERSE_FORMAT,
    SpeciesUniverseError,
    load_pinned_zero_range_species,
    universe_zero_range_names,
)
from summary_metadata import resolve_summary_csv_url
from summary_species_coverage import is_met_with_zero_held, normalize_species_name

# #28 is written as an unrounded float (verbose and compact alike), so a
# correct value matches present / total * 100 to float precision. A wrong
# denominator is off by far more: 8,123 vs 8,300 moves even a 1-species scope
# by ~3e-4 percentage points.
PCT_ABS_TOLERANCE = 1e-9
PCT_REL_TOLERANCE = 1e-9


class SummaryCsvGateError(RuntimeError):
    """The gate cannot establish a solution's summary-CSV species total."""


@dataclass(frozen=True)
class SummaryCsvSpeciesTotal:
    """The species total a solution's summary CSV says the UI may show."""

    source: str
    listed: int  # species rows with a mapped taxonomic class
    excluded: int  # of those, rows with total range 0 km2 (or met with 0 held)
    from_species_universe: bool = False
    # False for SIRAP packets, whose "national" scope is the SIRAP region:
    # #2's totals there are regional and are not compared with ``total``.
    national_scope_is_country: bool = True
    excluded_reason: str = "with total range 0 km2"
    # Species with a nonzero range that the solution counts (CSV rows, or the
    # universe for ecosystem-only solutions); None when not checked (SIRAP).
    ranged_species: frozenset[str] | None = None

    @property
    def total(self) -> int:
        return self.listed - self.excluded

    def describe(self) -> str:
        listed = "pinned species-universe species" if self.from_species_universe else "summary-CSV species"
        return (
            f"{self.total:,} = {self.listed:,} {listed} - {self.excluded:,} "
            f"{self.excluded_reason} ({self.source})"
        )


def _species_rows(path: Path) -> Iterable[tuple[str, dict[str, Any]]]:
    """(normalized name, row) for each species row with a mapped class.

    The same rows ``summary_species_coverage.load_summary_csv_species_membership``
    admits, so the gate counts exactly the species the pipeline's filter sees.
    """

    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            declared = row.get("feature_type") or row.get("type") or ""
            if declared.strip().lower() != "species":
                continue
            if class_bucket(row.get("class") or "") is None:
                continue
            name = normalize_species_name(row.get("feature") or "")
            if name:
                yield name, row


def read_summary_csv_species(
    path: Path, *, zero_range_excludes: bool = True
) -> tuple[frozenset[str], frozenset[str]]:
    """(listed species, excluded species) from one summary CSV.

    ``zero_range_excludes=False`` keeps rows with ``total_amount`` 0 (a SIRAP
    CSV's range is regional) and excludes only met-with-zero-held rows.
    """

    listed: set[str] = set()
    excluded: set[str] = set()
    for name, row in _species_rows(path):
        listed.add(name)
        if (zero_range_excludes and has_zero_range(row)) or is_met_with_zero_held(row):
            excluded.add(name)
    return frozenset(listed), frozenset(excluded)


def _ranged_csv_species(path: Path) -> frozenset[str]:
    """Species rows whose ``total_amount`` parses to a number above 0."""

    ranged: set[str] = set()
    for name, row in _species_rows(path):
        text = str(row.get("total_amount") or "").strip()
        try:
            if text and text.upper() != "NA" and float(text) > 0:
                ranged.add(name)
        except ValueError:
            continue
    return frozenset(ranged)


def load_matrix_species(species_goals_root: Path) -> frozenset[str]:
    """Normalized names of the species with a Calculator A sparse matrix.

    The ``available`` rows of the species-goals catalog step 4 reconciles from.
    """

    from species_goals import catalog_path, validate_catalog

    path = catalog_path(species_goals_root)
    if not path.is_file():
        raise SummaryCsvGateError(f"species-goals catalog is missing: {path}")
    catalog = validate_catalog(json.loads(path.read_text(encoding="utf-8")))
    layout = list(catalog["rowLayout"])
    name_index = layout.index("scientificName")
    availability_index = layout.index("availability")
    return frozenset(
        normalize_species_name(str(row[name_index]))
        for row in catalog["rows"]
        if row[availability_index] == "available"
    )


def national_range_species(pinned_metadata_path: Path | None = None) -> frozenset[str]:
    """Species with a modelled national range (range_km2 > 0) in the pinned lookup."""

    from species_pinned_metadata import default_pinned_metadata_path, load_pinned_species_metadata

    _document, records = load_pinned_species_metadata(
        pinned_metadata_path or default_pinned_metadata_path()
    )
    return frozenset(
        normalize_species_name(record.scientific_name)
        for record in records
        if (record.range_km2 or 0) > 0
    )


def _universe_names() -> frozenset[str]:
    from species_universe import load_pinned_species_universe

    return load_pinned_species_universe().included_names


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class UniverseRanges:
    names: frozenset[str]  # every pinned species-universe species
    zero_range: frozenset[str]  # no range in any of the universe's source CSVs
    source: str


@lru_cache(maxsize=4)
def universe_ranges(cache_dir: Path, force_download: bool = False) -> UniverseRanges:
    """The pinned species universe and its zero-range species, from its sources.

    Reads the universe pinned in the release contract (checking its SHA-256)
    and each of its source summary CSVs (checking each source's SHA-256), so
    the zero-range status comes from the same CSVs the universe was built from.
    The pipeline's own pinned zero-range list (``speciesZeroRange``, used by
    the SIRAP path) must name exactly these species, or the gate fails closed.
    """

    config_path = _find_release_config()
    pin = json.loads(config_path.read_text(encoding="utf-8")).get("speciesUniverse")
    if not isinstance(pin, dict) or not pin.get("path") or not pin.get("sha256"):
        raise SummaryCsvGateError(f"{config_path} pins no speciesUniverse path and sha256")
    universe_path = config_path.parent.parent / pin["path"]
    if _sha256(universe_path) != pin["sha256"]:
        raise SummaryCsvGateError(
            f"pinned species universe {universe_path} does not match its pinned SHA-256"
        )
    document = json.loads(universe_path.read_text(encoding="utf-8"))
    if document.get("format") != SPECIES_UNIVERSE_FORMAT:
        raise SummaryCsvGateError(f"{universe_path} is not {SPECIES_UNIVERSE_FORMAT}")
    sources = document.get("sources") or []
    if not sources:
        raise SummaryCsvGateError(f"{universe_path} lists no source summary CSVs")
    source_paths = {
        source["source"]: cached_download(source["source"], cache_dir, force=force_download).path
        for source in sources
    }
    try:
        zero_range = universe_zero_range_names(document, source_paths)
        pinned = load_pinned_zero_range_species()
    except SpeciesUniverseError as exc:
        raise SummaryCsvGateError(str(exc)) from exc
    if pinned != zero_range:
        raise SummaryCsvGateError(
            "the pinned zero-range species list (speciesZeroRange) names "
            f"{sorted(pinned ^ zero_range)[:5]} differently from the universe's source "
            "CSVs; rebuild it with species_universe.py --zero-range-of-pinned-universe"
        )
    return UniverseRanges(
        names=frozenset(
            normalize_species_name(entry["scientificName"]) for entry in document["species"]
        ),
        zero_range=zero_range,
        source=f"{universe_path.name}, {len(sources)} source CSVs",
    )


def universe_species_total(cache_dir: Path, force_download: bool = False) -> SummaryCsvSpeciesTotal:
    """The pinned species universe's total, less species with no range anywhere."""

    ranges = universe_ranges(cache_dir, force_download)
    return SummaryCsvSpeciesTotal(
        source=ranges.source,
        listed=len(ranges.names),
        excluded=len(ranges.names & ranges.zero_range),
        from_species_universe=True,
        ranged_species=ranges.names - ranges.zero_range,
    )


def resolve_summary_csv(
    solution_id: str,
    solution_entry: Mapping[str, Any] | None,
    cache_dir: Path,
    force_download: bool = False,
) -> tuple[str, Path]:
    """(URL, local path) of the summary CSV main.py and step 3 count species from.

    Mirrors ``species_summary_reconciliation.resolve_solution_coverage_filter``
    and ``main._resolve_species_coverage_filter``: SIRAP solutions use their
    packet's pinned ``authoritativeSummary``; national solutions resolve the
    CSV from ``metadataUrl``. Raises instead of guessing.
    """

    if solution_entry is None:
        raise SummaryCsvGateError(
            f"{solution_id}: not in the solution manifest, so its summary CSV is unknown"
        )
    solution = {**solution_entry, "id": solution_id}
    if is_sirap_solution(solution):
        binding = (solution.get("regionalInputPacket") or {}).get("authoritativeSummary")
        if not isinstance(binding, dict) or not binding.get("url"):
            raise SummaryCsvGateError(
                f"{solution_id}: SIRAP solution has no regionalInputPacket.authoritativeSummary"
            )
        return str(binding["url"]), download_pinned(binding, cache_dir, force=force_download).path
    metadata_url = str(solution.get("metadataUrl") or "")
    if not metadata_url:
        raise SummaryCsvGateError(f"{solution_id}: manifest entry has no metadataUrl")
    download_url = str(solution.get("_localMetadataUrl") or metadata_url)
    metadata_document = None
    if urlsplit(download_url).path.lower().endswith(".json"):
        download = cached_download(download_url, cache_dir, force=force_download)
        metadata_document = json.loads(download.path.read_text(encoding="utf-8"))
    csv_url = resolve_summary_csv_url(download_url, metadata_document=metadata_document)
    return csv_url, cached_download(csv_url, cache_dir, force=force_download).path


def solution_species_total(
    solution_id: str,
    solution_entry: Mapping[str, Any] | None,
    cache_dir: Path,
    force_download: bool = False,
    *,
    universe_total: Callable[[], SummaryCsvSpeciesTotal] | None = None,
    national_range: Callable[[], frozenset[str]] | None = None,
    universe_names: Callable[[], frozenset[str]] | None = None,
    zero_range: Callable[[], frozenset[str]] | None = None,
) -> SummaryCsvSpeciesTotal:
    csv_url, path = resolve_summary_csv(solution_id, solution_entry, cache_dir, force_download)
    if is_sirap_solution({**(solution_entry or {}), "id": solution_id}):
        listed, excluded = read_summary_csv_species(path, zero_range_excludes=False)
        source = csv_url
        if not listed:
            listed, excluded = (universe_names or _universe_names)(), frozenset()
            source = "pinned species universe"
        ranged = (national_range or national_range_species)()
        no_range = (
            zero_range() if zero_range is not None
            else universe_ranges(cache_dir, force_download).zero_range
        )
        counted = listed - excluded
        return SummaryCsvSpeciesTotal(
            source=source,
            listed=len(listed),
            excluded=len(excluded | (counted - ranged) | (counted & no_range)),
            national_scope_is_country=False,
            excluded_reason=(
                "met with 0 held, with no modelled national range in the pinned "
                "species lookup, or with 0 km2 range in every summary CSV"
            ),
        )
    listed, excluded = read_summary_csv_species(path)
    if listed:
        return SummaryCsvSpeciesTotal(
            source=csv_url,
            listed=len(listed),
            excluded=len(excluded),
            ranged_species=_ranged_csv_species(path),
        )
    # No species rows: the solution does not target species and the pipeline
    # counts the pinned species universe instead (UCS-205).
    if universe_total is None:
        return universe_species_total(cache_dir, force_download)
    return universe_total()


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return float(value)


def _catalog_count(document: Mapping[str, Any]) -> int | None:
    """The species catalog / GeoTIFF count, which no UI denominator may equal."""

    provenance = document.get(PROVENANCE_KEY) or {}
    stamp = provenance.get(SPECIES_RECONCILIATION_KEY) if isinstance(provenance, dict) else None
    pools = stamp.get("poolSizes") if isinstance(stamp, dict) else None
    completeness = document.get("speciesCompleteness")
    for candidate in (
        completeness.get("catalogTotal") if isinstance(completeness, dict) else None,
        pools.get("totalNonFish") if isinstance(pools, dict) else None,
    ):
        value = _numeric(candidate)
        if value:
            return int(value)
    return None


def _group_totals(row: Mapping[str, Any]) -> list[tuple[str, float | None]]:
    """(label, totalSpeciesCount) for each species total a #2 row shows."""

    details = row.get("details")
    if not isinstance(details, dict):
        return []
    totals: list[tuple[str, float | None]] = []
    summary = details.get("summary")
    if isinstance(summary, dict):
        totals.append(("summary", _numeric(summary.get("totalSpeciesCount"))))
    for outcome in details.get("thresholdOutcomes") or []:
        if not isinstance(outcome, dict):
            continue
        outcome_details = outcome.get("details")
        outcome_summary = outcome_details.get("summary") if isinstance(outcome_details, dict) else None
        totals.append(
            (
                f"{_numeric(outcome.get('targetPercent')) or 0:g}% reference outcome",
                _numeric(outcome_summary.get("totalSpeciesCount"))
                if isinstance(outcome_summary, dict)
                else None,
            )
        )
    return totals


def _check_national_group_totals(
    national: Mapping[str, Any],
    expected: SummaryCsvSpeciesTotal,
    issues: list[str],
) -> None:
    if not national:
        issues.append("no national scope, so #2's national species total cannot be checked")
        return
    for scope_id, scope in national.items():
        label = f"national/{scope_id}"
        row = _rows_by_id(scope).get(GROUPS_PROTECTED) if isinstance(scope, dict) else None
        if row is None:
            issues.append(f"{label}: {GROUPS_PROTECTED} (#2) is missing")
            continue
        totals = _group_totals(row)
        if not totals:
            issues.append(
                f"{label}: {GROUPS_PROTECTED} (#2) shows no species total "
                f"(status {row.get('status')!r}); expected {expected.describe()}"
            )
            continue
        for which, total in totals:
            if total is None:
                issues.append(f"{label}: {GROUPS_PROTECTED} (#2) {which} has no totalSpeciesCount")
            elif total != expected.total:
                issues.append(
                    f"{label}: {GROUPS_PROTECTED} (#2) {which} totalSpeciesCount is "
                    f"{total:,.0f}, expected {expected.describe()}"
                )


def _check_pct_of_national(
    geographies: Mapping[str, Any],
    expected: SummaryCsvSpeciesTotal,
    catalog_count: int | None,
    issues: list[str],
) -> None:
    """#28 in every scope = present / summary-CSV total * 100; never / catalog."""

    total = expected.total
    catalog_note = f"{catalog_count:,}" if catalog_count and catalog_count != total else None
    for level, scopes in geographies.items():
        if not isinstance(scopes, dict):
            continue
        checked = 0
        failures: list[str] = []
        catalog_denominators = 0
        catalog_notes = 0
        for scope_id, scope in scopes.items():
            if not isinstance(scope, dict):
                continue
            rows = _rows_by_id(scope)
            row = rows.get(PCT_OF_NATIONAL)
            if row is None or row.get("status") in UNFINISHED_STATUSES | SKIPPED_SCOPE_STATUSES:
                continue  # check_document reports missing or unfinished rows
            pct = _numeric(row.get("value"))
            richness = [_numeric((rows.get(metric_id) or {}).get("value")) for metric_id in RICHNESS_BY_BUCKET.values()]
            if pct is None or any(value is None for value in richness):
                continue  # check_document reports non-numeric values
            checked += 1
            present = sum(richness)  # type: ignore[arg-type]
            if catalog_note and catalog_note in str(row.get("notes") or ""):
                catalog_notes += 1
            wanted = present / total * 100.0
            if math.isclose(pct, wanted, rel_tol=PCT_REL_TOLERANCE, abs_tol=PCT_ABS_TOLERANCE):
                continue
            implied = present * 100.0 / pct if pct > 0 else None
            if implied is not None and catalog_count and round(implied) == catalog_count:
                catalog_denominators += 1
            failures.append(
                f"{level}/{scope_id}: {pct:.6g}% != 100 x {present:,.0f} present / "
                f"{total:,} = {wanted:.6g}%"
                + (f" (implied denominator {implied:,.1f})" if implied is not None else "")
            )
        if failures:
            issues.append(
                f"{PCT_OF_NATIONAL} (#28) does not divide by the summary-CSV total in "
                f"{len(failures):,} of {checked:,} {level} scope(s); expected "
                f"denominator {expected.describe()}; e.g. {failures[0]}"
            )
        if catalog_denominators:
            issues.append(
                f"{PCT_OF_NATIONAL} (#28) divides by the species catalog count "
                f"({catalog_count:,}) in {catalog_denominators:,} {level} scope(s)"
            )
        if catalog_notes:
            issues.append(
                f"{PCT_OF_NATIONAL} (#28) note cites the species catalog count "
                f"({catalog_note}) in {catalog_notes:,} {level} scope(s)"
            )


def _check_no_catalog_group_totals(
    geographies: Mapping[str, Any],
    catalog_count: int | None,
    expected_total: int,
    issues: list[str],
    *,
    include_national: bool = False,
) -> None:
    if not catalog_count or catalog_count == expected_total:
        return
    for level, scopes in geographies.items():
        if (level == "national" and not include_national) or not isinstance(scopes, dict):
            continue  # the national totals are compared exactly above
        hits = [
            scope_id
            for scope_id, scope in scopes.items()
            if isinstance(scope, dict)
            for _which, total in _group_totals(_rows_by_id(scope).get(GROUPS_PROTECTED) or {})
            if total == catalog_count
        ]
        if hits:
            issues.append(
                f"{GROUPS_PROTECTED} (#2) shows the species catalog count "
                f"({catalog_count:,}) as a species total in {len(hits):,} {level} "
                f"scope(s), e.g. {level}/{hits[0]}"
            )


def missing_matrix_issue(
    expected: SummaryCsvSpeciesTotal, matrix_species: frozenset[str]
) -> str | None:
    """A CSV species with a nonzero range but no sparse matrix, or None."""

    if expected.ranged_species is None:
        return None
    missing = sorted(expected.ranged_species - matrix_species)
    if not missing:
        return None
    shown = ", ".join(missing[:10]) + (f" (+{len(missing) - 10:,} more)" if len(missing) > 10 else "")
    return (
        f"{len(missing):,} species with a nonzero range in {expected.source} have no "
        f"species matrix in the pinned inputs (species-goals catalog), so every "
        f"species total would come out short: {shown}"
    )


def check_document_against_summary_csv(
    document: Mapping[str, Any],
    expected: SummaryCsvSpeciesTotal,
) -> list[str]:
    """Issues with a land document's user-facing species totals; [] when it passes."""

    verbose = to_verbose_document(dict(document)) if is_compact_document(dict(document)) else document
    geographies = verbose.get("geographies")
    if not isinstance(geographies, dict) or not geographies:
        return ["document has no geographies"]
    if expected.total <= 0:
        return [f"summary-CSV species total is {expected.describe()}; nothing to divide by"]
    catalog_count = _catalog_count(verbose)
    issues: list[str] = []
    national = geographies.get("national")
    if expected.national_scope_is_country:
        _check_national_group_totals(national if isinstance(national, dict) else {}, expected, issues)
    _check_no_catalog_group_totals(
        geographies, catalog_count, expected.total, issues,
        include_national=not expected.national_scope_is_country,
    )
    _check_pct_of_national(geographies, expected, catalog_count, issues)
    return issues


def _gate_applies(document: Mapping[str, Any]) -> bool:
    provenance = document.get(PROVENANCE_KEY)
    if not isinstance(provenance, dict) or provenance.get("solutionDomain") != "land":
        return False
    geographies = document.get("geographies")
    return not (
        isinstance(geographies, dict)
        and release_gate_allows_species_derivation(dict(document))
        and _species_all_unfilled(geographies)
    )


def check_paths_with_summary_csvs(
    paths: Iterable[Path],
    solution_entries: Mapping[str, Mapping[str, Any]],
    cache_dir: Path,
    force_download: bool = False,
    *,
    matrix_species: frozenset[str],
) -> list[DocumentCheck]:
    """``species_summary_checks.check_paths`` plus the summary-CSV gate.

    Each document is parsed once. A land document the sanity checks would
    check is also checked against its own summary CSV; marine and unfilled
    ``--skip-species`` documents stay skipped.
    """

    results: list[DocumentCheck] = []
    for path in discover_metric_documents(paths):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            results.append(DocumentCheck(path=str(path), solution_id=None, issues=[f"unreadable: {exc}"]))
            continue
        if not isinstance(document, dict) or not (
            "geographies" in document or is_compact_document(document)
        ):
            continue  # not a regular metrics document
        solution_id = document.get("solutionId")
        try:
            result = check_document(document, path=str(path))
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            result = DocumentCheck(
                path=str(path),
                solution_id=solution_id,
                issues=[f"could not be checked: {type(exc).__name__}: {exc}"],
            )
        try:
            verbose = to_verbose_document(document) if is_compact_document(document) else document
            if result.skipped is None and _gate_applies(verbose):
                expected = solution_species_total(
                    str(solution_id),
                    solution_entries.get(str(solution_id)),
                    cache_dir,
                    force_download,
                )
                missing = missing_matrix_issue(expected, matrix_species)
                if missing is not None:
                    result.issues.append(f"summary-CSV gate: {missing}")
                result.issues.extend(
                    f"summary-CSV gate: {issue}"
                    for issue in check_document_against_summary_csv(verbose, expected)
                )
        except Exception as exc:  # noqa: BLE001 - the gate fails closed on anything it cannot read
            result.issues.append(
                f"summary-CSV gate could not check it: {type(exc).__name__}: {exc}"
            )
        results.append(result)
    return results


def load_solution_entries(path: Path) -> dict[str, dict[str, Any]]:
    """Solution manifest entries by id (the manifest step 3 reconciled with)."""

    raw = json.loads(path.read_text(encoding="utf-8"))
    solutions = raw.get("solutions") if isinstance(raw, dict) else None
    if not isinstance(solutions, list):
        raise ValueError(f"{path} has no 'solutions' array")
    entries: dict[str, dict[str, Any]] = {}
    for entry in solutions:
        if not isinstance(entry, dict):
            continue
        solution_id = entry.get("id") or entry.get("solutionId")
        if isinstance(solution_id, str) and solution_id:
            entries[solution_id] = {"id": solution_id, **entry}
    return entries
