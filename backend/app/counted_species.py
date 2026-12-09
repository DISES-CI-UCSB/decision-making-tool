"""The species that custom-AOI species numbers count (UCS-410).

No species number the app shows may use the ~8,300-species GeoTIFF/catalog
pool. The national species total is the pinned species universe (the 8,129
species the science team's summary CSVs list) minus the species with a 0 km2
range in every source CSV (6), so 8,123 for catalog 3.8.0. The published
metrics already count this way (1a57019b, 99bbe89c, 934873e4); this module
gives live custom AOIs the same set:

- % of National Species Total (#28) divides by its size.
- Present counts (richness #21-#25, threatened #26, endemic #27, and #28's
  numerator) count only species in it.

Both input lists live in ``layer-manifest/species-universe`` and are pinned
by SHA-256 in ``layer-manifest/release-contract.json`` (``speciesUniverse``,
``speciesZeroRange``). The image carries them (see ``.dockerignore``). The
artifact builders (national and SIRAP) write the resulting list into each
runtime artifact as a checksummed file and record both pins under the
manifest's ``species_universe`` entry, with ``species_pool_sizes.total_non_fish``
set to its size. At runtime an artifact that records no universe, or one built
from other pins than the image's, has none: its species metrics report
``species_universe_unavailable`` (never a fallback to the catalog pool), and
first-boot bootstrap rebuilds it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .species_index import _install_metrics_pipeline_path

_install_metrics_pipeline_path()

from species_taxonomy import BUCKET_LABELS, class_bucket, normalize_class_name  # noqa: E402
from species_universe import (  # noqa: E402
    SpeciesUniverseError,
    load_species_universe,
    load_zero_range_species,
)
from summary_species_coverage import normalize_species_name  # noqa: E402

COUNTED_SPECIES_FORMAT = "counted-species-universe-v1"
BACKEND_ROOT = Path(__file__).resolve().parents[1]
RELEASE_CONTRACT_PATH = BACKEND_ROOT / "layer-manifest" / "release-contract.json"
# Where builders put the list inside an artifact folder.
ARTIFACT_RELATIVE_PATH = Path("sources") / "species-universe" / "counted-species-v1.json"
UNAVAILABLE_REASON = "species_universe_unavailable"


class SpeciesUniverseUnavailable(ValueError):
    """The counted species universe cannot be read or does not match its pins."""


@dataclass(frozen=True)
class SpeciesUniversePins:
    universe_sha256: str
    zero_range_sha256: str


@dataclass(frozen=True)
class CountedSpeciesUniverse:
    """Normalized names of the species every species count is limited to."""

    names: frozenset[str]
    pins: SpeciesUniversePins

    @property
    def species_count(self) -> int:
        return len(self.names)

    def counts(self, scientific_name: str) -> bool:
        return normalize_species_name(scientific_name) in self.names

    def metadata(self) -> dict[str, Any]:
        return {
            "status": "ready",
            "format": COUNTED_SPECIES_FORMAT,
            "species_count": self.species_count,
            "universe_sha256": self.pins.universe_sha256,
            "zero_range_sha256": self.pins.zero_range_sha256,
        }


def _contract_pin(contract: dict[str, Any], key: str, contract_path: Path) -> tuple[Path, str]:
    pin = contract.get(key)
    if not isinstance(pin, dict) or not pin.get("path") or not pin.get("sha256"):
        raise SpeciesUniverseUnavailable(f"{contract_path} pins no {key} path and sha256.")
    return contract_path.parent.parent / str(pin["path"]), str(pin["sha256"])


def _read_contract(contract_path: Path) -> dict[str, Any]:
    try:
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SpeciesUniverseUnavailable(f"cannot read release contract {contract_path}: {exc}") from exc
    if not isinstance(contract, dict):
        raise SpeciesUniverseUnavailable(f"{contract_path} is not a JSON object.")
    return contract


def release_pins(contract_path: Path | None = None) -> SpeciesUniversePins:
    """The universe and zero-range SHA-256 pins of the release contract in this image."""
    path = contract_path or RELEASE_CONTRACT_PATH
    contract = _read_contract(path)
    _, universe_sha256 = _contract_pin(contract, "speciesUniverse", path)
    _, zero_range_sha256 = _contract_pin(contract, "speciesZeroRange", path)
    return SpeciesUniversePins(universe_sha256=universe_sha256, zero_range_sha256=zero_range_sha256)


def build_counted_species_document(contract_path: Path | None = None) -> dict[str, Any]:
    """The pinned universe minus its zero-range species, checked against both pins."""
    path = contract_path or RELEASE_CONTRACT_PATH
    contract = _read_contract(path)
    universe_path, universe_sha256 = _contract_pin(contract, "speciesUniverse", path)
    zero_range_path, zero_range_sha256 = _contract_pin(contract, "speciesZeroRange", path)
    try:
        # Both loaders verify the SHA-256 pins and fail closed on any mismatch.
        load_species_universe(universe_path, universe_sha256)
        zero_range = load_zero_range_species(zero_range_path, zero_range_sha256, universe_sha256)
        universe = json.loads(universe_path.read_text(encoding="utf-8"))
    except (SpeciesUniverseError, OSError, ValueError, KeyError) as exc:
        raise SpeciesUniverseUnavailable(str(exc)) from exc

    species = [
        {"scientificName": entry["scientificName"], "class": entry["class"]}
        for entry in universe["species"]
        if normalize_species_name(entry["scientificName"]) not in zero_range
    ]
    by_group = {group: 0 for group in BUCKET_LABELS}
    for entry in species:
        group = class_bucket(normalize_class_name(entry["class"]))
        if group is not None:
            by_group[group] += 1
    return {
        "format": COUNTED_SPECIES_FORMAT,
        "rule": (
            "Species of the pinned summary-CSV species universe (speciesUniverse) "
            "minus the species with 0 km2 range in every source CSV (speciesZeroRange). "
            "Custom-AOI % of National Species Total divides by speciesCount; present "
            "counts count only these species."
        ),
        "universeSha256": universe_sha256,
        "zeroRangeSha256": zero_range_sha256,
        "speciesCount": len(species),
        "byGroup": by_group,
        "species": species,
    }


def species_pool_sizes(document: dict[str, Any]) -> dict[str, Any]:
    """species_pool_sizes for a runtime manifest: the counted universe, not the catalog pool."""
    return {
        "total_non_fish": int(document["speciesCount"]),
        "by_bucket": dict(document["byGroup"]),
        "source": COUNTED_SPECIES_FORMAT,
    }


def manifest_entry(document: dict[str, Any]) -> dict[str, Any]:
    """The fields of a manifest's species_universe entry that describe the list (path and checksum aside)."""
    return {
        "format": COUNTED_SPECIES_FORMAT,
        "species_count": int(document["speciesCount"]),
        "universe_sha256": document["universeSha256"],
        "zero_range_sha256": document["zeroRangeSha256"],
    }


def recorded_pins(entry: Any) -> SpeciesUniversePins | None:
    if not isinstance(entry, dict):
        return None
    universe_sha256 = entry.get("universe_sha256")
    zero_range_sha256 = entry.get("zero_range_sha256")
    if not isinstance(universe_sha256, str) or not isinstance(zero_range_sha256, str):
        return None
    return SpeciesUniversePins(universe_sha256=universe_sha256, zero_range_sha256=zero_range_sha256)


def pins_mismatch_reason(entry: Any, contract_path: Path | None = None) -> str | None:
    """Why a manifest's species_universe entry does not match this image's pins, or None.

    None also when the image's contract cannot be read: then nothing can be compared.
    """
    try:
        expected = release_pins(contract_path)
    except SpeciesUniverseUnavailable:
        return None
    recorded = recorded_pins(entry)
    if recorded is None:
        return "records no species universe"
    if recorded != expected:
        return (
            f"was built from species universe {recorded.universe_sha256[:12]} / "
            f"zero-range {recorded.zero_range_sha256[:12]}; this image pins "
            f"{expected.universe_sha256[:12]} / {expected.zero_range_sha256[:12]}"
        )
    return None


def artifact_stale_reason(manifest: dict[str, Any] | None, contract_path: Path | None = None) -> str | None:
    """Why an existing raster artifact must be rebuilt for this image's species universe, or None.

    Only raster custom-AOI artifacts (with a reference raster) carry species metrics, so a
    manifest without one (a placeholder or the tiny area-grid fixture) is left alone.
    """
    if not isinstance(manifest, dict) or not manifest.get("reference_raster_path"):
        return None
    return pins_mismatch_reason(manifest.get("species_universe"), contract_path)


def load_counted_species(path: Path, entry: dict[str, Any]) -> CountedSpeciesUniverse:
    """Read an artifact's counted species list (its checksum is verified by the caller)."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SpeciesUniverseUnavailable(f"cannot read counted species {path}: {exc}") from exc
    if not isinstance(document, dict) or document.get("format") != COUNTED_SPECIES_FORMAT:
        raise SpeciesUniverseUnavailable(f"{path} is not {COUNTED_SPECIES_FORMAT}.")
    pins = recorded_pins(entry)
    if pins is None or pins != SpeciesUniversePins(
        universe_sha256=str(document.get("universeSha256")),
        zero_range_sha256=str(document.get("zeroRangeSha256")),
    ):
        raise SpeciesUniverseUnavailable(f"{path} pins do not match the manifest's species_universe entry.")
    names = frozenset(
        normalize_species_name(str(item.get("scientificName") or ""))
        for item in document.get("species") or []
        if isinstance(item, dict)
    )
    names = frozenset(name for name in names if name)
    if len(names) != document.get("speciesCount") or len(names) != entry.get("species_count"):
        raise SpeciesUniverseUnavailable(f"{path} speciesCount does not match its species list.")
    if len(names) == 0:
        raise SpeciesUniverseUnavailable(f"{path} lists no species.")
    return CountedSpeciesUniverse(names=names, pins=pins)
