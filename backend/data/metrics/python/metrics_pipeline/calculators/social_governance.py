"""Social and governance territory overlap metrics.

Each function answers: "how many km² of the selected planning units fall
inside this legally recognised territory?"  Both metrics use a binary-overlap
calculation and are documented separately to make their distinct governance
contexts searchable and reviewable.

The layer mask parameter is a boolean numpy array aligned to the solution
raster (same shape, CRS, and transform).  Use raster_metrics.read_layer_mask
to produce it from a downloaded layer TIF.

Metrics implemented here
------------------------
  #59 — Indigenous Reserves Area (resguardos indígenas)
  #60 — Community Councils with Land Titles Area (consejos comunitarios titulados)
  #78 — % Overlap with Community Councils with Land Titles (comunidades, alone)
  #79 — % Overlap with Indigenous Reserves & Community Councils with Land Titles (combined union)
  #80 — Combined union Area (km²) — raw-area sibling of #79
"""

from __future__ import annotations

import numpy as np

from raster_metrics import SolutionRaster, overlap_km2


def indigenous_reservations_km2(raster: SolutionRaster, layer_mask: np.ndarray) -> float:
    """#59 — km² of selected area overlapping indigenous reservations (resguardos indígenas).

    Resguardos are legally recognised collective territories of indigenous
    communities in Colombia.  Overlap with the selected planning units
    captures how much indigenous territory is included in the conservation
    solution.
    """
    return overlap_km2(raster.selected_mask, layer_mask, raster.pixel_area_km2_per_row)


def community_councils_km2(raster: SolutionRaster, layer_mask: np.ndarray) -> float:
    """#60 — km² of selected area overlapping Afro-Colombian community councils (consejos comunitarios).

    Consejos comunitarios are the collective land governance bodies for
    Afro-Colombian communities, primarily along the Pacific and Atlantic
    coasts.  This metric tracks how much of those territories intersects the
    selected planning units.
    """
    return overlap_km2(raster.selected_mask, layer_mask, raster.pixel_area_km2_per_row)


def community_council_territory_percent_of_selected(
    raster: SolutionRaster, layer_mask: np.ndarray
) -> float | None:
    """#78 — % of selected area overlapping community councils with land titles.

    Uses the same 'comunidades' binary layer as the area metric #60, but
    expresses the result as a fraction of the selected area.
    Returns None when the selected area is zero.
    """
    selected_area = raster.selected_area_km2
    if selected_area == 0.0:
        return None
    overlap = overlap_km2(raster.selected_mask, layer_mask, raster.pixel_area_km2_per_row)
    return (overlap / selected_area) * 100.0


def indigenous_community_council_overlap_percent_of_selected(
    raster: SolutionRaster, layer_mask: np.ndarray
) -> float | None:
    """#79 — % of selected area overlapping the union of 'resguardos' and 'comunidades'.

    `layer_mask` here is already the union of both source layers (see
    raster_metrics.union_mask); this function is agnostic to how it was built.
    Returns None when the selected area is zero.
    """
    selected_area = raster.selected_area_km2
    if selected_area == 0.0:
        return None
    overlap = overlap_km2(raster.selected_mask, layer_mask, raster.pixel_area_km2_per_row)
    return (overlap / selected_area) * 100.0


def indigenous_community_council_overlap_km2(
    raster: SolutionRaster, layer_mask: np.ndarray
) -> float:
    """#80 — km² of selected area overlapping the union of 'resguardos' and 'comunidades'.

    The raw-area sibling of #79; `layer_mask` is already the pre-unioned mask.
    """
    return overlap_km2(raster.selected_mask, layer_mask, raster.pixel_area_km2_per_row)
