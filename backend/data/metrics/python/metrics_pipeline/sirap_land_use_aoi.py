"""SIRAP land use of the AOI (#73-#77) from the packet coberturas support.

A SIRAP solution raster stores unselected planning units as nodata, so its
valid mask is the selection. ``land_use_*_pct_of_aoi`` computed from that mask
has the selection as its denominator and repeats ``land_use_*_pct`` (#51-#56).

The SIRAP AOI is instead the valid cells of the packet coberturas raster on
the packet grid, intersected with the boundary mask for departments and
municipalities. ``backfill_sirap_land_use_of_aoi.py`` used this denominator for
the published 3.7.1 SIRAP batch; this module reuses its loader
(``load_packet_clc``) and calculator (``compute_land_use_of_aoi_percents``) so
the pipeline produces the same values without a backfill step.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from backfill_land_use_of_aoi import (
    LAND_USE_OF_AOI_LAYER_BY_METRIC_ID,
    SourcePinError,
    compute_land_use_of_aoi_percents,
    load_packet_clc,
)
from blob_manifest import SIRAP_CLASSIC_IDEAM_SELECTED_VALUES
from raster_metrics import RasterFingerprint, SolutionRaster

SIRAP_LAND_USE_AOI_LAYER_IDS: tuple[str, ...] = tuple(
    dict.fromkeys(LAND_USE_OF_AOI_LAYER_BY_METRIC_ID.values())
)


@dataclass(frozen=True)
class SirapLandUseAoi:
    """Packet coberturas AOI support and class masks on one packet grid."""

    raster: SolutionRaster
    layer_masks: Mapping[str, np.ndarray]
    source_url: str
    source_sha256: str

    def percents(
        self, boundary_mask: np.ndarray | None = None
    ) -> dict[str, float | None]:
        """Return #73-#77 for the packet AOI, or its part inside a boundary."""

        scoped = (
            self.raster
            if boundary_mask is None
            else self.raster.with_boundary_mask(boundary_mask)
        )
        return compute_land_use_of_aoi_percents(scoped, self.layer_masks)


def packet_coberturas_source(
    bindings: Mapping[str, Mapping[str, Any]],
) -> tuple[str, str]:
    """Return the one (url, sha256) every land-use-of-AOI layer binds to.

    Fails closed when a binding is missing, unpinned, points at a different
    raster, or uses class IDs other than classic IDEAM Level 1.
    """

    sources: set[tuple[str, str]] = set()
    for layer_id in SIRAP_LAND_USE_AOI_LAYER_IDS:
        binding = bindings.get(layer_id)
        if not isinstance(binding, Mapping):
            raise SourcePinError(f"SIRAP packet has no binding for {layer_id}.")
        url = binding.get("url")
        sha256 = binding.get("sha256")
        if not isinstance(url, str) or not url.strip():
            raise SourcePinError(f"SIRAP packet binding {layer_id} has no url.")
        if not isinstance(sha256, str) or len(sha256) != 64:
            raise SourcePinError(f"SIRAP packet binding {layer_id} has no sha256.")
        rendering = binding.get("rendering")
        selected = rendering.get("selectedValue") if isinstance(rendering, Mapping) else None
        expected = SIRAP_CLASSIC_IDEAM_SELECTED_VALUES.get(layer_id)
        if selected != expected:
            raise SourcePinError(
                f"SIRAP packet binding {layer_id} selects class {selected!r}; "
                f"classic IDEAM Level 1 expects {expected!r}."
            )
        sources.add((url, sha256))
    if len(sources) != 1:
        raise SourcePinError(
            "SIRAP land-use-of-AOI layers must share one coberturas raster; "
            f"found {len(sources)}."
        )
    return next(iter(sources))


def load_sirap_land_use_aoi(
    aligned_clc_path: Path,
    target_fingerprint: RasterFingerprint,
    *,
    source_url: str,
    source_sha256: str,
) -> SirapLandUseAoi:
    """Load the AOI support from the packet coberturas aligned to the packet grid."""

    raster, layer_masks = load_packet_clc(aligned_clc_path)
    if not raster.fingerprint.matches(target_fingerprint):
        raise SourcePinError(
            f"Aligned packet coberturas {aligned_clc_path} is not on the solution grid."
        )
    return SirapLandUseAoi(
        raster=raster,
        layer_masks=layer_masks,
        source_url=source_url,
        source_sha256=source_sha256,
    )
