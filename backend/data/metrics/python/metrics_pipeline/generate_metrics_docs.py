"""Generate the metric reference section of README.md from METRIC_CATALOG.

    python generate_metrics_docs.py            # rewrite the generated block in README.md
    python generate_metrics_docs.py --check    # exit 1 if that block is out of date; writes nothing

Only the text between the BEGIN and END marker lines in README.md (next to this file) is
replaced; every byte outside them is kept. A missing or repeated marker stops the run.

Numbers, JSON keys, units, domains and SIRAP not-applicable status come from code:
``METRIC_CATALOG`` in metric_definitions.py and ``SIRAP_NOT_APPLICABLE_METRIC_IDS`` in
metrics_contract.py. The breakdown field lists come from ``ROW_LAYOUT`` and
``SCOPE_STATS_FIELDS`` in mec_compact.py and ``CATALOG_ROW_LAYOUT``, ``COMPACT_ROW_LAYOUT``
and the ``FLAG_*`` constants in species_goals.py.

Only three things live in this script, all keyed by metric ID (or breakdown field name):
the family grouping, the short tree label, and the plain-English meaning. A catalog metric
with no entry here, or an entry with no catalog metric, stops the run with a message.

metrics_contract, mec_compact and species_goals pull in numpy, rasterio, pyproj and shapely,
so those constants are read from their source text with ``ast`` instead of importing them.
metric_definitions has no heavy imports and is imported normally.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

PIPELINE_DIR = Path(__file__).resolve().parent
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

from metric_definitions import METRIC_CATALOG, MetricDefinition  # noqa: E402

OUTPUT_PATH = PIPELINE_DIR / "README.md"
BEGIN_MARKER = "<!-- BEGIN GENERATED METRICS: run generate_metrics_docs.py -->"
END_MARKER = "<!-- END GENERATED METRICS -->"
REGENERATE_COMMAND = "python backend/data/metrics/python/metrics_pipeline/generate_metrics_docs.py"

# Family key -> (letter heading, question the family answers). Order is output order.
FAMILIES: dict[str, tuple[str, str]] = {
    "A": ("Priority-area footprint", "How big is the selected area, in absolute terms and against its scope?"),
    "B": ("Conservation targets", "How many of the scenario's conservation goals does it meet?"),
    "C": ("Species", "How many species, of which kinds, have range inside the selected area?"),
    "D": ("Ecosystems", "How much of the selected area lies in ecosystems, and in the strategic ones?"),
    "E": ("Carbon", "How much carbon does the selected area hold?"),
    "F": ("Water and agriculture", "How much of the selected area supports water recharge or sits on agricultural land?"),
    "G": ("Land cover", "What land cover does the selected area have, and what does the whole AOI have?"),
    "H": ("Protected areas and territories", "How much of the selected area overlaps protected areas and collective territories?"),
}
# Groups outside the 8 land families: shown in their own section, not in the overview families.
MARINE = "marine"
DEFERRED = "deferred"

# metric ID -> (group, short tree label, plain-English meaning). Order inside a group is output order.
ENTRIES: dict[str, tuple[str, str, str]] = {
    # A. Priority-area footprint
    "national_contribution": ("A", "selected area % of national", "Selected area as a share of the national planning surface (of the boundary area for sub-national scopes)."),
    "priority_area_in_region": ("A", "priority area km²", "Area of the selected planning units inside the scope."),
    "priority_area_pct_of_region": ("A", "priority area % of scope", "Selected area as a share of the scope's valid area. Not applicable at national scope, where it would repeat #17."),
    # B. Conservation targets
    "conservation_goals_met": ("B", "% of goals met", "Share of the scenario's targeted summary rows whose target is met (the manifest's summary figure `pctTargetsMet`)."),
    "species_groups_protected": ("B", "species meeting target", "Species whose coverage meets the scenario's target; details split by taxonomic group and IUCN status."),
    "threatened_species_secured": ("B", "threatened species secured", "CR/EN/VU non-fish species whose coverage meets the scenario's target."),
    # C. Species
    "species_richness_mammals": ("C", "mammals", "Mammal species whose range overlaps the selected area."),
    "species_richness_birds": ("C", "birds", "Bird species whose range overlaps the selected area."),
    "species_richness_amphibians": ("C", "amphibians", "Amphibian species whose range overlaps the selected area."),
    "species_richness_reptiles": ("C", "reptiles", "Reptile species whose range overlaps the selected area."),
    "species_richness_plants": ("C", "plants", "Plant species whose range overlaps the selected area."),
    "threatened_species_count": ("C", "threatened", "CR/EN/VU non-fish species whose range overlaps the selected area."),
    "endemic_species_count": ("C", "endemic", "Colombia-endemic non-fish species with covered range in the scope."),
    "species_pct_of_national": ("C", "species % of national", "Species present as a share of the species total in the scenario's summary CSV (the national denominator)."),
    # D. Ecosystems
    "ecosystem_coverage": ("D", "all classified ecosystems", "Selected area inside classified ecosystems (IAvH 2024 ecosystem raster). The per-class detail is the ecosystem coverage breakdown."),
    "ecosystem_coverage_paramo": ("D", "páramo", "Selected area inside páramo."),
    "ecosystem_coverage_dry_forest": ("D", "dry forest", "Selected area inside tropical dry forest."),
    "ecosystem_coverage_wetlands": ("D", "wetlands", "Selected area inside wetlands."),
    "mangrove_coverage": ("D", "mangroves (land)", "Selected area inside mangroves (land solutions; the marine solution metric is a separate key)."),
    # E. Carbon
    "carbon_storage_biomass": ("E", "biomass carbon", "Biomass carbon (above and below ground) summed over the selected cells."),
    "carbon_biomass_total": ("E", "biomass carbon, total", "Same computation as #5 under the reporting label used for SIRAP, where #5 is not applicable."),
    "soil_organic_carbon": ("E", "soil organic carbon", "Soil organic carbon summed over the selected cells."),
    "carbon_pct_of_national": ("E", "biomass carbon % of national", "Selected biomass carbon as a share of the national biomass total."),
    # F. Water and agriculture
    "water_regulation_area": ("F", "water-recharge area", "Selected area on the moderate-to-high groundwater recharge zone."),
    "water_regulation_pct": ("F", "water-recharge % of selected", "Share of the selected area on the groundwater recharge zone."),
    "agricultural_area": ("F", "agricultural area", "Selected area on agricultural land (CORINE class 2 of `coberturas.tif`)."),
    # G. Land cover (CORINE level 1)
    "land_use_forests_and_semi_natural_areas_pct": ("G", "forest % of selected", "Share of the selected area that is forest or semi-natural."),
    "land_use_agricultural_areas_pct": ("G", "agricultural % of selected", "Share of the selected area that is agricultural."),
    "land_use_artificial_surfaces_pct": ("G", "artificial % of selected", "Share of the selected area that is artificial surface."),
    "land_use_wetlands_pct": ("G", "wetland % of selected", "Share of the selected area that is wetland."),
    "land_use_water_bodies_pct": ("G", "water % of selected", "Share of the selected area that is water body."),
    "land_use_forests_and_semi_natural_areas_pct_of_aoi": ("G", "forest % of AOI", "Forest or semi-natural share of the whole AOI (denominator is the AOI, not the selected cells)."),
    "land_use_agricultural_areas_pct_of_aoi": ("G", "agricultural % of AOI", "Agricultural share of the whole AOI."),
    "land_use_artificial_surfaces_pct_of_aoi": ("G", "artificial % of AOI", "Artificial-surface share of the whole AOI."),
    "land_use_wetlands_pct_of_aoi": ("G", "wetland % of AOI", "Wetland share of the whole AOI."),
    "land_use_water_bodies_pct_of_aoi": ("G", "water % of AOI", "Water-body share of the whole AOI."),
    # H. Protected areas and territories
    "protected_area_runap_km2": ("H", "RUNAP protected area km²", "Selected area inside RUNAP protected areas."),
    "national_parks_pct": ("H", "national parks % of selected", "Share of the selected area inside national parks."),
    "indigenous_reservations_area": ("H", "indigenous reserves km²", "Selected area inside indigenous reserves (resguardos)."),
    "indigenous_territory_pct": ("H", "indigenous reserves % of selected", "Share of the selected area inside indigenous reserves."),
    "community_councils_area": ("H", "community councils km²", "Selected area inside titled Afro-Colombian community councils."),
    "community_council_territory_pct": ("H", "community councils % of selected", "Share of the selected area inside titled community councils."),
    "indigenous_community_council_overlap_pct": ("H", "reserves or councils % of selected", "Share of the selected area inside the union of indigenous reserves and community councils."),
    "indigenous_community_council_overlap_km2": ("H", "reserves or councils km²", "Selected area inside the union of indigenous reserves and community councils."),
    # Marine (own section)
    "coral_reef_coverage": (MARINE, "coral reef", "Selected area on coral reef."),
    "marine_mangrove_coverage": (MARINE, "marine mangroves", "Selected area on marine mangroves; shares number #36 with the land `mangrove_coverage`."),
    "seagrass_coverage": (MARINE, "seagrass beds", "Selected area on seagrass beds."),
    # Deferred (own section)
    "agreement_area": (DEFERRED, "agreement area", "Area selected in both of two compared scenarios."),
    "unique_to_solution_a": (DEFERRED, "unique to A", "Area selected in scenario A but not B."),
    "unique_to_solution_b": (DEFERRED, "unique to B", "Area selected in scenario B but not A."),
}

# Breakdown field name -> plain-English meaning. Field names come from code; units follow the name suffix.
MEC_ROW_MEANINGS: dict[str, str] = {
    "scopeIndex": "Position of the scope in the file's `scopeCatalog`.",
    "classIndex": "Position of the ecosystem class in the file's `classCatalog`.",
    "ecosystemAreaKm2": "Area of the class inside the scope, independent of the scenario.",
    "preExistingCoverageKm2": "Class area on scenario raster value 2 (already protected, locked in).",
    "newPrioritizrCoverageKm2": "Class area on scenario raster value 1 (newly selected).",
}
MEC_SCOPE_MEANINGS: dict[str, str] = {
    "scopeAreaKm2": "Area of the scope on the ecosystem reference grid.",
    "classifiedKm2": "Part of the scope with a known ecosystem class.",
    "unclassifiedKm2": "Part of the scope with no ecosystem class (scope area minus classified).",
    "boundaryProvenanceRef": "Reference to the boundary source the scope was cut from.",
}
SPECIES_CATALOG_MEANINGS: dict[str, str] = {
    "speciesId": "Stable species identifier.",
    "scientificName": "Scientific name.",
    "group": "Taxonomic bucket (mammals, birds, amphibians, reptiles, plants).",
    "iucnStatus": "IUCN category.",
    "nationalRangeKm2": "Colombia-wide range area.",
    "availability": "`available`, or `unavailable` when an approved exception applies.",
}
SPECIES_COMPACT_MEANINGS: dict[str, str] = {
    "scopeIndex": "Position of the scope in the level's `scopeCatalog`.",
    "speciesIndex": "Position of the species in the shared species catalog.",
    "rangeAreaKm2": "Species range inside the scope.",
    "solutionCoveredAreaKm2": "Range covered by the scenario (pre-existing plus new).",
    "preExistingCoveredAreaKm2": "Range covered by already-protected (locked-in) cells.",
    "newPrioritizrCoveredAreaKm2": "Range covered by newly selected cells.",
    "configuredTargetPercent": "Per-species solver target, when one is configured.",
    "flags": "Bit flags; the bit values are listed under the table.",
}

MEC_SOURCE = "mec_compact.py"
SPECIES_SOURCE = "species_goals.py"


class CoverageError(Exception):
    """ENTRIES (or a breakdown meaning table) and the code disagree."""


def fail(message: str) -> None:
    raise CoverageError(f"generate_metrics_docs.py: {message}")


def read_source_constant(filename: str, name: str):
    """Literal value of a top-level ``NAME = <literal>`` in a pipeline source file, without importing it."""
    tree = ast.parse((PIPELINE_DIR / filename).read_text(encoding="utf-8"), filename=filename)
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            # frozenset({...}) / tuple([...]) wrappers: unwrap the single argument.
            if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and len(value.args) == 1:
                value = value.args[0]
            return ast.literal_eval(value)
    fail(f"{filename} has no top-level constant {name}; update generate_metrics_docs.py.")


def read_flag_constants(filename: str) -> list[tuple[str, int]]:
    tree = ast.parse((PIPELINE_DIR / filename).read_text(encoding="utf-8"), filename=filename)
    flags = []
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id.startswith("FLAG_")
        ):
            flags.append((node.targets[0].id, ast.literal_eval(node.value)))
    if not flags:
        fail(f"{filename} has no FLAG_* constants.")
    return flags


def check_coverage(catalog: tuple[MetricDefinition, ...]) -> None:
    catalog_ids = [d.metric_id for d in catalog]
    duplicates = sorted({i for i in catalog_ids if catalog_ids.count(i) > 1})
    if duplicates:
        fail(f"METRIC_CATALOG repeats metric_id {duplicates}.")
    missing = [i for i in catalog_ids if i not in ENTRIES]
    if missing:
        fail(
            f"METRIC_CATALOG metrics with no ENTRIES row: {missing}. "
            "Add family, tree label and meaning for each in generate_metrics_docs.py."
        )
    extra = [i for i in ENTRIES if i not in catalog_ids]
    if extra:
        fail(f"ENTRIES rows with no METRIC_CATALOG metric: {extra}. Remove or rename them.")
    for definition in catalog:
        group = ENTRIES[definition.metric_id][0]
        if group not in FAMILIES and group not in (MARINE, DEFERRED):
            fail(f"{definition.metric_id}: unknown group {group!r}.")
        if (definition.kind == "deferred_pairwise") != (group == DEFERRED):
            fail(f"{definition.metric_id}: group {group!r} disagrees with kind {definition.kind!r}.")
        is_marine_only = definition.applicable_domains == frozenset({"marine"})
        if is_marine_only != (group == MARINE):
            fail(f"{definition.metric_id}: group {group!r} disagrees with domains {sorted(definition.applicable_domains)}.")


def check_field_coverage(label: str, fields, meanings: dict[str, str]) -> None:
    missing = [f for f in fields if f not in meanings]
    extra = [f for f in meanings if f not in fields]
    if missing:
        fail(f"{label} fields with no meaning: {missing}. Add them in generate_metrics_docs.py.")
    if extra:
        fail(f"{label} meanings with no field in code: {extra}. Remove or rename them.")


def field_unit(field: str) -> str:
    if field.endswith("Km2"):
        return "km²"
    if field.endswith("Index"):
        return "index"
    if field.endswith("Percent"):
        return "%"
    if field == "flags":
        return "bitmask"
    return "-"


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def metrics_in(catalog, group: str) -> list[MetricDefinition]:
    by_id = {d.metric_id: d for d in catalog}
    return [by_id[i] for i, (g, _, _) in ENTRIES.items() if g == group]


CLASS_DEFS = (
    "    classDef root fill:#1f2937,stroke:#111827,color:#ffffff",
    "    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827",
    "    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827",
    "    classDef breakdown fill:#dcfce7,stroke:#16a34a,color:#111827",
    "    classDef sirapNA fill:#ffffff,stroke:#c2410c,stroke-width:2px,stroke-dasharray:5 3,color:#111827",
)


def mermaid(lines: list[str]) -> list[str]:
    body = "\n".join(lines)
    used = [d for d in CLASS_DEFS if f":::{d.split()[1]}" in body]
    return ["```mermaid", "flowchart LR", *lines, *used, "```"]


def label(text: str) -> str:
    assert '"' not in text and "<" not in text and ">" not in text, text
    return text


def overview_diagram(catalog, land_total: int) -> list[str]:
    lines = [f'    root["Metrics: {land_total} land metrics per scope"]:::root']
    for key, (title, _) in FAMILIES.items():
        count = len(metrics_in(catalog, key))
        lines.append(f'    root --> f{key}["{label(key)}. {label(title)} ({count})"]:::family')
    lines.append('    root --> files["Breakdown files"]:::breakdown')
    for node, text in (
        ("mec", "ecosystem coverage breakdown"),
        ("spp", "species coverage breakdown"),
        ("goals", "goals file"),
    ):
        lines.append(f'    files --> {node}["{text}"]:::breakdown')
    return mermaid(lines)


def family_diagram(catalog, key: str, sirap_na: frozenset[str]) -> list[str]:
    title = FAMILIES[key][0]
    lines = [f'    fam["{label(key)}. {label(title)}"]:::family']
    for position, definition in enumerate(metrics_in(catalog, key)):
        short = ENTRIES[definition.metric_id][1]
        css = "sirapNA" if definition.metric_id in sirap_na else "metric"
        lines.append(f'    fam --> m{position}["#{definition.metric_number} {label(short)}"]:::{css}')
    return mermaid(lines)


def metric_table(catalog, group: str, sirap_na: frozenset[str]) -> list[str]:
    lines = ["| # | JSON key | Meaning | Unit | SIRAP |", "|---|---|---|---|---|"]
    for d in metrics_in(catalog, group):
        sirap = "not applicable" if d.metric_id in sirap_na else "computed"
        lines.append(
            f"| {d.metric_number} | `{d.metric_id}` | {cell(ENTRIES[d.metric_id][2])} | {cell(d.unit or '-')} | {sirap} |"
        )
    return lines


def field_table(fields, meanings: dict[str, str]) -> list[str]:
    lines = ["| Field | Meaning | Unit |", "|---|---|---|"]
    for f in fields:
        lines.append(f"| `{f}` | {cell(meanings[f])} | {field_unit(f)} |")
    return lines


def details(summary: str, body: list[str]) -> list[str]:
    return ["<details>", f"<summary>{summary}</summary>", "", *body, "", "</details>"]


def render_block() -> str:
    catalog = METRIC_CATALOG
    check_coverage(catalog)

    sirap_na = frozenset(read_source_constant("metrics_contract.py", "SIRAP_NOT_APPLICABLE_METRIC_IDS"))
    unknown_na = sorted(sirap_na - {d.metric_id for d in catalog})
    if unknown_na:
        fail(f"SIRAP_NOT_APPLICABLE_METRIC_IDS names metrics not in METRIC_CATALOG: {unknown_na}.")

    mec_rows = read_source_constant(MEC_SOURCE, "ROW_LAYOUT")
    mec_scope = read_source_constant(MEC_SOURCE, "SCOPE_STATS_FIELDS")
    spp_catalog = read_source_constant(SPECIES_SOURCE, "CATALOG_ROW_LAYOUT")
    spp_compact = read_source_constant(SPECIES_SOURCE, "COMPACT_ROW_LAYOUT")
    flags = read_flag_constants(SPECIES_SOURCE)
    check_field_coverage("MEC ROW_LAYOUT", mec_rows, MEC_ROW_MEANINGS)
    check_field_coverage("MEC SCOPE_STATS_FIELDS", mec_scope, MEC_SCOPE_MEANINGS)
    check_field_coverage("species CATALOG_ROW_LAYOUT", spp_catalog, SPECIES_CATALOG_MEANINGS)
    check_field_coverage("species COMPACT_ROW_LAYOUT", spp_compact, SPECIES_COMPACT_MEANINGS)

    land_total = sum(len(metrics_in(catalog, key)) for key in FAMILIES)
    out: list[str] = [
        *overview_diagram(catalog, land_total),
        "",
        "A dashed orange border marks a metric that the SIRAP (regional) batch does not compute: it is forced to `not_applicable` there "
        "(`SIRAP_NOT_APPLICABLE_METRIC_IDS` in `metrics_contract.py`).",
    ]
    for key, (title, question) in FAMILIES.items():
        count = len(metrics_in(catalog, key))
        summary = f"{key}. {title} ({count}): {question[0].lower()}{question[1:]}"
        out += [
            "",
            *details(
                summary,
                [*family_diagram(catalog, key, sirap_na), "", *metric_table(catalog, key, sirap_na)],
            ),
        ]

    out += [
        "",
        *details(
            "Ecosystem coverage breakdown fields (<code>mec_compact.py</code>)",
            [
                "Row fields (`ROW_LAYOUT`; each row is an array in this order):",
                "",
                *field_table(mec_rows, MEC_ROW_MEANINGS),
                "",
                "Per-scope fields (`SCOPE_STATS_FIELDS`):",
                "",
                *field_table(mec_scope, MEC_SCOPE_MEANINGS),
                "",
                "Total covered area and coverage percent are not stored; readers derive them from the row fields.",
            ],
        ),
        "",
        *details(
            "Species coverage breakdown fields (<code>species_goals.py</code>)",
            [
                "Species catalog, one shared file with one row per species (`CATALOG_ROW_LAYOUT`):",
                "",
                *field_table(spp_catalog, SPECIES_CATALOG_MEANINGS),
                "",
                "Coverage rows, one file per scenario per geography level (`COMPACT_ROW_LAYOUT`):",
                "",
                *field_table(spp_compact, SPECIES_COMPACT_MEANINGS),
                "",
                "`flags` bits (`FLAG_*` constants): " + ", ".join(f"{value} `{name}`" for name, value in flags) + ".",
            ],
        ),
        "",
        *details(
            "Marine and deferred metrics (outside the 8 land families)",
            [
                "Marine metrics (marine solutions only):",
                "",
                *domain_table(catalog, MARINE),
                "",
                "Deferred comparison metrics (`deferred_pairwise`; `computable_metrics()` drops them, so they are never emitted):",
                "",
                *domain_table(catalog, DEFERRED),
            ],
        ),
    ]
    return "\n".join(out)


def splice(readme_text: str, block: str) -> str:
    """readme_text with the text between the markers replaced by block; bytes outside untouched."""
    for marker in (BEGIN_MARKER, END_MARKER):
        found = readme_text.count(marker)
        if found != 1:
            fail(f"{OUTPUT_PATH.name} must contain the marker line {marker!r} exactly once; found {found}.")
    begin = readme_text.index(BEGIN_MARKER)
    end = readme_text.index(END_MARKER)
    if end < begin:
        fail(f"{OUTPUT_PATH.name}: the END marker comes before the BEGIN marker.")
    return readme_text[: begin + len(BEGIN_MARKER)] + "\n" + block + "\n" + readme_text[end:]


def render() -> str:
    """The full README.md text: current README with a regenerated metrics block."""
    if not OUTPUT_PATH.exists():
        fail(f"{OUTPUT_PATH.name} does not exist; it must contain the BEGIN and END marker lines.")
    current = OUTPUT_PATH.read_bytes().decode("utf-8")
    return splice(current, render_block())


def domain_table(catalog, group: str) -> list[str]:
    lines = ["| # | JSON key | Meaning | Unit | Domains |", "|---|---|---|---|---|"]
    for d in metrics_in(catalog, group):
        domains = ", ".join(sorted(d.applicable_domains))
        lines.append(f"| {d.metric_number} | `{d.metric_id}` | {cell(ENTRIES[d.metric_id][2])} | {cell(d.unit or '-')} | {domains} |")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the metrics section of README.md from METRIC_CATALOG.")
    parser.add_argument("--check", action="store_true", help="exit 1 if that section is out of date; write nothing")
    args = parser.parse_args(argv)

    try:
        text = render()
    except CoverageError as error:
        print(error, file=sys.stderr)
        return 1
    expected = text.encode("utf-8")
    if args.check:
        if OUTPUT_PATH.read_bytes() != expected:
            print(f"{OUTPUT_PATH.name} metrics block is out of date. Run: {REGENERATE_COMMAND}", file=sys.stderr)
            return 1
        print(f"{OUTPUT_PATH.name} metrics block is up to date.")
        return 0
    OUTPUT_PATH.write_bytes(expected)
    print(f"Wrote {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
