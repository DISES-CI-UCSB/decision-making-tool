"""The planning area of a regional (SIRAP) scenario: the cells the region's own ecosystem raster covers.

A regional solution raster stores unselected cells as nodata, so "cells with a value" means
"selected cells". Using it as the region makes every ecosystem look 100% covered (UCS-241).
The region's packet ecosystem raster (ecosistemas_IAVH_2024) covers every planning unit, and
counting its cells reproduces the region's summary CSV exactly.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from raster_metrics import RasterError, RasterFingerprint, read_reference_raster
from sirap_packet import download_pinned

ECOSYSTEM_LAYER_ID = "ecosistemas_IAVH_2024"


def _scope_label(value: str) -> str:
    ascii_value = unicodedata.normalize("NFD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", ascii_value.lower())


def region_scope_index(region_id: str, scopes: list[tuple[str, str]]) -> int:
    """Index of the one (id, name) scope that is the region; the app matches it the same way."""
    wanted = _scope_label(region_id)
    matches = [
        index
        for index, (scope_id, scope_name) in enumerate(scopes)
        if wanted and (wanted in _scope_label(scope_id) or wanted in _scope_label(scope_name))
    ]
    if len(matches) != 1:
        raise ValueError(f"Region {region_id!r} matches {len(matches)} SIRAP boundaries, expected 1.")
    return matches[0]


@dataclass(frozen=True)
class RegionalPlanningArea:
    region_id: str
    mask: np.ndarray
    source_url: str
    source_sha256: str

    @property
    def identity(self) -> dict[str, str]:
        return {
            "regionId": self.region_id,
            "raster": self.source_url,
            "rasterSha256": self.source_sha256,
        }

    def reporting_masks(
        self, geography_level: str, scopes: list[tuple[str, str, np.ndarray]]
    ) -> list[np.ndarray]:
        """Each boundary clipped to the planning area; the region's own boundary is all of it."""
        masks = [scope_mask & self.mask for _id, _name, scope_mask in scopes]
        if geography_level == "siraps":
            own = region_scope_index(self.region_id, [(item[0], item[1]) for item in scopes])
            masks[own] = self.mask
        return masks


def load_regional_planning_area(
    solution: dict[str, Any],
    fingerprint: RasterFingerprint,
    selected_mask: np.ndarray,
    cache_dir: Path,
    *,
    force: bool,
) -> RegionalPlanningArea:
    packet = solution["regionalInputPacket"]
    binding = packet["layers"][ECOSYSTEM_LAYER_ID]
    raster = read_reference_raster(download_pinned(binding, cache_dir, force=force).path)
    if not raster.fingerprint.matches(fingerprint):
        raise RasterError(f"{binding['url']} is not on the grid of solution {solution['id']!r}.")
    mask = np.asarray(raster.valid_mask, dtype=bool)
    if np.any(selected_mask & ~mask):
        raise RasterError(f"Solution {solution['id']!r} selects cells outside its planning area.")
    return RegionalPlanningArea(
        region_id=str(packet["regionId"]),
        mask=mask,
        source_url=str(binding["url"]),
        source_sha256=str(binding["sha256"]),
    )
