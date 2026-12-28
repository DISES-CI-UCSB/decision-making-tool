# Metrics pipeline

A conservation **scenario** is a map of which land to protect. This pipeline turns scenarios into the numbers the Prioritizing Nature web app shows: how much carbon, how many species, how much páramo, for all of Colombia and for every department, municipality and protected area.

You can understand the whole pipeline from four ideas:

1. A **release** (a numbered version of all our data, such as 3.8.0) is made of three **batches**, or groups of scenarios: national, SIRAP (regional) and marine. Each has its own inputs.
2. Every batch goes through the **same six stages**. Then everything is joined, compared and published **once**.
3. Every scenario is measured at many **areas of interest** (Colombia, a department, a park), and every area of interest gets the **same set of metrics**.
4. Runs are long, so finished work is kept. When something fails, you fix it and run the command again.

> **Status: target README.** It describes where the pipeline is going. Anything marked **(planned)** does not exist yet; everything else was checked in December 2026 against the code and the notes from the 3.8.0 run.

**Jump to:** [The mental model](#1-the-mental-model) · [Order of operations](#2-order-of-operations) · [The metrics](#3-the-metrics) · [The data](#4-the-data-where-it-is-and-how-to-check-you-have-it) · [Your first run](#5-your-first-run) · [When a run fails](#6-when-a-run-fails) · [Checking the numbers](#7-how-we-know-the-numbers-are-right) · [Finding your way in the code](#8-finding-your-way-in-the-code)

---

## 1. The mental model

Everything nests: a release holds batches, a batch holds scenarios, and a scenario is measured at every area of interest inside its **extent** (the area it was allowed to choose land from).

```mermaid
flowchart TB
  rel["Catalog release 3.8.0: everything the web app shows"]
  rel --> nat["National batch: 172 scenarios covering Colombia"]
  rel --> sir["SIRAP (regional) batch: 56 scenarios, each inside one region"]
  rel --> mar["Marine batch (planned): its 4 scenarios are in the national batch today"]
  nat --> natA["Measured at: Colombia, 33 departments, 1,105 municipalities, 8 SIRAPs, 1,879 RUNAPs, 614 OMECs"]
  sir --> sirA["Measured at: the whole region, plus the departments and municipalities it touches"]
  natA --> out["Each area of interest gets: 44 metrics + an ecosystem breakdown + a species breakdown"]
  sirA --> out
  classDef release fill:#C05621,stroke:#8A3E14,color:#ffffff
  classDef batch fill:#1F6FB2,stroke:#154E7D,color:#ffffff
  classDef planned fill:#ffffff,stroke:#777777,stroke-dasharray:5 3,color:#333333
  classDef data fill:#1F7A4D,stroke:#145C38,color:#ffffff
  class rel release
  class nat,sir batch
  class mar planned
  class natA,sirA,out data
```

**Think of each batch as its own package of inputs.** The packages share some ingredients but have different scenarios, a different extent and a different source of truth:

| Batch | Its own inputs | Source of truth for checking |
| -- | -- | -- |
| **1. National** | scenario list, national map layers, national **species matrices** (which species live in which grid cell) | the science team's summary CSV for each scenario |
| **2. SIRAP (regional)** | one **packet** (a bundle of regional inputs, listed in one JSON file) per region: Eje Cafetero, 40 scenarios; Orinoquía, 16 | a regional summary CSV for each scenario |
| **3. Marine (planned)** | marine scenarios; coral reef, seagrass and marine mangrove layers | to be decided |

**One example that makes it click.** Orinoquía plays two roles. It is the *extent* of 16 regional scenarios, which only chose land inside Orinoquía. It is also an *area of interest* in every national scenario, which chose land across Colombia and is then measured inside Orinoquía. Same polygon, different scenarios, different numbers.

| Word | Meaning |
| -- | -- |
| **Scenario** | One result from Prioritizr, the optimization software the science team uses to choose land: a raster (grid map) where `1` = newly selected cell and `2` = already protected cell. The code calls it a **solution**. |
| **Batch** | Scenarios that share a package of inputs and are computed together. |
| **Area of interest (AOI)** | A known place we report numbers for, such as the department of Meta. (Areas that users draw in the app are computed live by `backend/app/`, not here.) |
| **AOI level** | A kind of AOI: `national`, `departments`, `municipalities`, `siraps`, `runaps`, `omecs`. Breakdown files are split by level. |
| **Scope** | One AOI in one scenario. Checks count in scopes: a national scenario has 3,640 of them, one for each AOI. |
| **Summary CSV** | The science team's results table for one scenario. It is the ground truth we compare with. |
| **SIRAP / RUNAP / OMEC** | Colombia's regional protected-area systems / its national register of protected areas / other areas with effective conservation. |

---

## 2. Order of operations

Run stages 1 to 6 for the national batch, then for the SIRAP batch (which does its species work inside stage 2), then for marine. After that, stages 7 to 10 run once, over everything.

```mermaid
flowchart TB
  subgraph nat["NATIONAL BATCH"]
    direction LR
    n1["1 plan"] --> n2["2 core"] --> n3["3 species"] --> n4["4 ecosystem"] --> n5["5 compact"] --> n6["6 checks"]
  end
  subgraph sir["SIRAP BATCH"]
    direction LR
    s1["1 plan"] --> s2["2 core + species"] --> s4["4 ecosystem"] --> s5["5 compact"] --> s6["6 checks"]
  end
  subgraph mar["MARINE BATCH"]
    direction LR
    m1["the same six stages (planned)"]
  end
  subgraph all["ONE RELEASE"]
    direction LR
    r7["7 assemble"] --> r8["8 compare (planned)"] --> r9["9 publish"] --> r10["10 verify"]
  end
  nat --> sir --> mar --> all
  classDef stage fill:#1F6FB2,stroke:#154E7D,color:#ffffff
  classDef planned fill:#ffffff,stroke:#777777,stroke-dasharray:5 3,color:#333333
  classDef joined fill:#C05621,stroke:#8A3E14,color:#ffffff
  class n1,n2,n3,n4,n5,n6,s1,s2,s4,s5,s6 stage
  class m1,r8 planned
  class r7,r9,r10 joined
```

| Stage | What happens, in one line | National: time in 3.8.0 |
| -- | -- | -- |
| **1 plan** | Pin exactly which scenarios and inputs this run will use | not recorded |
| **2 core** | Overlay every scenario on every layer, at every AOI: area, carbon, water, land cover and so on | about 7 h |
| **3 species** | Work out which conservation targets are met, measure every species in every AOI, then fill in the species metrics | about 6 h, plus 1 h to fill in |
| **4 ecosystem** | Measure every ecosystem class in every AOI | about 10 h |
| **5 compact** | Shrink the detailed files into the small ones the web app loads (15 GB to 1.9 GB) | 9 min |
| **6 checks** | Compare with the summary CSVs and the file contract; stop if anything is wrong | not recorded |
| **7 assemble** | Join the batches into one release folder with an index | not recorded |
| **8 compare (planned)** | Report what changed since the previous release, family by family | |
| **9 publish** | Upload everything | 6 h |
| **10 verify** | Download or re-read it all and confirm it matches | not recorded |

Stages 2 and 3 used 8 parallel workers on one machine. SIRAP is much smaller: stage 2, species included, takes about 2 h.

**Every stage has a script named after it** in [`stages/`](stages/). Run one with no arguments and it only tells you what it would do: which scripts, in what order, what they read and write.

```
cd backend
python data/metrics/python/metrics_pipeline/stages/stage_3_species.py
```

To run a step for real, name the batch and the step, and put the underlying script's own flags after `--`:

```
python data/metrics/python/metrics_pipeline/stages/stage_3_species.py --batch national --step reconcile -- <flags>
```

<details>
<summary><b>Which script does each stage run?</b></summary>

| Stage | National | SIRAP (regional) |
| -- | -- | -- |
| 1 plan | `plan_solution_release.py` | `../sirap_release/prepare_packet_manifest.py` (3.8.0 reused the packets from release `sirap-2026-09-02-v6` instead) |
| 2 core | `main.py`, then `merge_release_workers.py` if you split the work across workers | `main.py`, once per region. Species are included. |
| 3 species | `conservation_goals.py` (targets met), `../run_species_goals_full_build.py` (species breakdown), `../reconcile_species_summaries.py` (fills species metrics #2, #3, #21-28 from the breakdown) | already done in stage 2 |
| 4 ecosystem | `mec_compact.py` | `mec_compact.py` per region, `mec_national_denominator.py`, `../scripts/run_sirap_mesa_ecosystem_coverage.py` |
| 5 compact | `compact_metrics.py` | inside `../sirap_release/main.py` |
| 6 checks | `inspect_metrics.py`, `../check_species_summaries.py` | `../sirap_release/main.py --validate` |
| 7 assemble | `assemble_solution_release.py` (3.8.0 used one-time scripts that are not in git) | `../sirap_release/main.py` |
| 9 publish | `publish.py` | `../sirap_release/publish.py`, `../scripts/publish_sirap_mesa_ecosystem_coverage.py` |
| 10 verify | `verify_artifacts.py` | inside `../sirap_release/publish.py` |

National species and ecosystem breakdowns cover the 168 land scenarios; the 4 marine scenarios have neither.

</details>

<details>
<summary><b>How today differs from this picture</b></summary>

- **No single command yet.** You run each stage yourself. `run_release.py --release <version>` **(planned)** will run them all in order.
- **Stages 7, 9 and 10 still run once per batch.** Joining both batches into one assemble and one publish is **(planned)**.
- **Part of 3.8.0's publishing used scripts that are not in git**: the species breakdown (66 GB) and the whole copy to the GCS bucket. `publish.py` covers the other files, on Vercel Blob only.
- **Stage 8 does not exist.** For 3.8.0, SIRAP was compared with a one-time script outside git.
- **The app doesn't switch by itself.** After stage 10, someone points the web app at the new release. See step 8 in [`backend/README.md`](../../../../README.md#production-sequence).
- **Flags.** `--help` on any script is always right. Worked examples are in [`metrics-and-artifacts.md`](../../../../docs/handoffs/parques-it/english/data-operations/metrics-and-artifacts.md) ([Spanish](../../../../docs/handoffs/parques-it/spanish/data-operations/metrics-and-artifacts.md)).
- **Older step numbers.** `backend/README.md` counts differently: its step 1 is our stage 2; steps 2 to 4 are stage 3; step 5 is stage 4; step 6 is stage 5; step 7 covers stages 6, 7, 9 and 10.

</details>

---

## 3. The metrics

Each metric belongs to one of eight families. Open a family to see its tree and a table of what each metric means. The `#` numbers are the science team's own numbering.

Every result file holds 47 rows per scope: these 44 land metrics plus 3 marine ones. Rows that don't apply, such as coral reef in a land scenario, are marked `not_applicable` rather than left out.

<!-- BEGIN GENERATED METRICS: run generate_metrics_docs.py -->
```mermaid
flowchart LR
    root["Metrics: 44 land metrics per scope"]:::root
    root --> fA["A. Priority-area footprint (3)"]:::family
    root --> fB["B. Conservation targets (3)"]:::family
    root --> fC["C. Species (8)"]:::family
    root --> fD["D. Ecosystems (5)"]:::family
    root --> fE["E. Carbon (4)"]:::family
    root --> fF["F. Water and agriculture (3)"]:::family
    root --> fG["G. Land cover (10)"]:::family
    root --> fH["H. Protected areas and territories (8)"]:::family
    root --> files["Breakdown files"]:::breakdown
    files --> mec["ecosystem coverage breakdown"]:::breakdown
    files --> spp["species coverage breakdown"]:::breakdown
    files --> goals["goals file"]:::breakdown
    classDef root fill:#1f2937,stroke:#111827,color:#ffffff
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef breakdown fill:#dcfce7,stroke:#16a34a,color:#111827
```

A dashed orange border marks a metric that the SIRAP (regional) batch does not compute: it is forced to `not_applicable` there (`SIRAP_NOT_APPLICABLE_METRIC_IDS` in `metrics_contract.py`).

<details>
<summary>A. Priority-area footprint (3): how big is the selected area, in absolute terms and against its scope?</summary>

```mermaid
flowchart LR
    fam["A. Priority-area footprint"]:::family
    fam --> m0["#17 selected area % of national"]:::sirapNA
    fam --> m1["#18 priority area km²"]:::metric
    fam --> m2["#19 priority area % of scope"]:::metric
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827
    classDef sirapNA fill:#ffffff,stroke:#c2410c,stroke-width:2px,stroke-dasharray:5 3,color:#111827
```

| # | JSON key | Meaning | Unit | SIRAP |
|---|---|---|---|---|
| 17 | `national_contribution` | Selected area as a share of the national planning surface (of the boundary area for sub-national scopes). | % | not applicable |
| 18 | `priority_area_in_region` | Area of the selected planning units inside the scope. | km2 | computed |
| 19 | `priority_area_pct_of_region` | Selected area as a share of the scope's valid area. Not applicable at national scope, where it would repeat #17. | % | computed |

</details>

<details>
<summary>B. Conservation targets (3): how many of the scenario's conservation goals does it meet?</summary>

```mermaid
flowchart LR
    fam["B. Conservation targets"]:::family
    fam --> m0["#1 % of goals met"]:::metric
    fam --> m1["#2 species meeting target"]:::metric
    fam --> m2["#3 threatened species secured"]:::metric
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827
```

| # | JSON key | Meaning | Unit | SIRAP |
|---|---|---|---|---|
| 1 | `conservation_goals_met` | Share of the scenario's targeted summary rows whose target is met (the manifest's summary figure `pctTargetsMet`). | % | computed |
| 2 | `species_groups_protected` | Species whose coverage meets the scenario's target; details split by taxonomic group and IUCN status. | count | computed |
| 3 | `threatened_species_secured` | CR/EN/VU non-fish species whose coverage meets the scenario's target. | count | computed |

</details>

<details>
<summary>C. Species (8): how many species, of which kinds, have range inside the selected area?</summary>

```mermaid
flowchart LR
    fam["C. Species"]:::family
    fam --> m0["#21 mammals"]:::metric
    fam --> m1["#22 birds"]:::metric
    fam --> m2["#23 amphibians"]:::metric
    fam --> m3["#24 reptiles"]:::metric
    fam --> m4["#25 plants"]:::metric
    fam --> m5["#26 threatened"]:::metric
    fam --> m6["#27 endemic"]:::metric
    fam --> m7["#28 species % of national"]:::metric
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827
```

| # | JSON key | Meaning | Unit | SIRAP |
|---|---|---|---|---|
| 21 | `species_richness_mammals` | Mammal species whose range overlaps the selected area. | count | computed |
| 22 | `species_richness_birds` | Bird species whose range overlaps the selected area. | count | computed |
| 23 | `species_richness_amphibians` | Amphibian species whose range overlaps the selected area. | count | computed |
| 24 | `species_richness_reptiles` | Reptile species whose range overlaps the selected area. | count | computed |
| 25 | `species_richness_plants` | Plant species whose range overlaps the selected area. | count | computed |
| 26 | `threatened_species_count` | CR/EN/VU non-fish species whose range overlaps the selected area. | count | computed |
| 27 | `endemic_species_count` | Colombia-endemic non-fish species with covered range in the scope. | count | computed |
| 28 | `species_pct_of_national` | Species present as a share of the species total in the scenario's summary CSV (the national denominator). | % | computed |

</details>

<details>
<summary>D. Ecosystems (5): how much of the selected area lies in ecosystems, and in the strategic ones?</summary>

```mermaid
flowchart LR
    fam["D. Ecosystems"]:::family
    fam --> m0["#4 all classified ecosystems"]:::metric
    fam --> m1["#30 páramo"]:::metric
    fam --> m2["#31 dry forest"]:::metric
    fam --> m3["#32 wetlands"]:::metric
    fam --> m4["#36 mangroves (land)"]:::sirapNA
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827
    classDef sirapNA fill:#ffffff,stroke:#c2410c,stroke-width:2px,stroke-dasharray:5 3,color:#111827
```

| # | JSON key | Meaning | Unit | SIRAP |
|---|---|---|---|---|
| 4 | `ecosystem_coverage` | Selected area inside classified ecosystems (IAvH 2024 ecosystem raster). The per-class detail is the ecosystem coverage breakdown. | km2 | computed |
| 30 | `ecosystem_coverage_paramo` | Selected area inside páramo. | km2 | computed |
| 31 | `ecosystem_coverage_dry_forest` | Selected area inside tropical dry forest. | km2 | computed |
| 32 | `ecosystem_coverage_wetlands` | Selected area inside wetlands. | km2 | computed |
| 36 | `mangrove_coverage` | Selected area inside mangroves (land solutions; the marine solution metric is a separate key). | km2 | not applicable |

</details>

<details>
<summary>E. Carbon (4): how much carbon does the selected area hold?</summary>

```mermaid
flowchart LR
    fam["E. Carbon"]:::family
    fam --> m0["#5 biomass carbon"]:::sirapNA
    fam --> m1["#39 biomass carbon, total"]:::metric
    fam --> m2["#41 soil organic carbon"]:::sirapNA
    fam --> m3["#43 biomass carbon % of national"]:::sirapNA
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827
    classDef sirapNA fill:#ffffff,stroke:#c2410c,stroke-width:2px,stroke-dasharray:5 3,color:#111827
```

| # | JSON key | Meaning | Unit | SIRAP |
|---|---|---|---|---|
| 5 | `carbon_storage_biomass` | Biomass carbon (above and below ground) summed over the selected cells. | Mg·km² | not applicable |
| 39 | `carbon_biomass_total` | Same computation as #5 under the reporting label used for SIRAP, where #5 is not applicable. | Mg·km² | computed |
| 41 | `soil_organic_carbon` | Soil organic carbon summed over the selected cells. | Mg·km² | not applicable |
| 43 | `carbon_pct_of_national` | Selected biomass carbon as a share of the national biomass total. | % | not applicable |

</details>

<details>
<summary>F. Water and agriculture (3): how much of the selected area supports water recharge or sits on agricultural land?</summary>

```mermaid
flowchart LR
    fam["F. Water and agriculture"]:::family
    fam --> m0["#6 water-recharge area"]:::metric
    fam --> m1["#44 water-recharge % of selected"]:::metric
    fam --> m2["#9 agricultural area"]:::metric
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827
```

| # | JSON key | Meaning | Unit | SIRAP |
|---|---|---|---|---|
| 6 | `water_regulation_area` | Selected area on the moderate-to-high groundwater recharge zone. | km2 | computed |
| 44 | `water_regulation_pct` | Share of the selected area on the groundwater recharge zone. | % | computed |
| 9 | `agricultural_area` | Selected area on agricultural land (CORINE class 2 of `coberturas.tif`). | km2 | computed |

</details>

<details>
<summary>G. Land cover (10): what land cover does the selected area have, and what does the whole AOI have?</summary>

```mermaid
flowchart LR
    fam["G. Land cover"]:::family
    fam --> m0["#51 forest % of selected"]:::metric
    fam --> m1["#52 agricultural % of selected"]:::metric
    fam --> m2["#54 artificial % of selected"]:::metric
    fam --> m3["#55 wetland % of selected"]:::metric
    fam --> m4["#56 water % of selected"]:::metric
    fam --> m5["#75 forest % of AOI"]:::metric
    fam --> m6["#74 agricultural % of AOI"]:::metric
    fam --> m7["#73 artificial % of AOI"]:::metric
    fam --> m8["#76 wetland % of AOI"]:::metric
    fam --> m9["#77 water % of AOI"]:::metric
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827
```

| # | JSON key | Meaning | Unit | SIRAP |
|---|---|---|---|---|
| 51 | `land_use_forests_and_semi_natural_areas_pct` | Share of the selected area that is forest or semi-natural. | % | computed |
| 52 | `land_use_agricultural_areas_pct` | Share of the selected area that is agricultural. | % | computed |
| 54 | `land_use_artificial_surfaces_pct` | Share of the selected area that is artificial surface. | % | computed |
| 55 | `land_use_wetlands_pct` | Share of the selected area that is wetland. | % | computed |
| 56 | `land_use_water_bodies_pct` | Share of the selected area that is water body. | % | computed |
| 75 | `land_use_forests_and_semi_natural_areas_pct_of_aoi` | Forest or semi-natural share of the whole AOI (denominator is the AOI, not the selected cells). | % | computed |
| 74 | `land_use_agricultural_areas_pct_of_aoi` | Agricultural share of the whole AOI. | % | computed |
| 73 | `land_use_artificial_surfaces_pct_of_aoi` | Artificial-surface share of the whole AOI. | % | computed |
| 76 | `land_use_wetlands_pct_of_aoi` | Wetland share of the whole AOI. | % | computed |
| 77 | `land_use_water_bodies_pct_of_aoi` | Water-body share of the whole AOI. | % | computed |

</details>

<details>
<summary>H. Protected areas and territories (8): how much of the selected area overlaps protected areas and collective territories?</summary>

```mermaid
flowchart LR
    fam["H. Protected areas and territories"]:::family
    fam --> m0["#63 RUNAP protected area km²"]:::metric
    fam --> m1["#64 national parks % of selected"]:::metric
    fam --> m2["#59 indigenous reserves km²"]:::metric
    fam --> m3["#66 indigenous reserves % of selected"]:::metric
    fam --> m4["#60 community councils km²"]:::metric
    fam --> m5["#78 community councils % of selected"]:::metric
    fam --> m6["#79 reserves or councils % of selected"]:::metric
    fam --> m7["#80 reserves or councils km²"]:::metric
    classDef family fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef metric fill:#ffffff,stroke:#2563eb,color:#111827
```

| # | JSON key | Meaning | Unit | SIRAP |
|---|---|---|---|---|
| 63 | `protected_area_runap_km2` | Selected area inside RUNAP protected areas. | km2 | computed |
| 64 | `national_parks_pct` | Share of the selected area inside national parks. | % | computed |
| 59 | `indigenous_reservations_area` | Selected area inside indigenous reserves (resguardos). | km2 | computed |
| 66 | `indigenous_territory_pct` | Share of the selected area inside indigenous reserves. | % | computed |
| 60 | `community_councils_area` | Selected area inside titled Afro-Colombian community councils. | km2 | computed |
| 78 | `community_council_territory_pct` | Share of the selected area inside titled community councils. | % | computed |
| 79 | `indigenous_community_council_overlap_pct` | Share of the selected area inside the union of indigenous reserves and community councils. | % | computed |
| 80 | `indigenous_community_council_overlap_km2` | Selected area inside the union of indigenous reserves and community councils. | km2 | computed |

</details>

<details>
<summary>Ecosystem coverage breakdown fields (<code>mec_compact.py</code>)</summary>

Row fields (`ROW_LAYOUT`; each row is an array in this order):

| Field | Meaning | Unit |
|---|---|---|
| `scopeIndex` | Position of the scope in the file's `scopeCatalog`. | index |
| `classIndex` | Position of the ecosystem class in the file's `classCatalog`. | index |
| `ecosystemAreaKm2` | Area of the class inside the scope, independent of the scenario. | km² |
| `preExistingCoverageKm2` | Class area on scenario raster value 2 (already protected, locked in). | km² |
| `newPrioritizrCoverageKm2` | Class area on scenario raster value 1 (newly selected). | km² |

Per-scope fields (`SCOPE_STATS_FIELDS`):

| Field | Meaning | Unit |
|---|---|---|
| `scopeAreaKm2` | Area of the scope on the ecosystem reference grid. | km² |
| `classifiedKm2` | Part of the scope with a known ecosystem class. | km² |
| `unclassifiedKm2` | Part of the scope with no ecosystem class (scope area minus classified). | km² |
| `boundaryProvenanceRef` | Reference to the boundary source the scope was cut from. | - |

Total covered area and coverage percent are not stored; readers derive them from the row fields.

</details>

<details>
<summary>Species coverage breakdown fields (<code>species_goals.py</code>)</summary>

Species catalog, one shared file with one row per species (`CATALOG_ROW_LAYOUT`):

| Field | Meaning | Unit |
|---|---|---|
| `speciesId` | Stable species identifier. | - |
| `scientificName` | Scientific name. | - |
| `group` | Taxonomic bucket (mammals, birds, amphibians, reptiles, plants). | - |
| `iucnStatus` | IUCN category. | - |
| `nationalRangeKm2` | Colombia-wide range area. | km² |
| `availability` | `available`, or `unavailable` when an approved exception applies. | - |

Coverage rows, one file per scenario per geography level (`COMPACT_ROW_LAYOUT`):

| Field | Meaning | Unit |
|---|---|---|
| `scopeIndex` | Position of the scope in the level's `scopeCatalog`. | index |
| `speciesIndex` | Position of the species in the shared species catalog. | index |
| `rangeAreaKm2` | Species range inside the scope. | km² |
| `solutionCoveredAreaKm2` | Range covered by the scenario (pre-existing plus new). | km² |
| `preExistingCoveredAreaKm2` | Range covered by already-protected (locked-in) cells. | km² |
| `newPrioritizrCoveredAreaKm2` | Range covered by newly selected cells. | km² |
| `configuredTargetPercent` | Per-species solver target, when one is configured. | % |
| `flags` | Bit flags; the bit values are listed under the table. | bitmask |

`flags` bits (`FLAG_*` constants): 1 `FLAG_UNAVAILABLE`, 2 `FLAG_NO_RANGE`, 4 `FLAG_TARGET_CONFIGURED`, 8 `FLAG_MET_17`, 16 `FLAG_MET_30`, 32 `FLAG_CONFIGURED_TARGET_MET`.

</details>

<details>
<summary>Marine and deferred metrics (outside the 8 land families)</summary>

Marine metrics (marine solutions only):

| # | JSON key | Meaning | Unit | Domains |
|---|---|---|---|---|
| 35 | `coral_reef_coverage` | Selected area on coral reef. | km2 | marine |
| 36 | `marine_mangrove_coverage` | Selected area on marine mangroves; shares number #36 with the land `mangrove_coverage`. | km2 | marine |
| 37 | `seagrass_coverage` | Selected area on seagrass beds. | km2 | marine |

Deferred comparison metrics (`deferred_pairwise`; `computable_metrics()` drops them, so they are never emitted):

| # | JSON key | Meaning | Unit | Domains |
|---|---|---|---|---|
| 70 | `agreement_area` | Area selected in both of two compared scenarios. | km2 | land |
| 71 | `unique_to_solution_a` | Area selected in scenario A but not B. | km2 | land |
| 72 | `unique_to_solution_b` | Area selected in scenario B but not A. | km2 | land |

</details>
<!-- END GENERATED METRICS -->

This section is generated from `METRIC_CATALOG` in [`metric_definitions.py`](metric_definitions.py), so it always matches the code.

<details>
<summary><b>How do I add a metric?</b></summary>

1. Define it in [`metric_definitions.py`](metric_definitions.py): number, JSON key, labels, unit, source layer.
2. Write the maths in the matching file in [`calculators/`](calculators/), and connect the two in [`calculator_registry.py`](calculator_registry.py).
3. If it makes no sense for a SIRAP region, add it to `SIRAP_NOT_APPLICABLE_METRIC_IDS` in [`metrics_contract.py`](metrics_contract.py).
4. Describe it in [`generate_metrics_docs.py`](generate_metrics_docs.py), then run that script to update this section. A test fails if you forget.
5. Try it on one scenario (section 5) before a full run.

This makes every existing result out of date, so it means a full recompute. The complete checklist, including the web app side, is in [`adding-or-enabling-metrics.md`](../../../../docs/handoffs/parques-it/english/data-operations/adding-or-enabling-metrics.md).

</details>

---

## 4. The data: where it is, and how to check you have it

Data moves through four places, always in this order: sources, download cache, work folder, public storage.

```mermaid
flowchart TB
  subgraph src["SOURCES"]
    git["Tracked in git: scenario list, species lists, pins"]
    web["Public storage: scenario maps, layers, boundaries, summary CSVs"]
    hand["Placed by hand: species matrices, template raster, SIRAP packets"]
  end
  cache["Download cache: data/metrics/cache/"]
  work["Work folder: data/metrics/generated/releases/RELEASE/"]
  store["Public storage: Vercel Blob and the GCS bucket, under releases/RELEASE/"]
  app["Web app"]
  web -->|"downloaded automatically"| cache
  hand -->|"you copy these"| cache
  git --> work
  cache -->|"stages 2 to 6"| work
  work -->|"stage 9"| store --> app
  classDef source fill:#1F7A4D,stroke:#145C38,color:#ffffff
  classDef manual fill:#C05621,stroke:#8A3E14,color:#ffffff
  classDef local fill:#1F6FB2,stroke:#154E7D,color:#ffffff
  classDef remote fill:#555555,stroke:#333333,color:#ffffff
  class git,web source
  class hand manual
  class cache,work local
  class store,app remote
```

**Do I have what I need?** This checks every input you could be missing, changes nothing, and says how to get what isn't there:

```
cd backend
python data/metrics/python/metrics_pipeline/stages/check_inputs.py --batch national
python data/metrics/python/metrics_pipeline/stages/check_inputs.py --batch sirap --packet-manifest-dir <folder with the packet manifests>
```

Most inputs are in git or download themselves. **These are the ones you have to put in place yourself:**

| Input | Batch | Where it goes | Where to get it |
| -- | -- | -- | -- |
| Species matrices: 5 files, one per group (`mammals.smtx.gz` and so on) | national | `data/metrics/cache/mesa-v3/species-goals-calculator-a/` | private Google Cloud Storage (GCS) bucket `pnn-priorizando-la-naturaleza` (ask the team for access), folder `species-goals-calculator-a/smtx-20261207/` |
| Pinned species metadata | national | `data/metrics/cache/mesa-v3/species-pinned-metadata/pinned-species-metadata.json` | the same bucket, folder `species-pinned-metadata/`, or rebuild it with `../build_pinned_species_metadata.py` |
| Template raster, `template_terrestre.tif` | national | `data/metrics/cache/mesa-v3/parity-inputs/` | URL in `data/metrics/release-specs/solutions-v3-0-0/coverage-parity-contract.json` |
| Regional packet manifests: `eje-cafetero.json`, `orinoquia.json` | SIRAP | any folder; pass it to the scripts with `--manifest-url file:///...` | public storage, `releases/sirap-2026-09-02-v6/packet-manifests/` |
| Ecosystem ID list, `ecosistemas_IDs_IAVH_2024.csv`, and the Mesa template CSV | SIRAP, stage 4 | the list: `data/metrics/cache/mesa-v3/parity-inputs/`; the template: any folder, passed with `--national-template` | copy from the previous SIRAP release folder |

**Warnings worth knowing on day one**

- **`cache/` and `generated/` can be shared.** In a git worktree they are often links to the main checkout's folders, holding many gigabytes that took days to make. Never bulk-delete them. For experiments, always pass your own `--output-dir` **and** `--cache-dir`.
- **`cache` means two things.** `--cache-dir` is for downloads. But every stage also writes its *results* into a folder called `cache`, such as `<output-dir>/cache/<scenario>.metrics.json`. Those are outputs, not something to clear.
- **National layer rasters and summary CSVs have no pinned version.** If someone replaces one in public storage, the pipeline won't notice. Scenario maps, boundaries and SIRAP packets are verified by checksum.

<details>
<summary><b>All inputs, by batch</b></summary>

| Input | Batch | Where it comes from | Version checked? |
| -- | -- | -- | -- |
| Solution catalog (the list of 172 scenarios) | national | git: `data/metrics/release-specs/catalog-v3-8-0/solution-catalog.json` | release name only |
| Species exception file (approved missing species) | national | git: same folder, `species-exception.json` | yes |
| Scenario manifest (URLs of scenarios and layers) | national | downloaded (74 MB) | structure only |
| Scenario maps (`.tif`) | both | downloaded | yes, checksum |
| Summary CSVs | national | downloaded | **no** |
| Summary CSVs | SIRAP | downloaded, listed in the packet | yes, checksum |
| Layer rasters: ecosystems, carbon, water, land cover, protected areas, territories | national | downloaded | **no** |
| Layer rasters, clipped to the region | SIRAP | downloaded, listed in the packet | yes, checksum |
| AOI boundaries | both | downloaded | yes, checksum |
| Species matrices | national | by hand | names only; `check_inputs.py` compares checksums |
| Species matrices | SIRAP | downloaded, listed in the packet | yes, checksum |
| Species lists and the species total (8,123) | both | git: `artifacts/species/`, `backend/layer-manifest/species-universe/` | species total only |
| Ecosystem map and class list (MEC 2024) | both | downloaded | yes, checksum |

</details>

<details>
<summary><b>What each stage writes</b></summary>

Paths are inside the release's work folder, as laid out by the national 3.8.0 run. Each run chooses its own layout today; one standard layout, `<batch>/<stage>/`, is **(planned)**.

| Stage | File | One per |
| -- | -- | -- |
| 2 core | `regular/verbose/cache/<scenario>.metrics.json` | scenario |
| 3 species | `species-goals/compact/v1/<scenario>/` (species breakdown) | scenario and AOI level |
| 3 species | `goals/cache/<scenario>.goals.json` (targets met) | scenario |
| 4 ecosystem | `mec/cache/<scenario>/<level>.mec.compact.json` (ecosystem breakdown) | scenario and AOI level |
| 5 compact | `regular/compact/cache/<scenario>.metrics.compact.json` | scenario |
| 9 publish | `releases/<release>/...` in public storage | release |

The web app finds a release through one small file, `catalog-releases/<version>/catalog-release-index.json`, which lists the batches in it.

</details>

---

## 5. Your first run

The quickest way to understand the pipeline is to compute one scenario and open the result. This uses a private folder, needs no passwords and touches nothing shared.

```
cd backend
pip install -r data/metrics/python/requirements.txt

python data/metrics/python/metrics_pipeline/main.py \
  --release-id catalog-v3-8-0 \
  --solution-catalog data/metrics/release-specs/catalog-v3-8-0/solution-catalog.json \
  --species-exception-contract data/metrics/release-specs/catalog-v3-8-0/species-exception.json \
  --solution-id eco17_estr17_esprep17_runap_iheh2022 \
  --skip-species --national-only \
  --output-dir ~/dmt-first-run/out \
  --cache-dir ~/dmt-first-run/cache
```

Measured in December 2026 on a slow connection: **6 min 35 s**, downloading about 180 MB.

**What you should see:** one file, `out/cache/eco17_estr17_esprep17_runap_iheh2022.metrics.json`, holding 47 metric rows for Colombia as a whole:

| Rows | Status | Why |
| -- | -- | -- |
| 33 | `ready` | computed, for example priority area (#18) = 329,398 km² and selected páramo (#30) = 14,865 km² |
| 10 | `derivation_needed` | the species metrics: stage 3 fills them in |
| 4 | `not_applicable` | the 3 marine metrics, and #19, which is only for smaller areas |

The 37 rows that aren't species metrics match the published 3.8.0 release exactly, so you can trust your setup if you see these two numbers.

**Then try three things:**

1. **Run the same command again.** It finishes in about 12 seconds and says `skipped existing cache`. That is how a long run resumes.
2. **Check your result**, as stage 6 does: `python data/metrics/python/metrics_pipeline/inspect_metrics.py --output-dir ~/dmt-first-run/out`
3. **Remove `--national-only`** and use a new `--output-dir` to measure all six AOI levels. That took 7 minutes and gave 3,640 scopes, again identical to 3.8.0.

To include species you need the hand-placed files from section 4.

---

## 6. When a run fails

**Fix the problem, then run the same command again.** Finished work is skipped, as long as the cache policy is `use-cache` (the default).

> **Check this before a long run.** With `--cache-policy recompute-all` nothing is skipped, and a rerun starts from zero. The 3.8.0 runs used it. If you pass a release plan, the plan decides, so create the plan with `use-cache` too.

| Stage | Smallest piece that is kept |
| -- | -- |
| 2 core | one finished scenario. A scenario that fails halfway starts over. |
| 3 species, 4 ecosystem | one scenario at one AOI level |
| 5 compact | rebuilds each file, and rewrites only those that changed |
| 9 publish | one uploaded file |

Example: stage 2 fails on scenario 97 of 168. Scenarios 1 to 96 are safe. The script logs the failure, carries on with scenario 98, and ends with an error. Run it again and only scenario 97 is computed.

**Four traps**

- **Changing a flag can throw away everything.** Results remember the settings they were made with. Turning an AOI level or species on or off, or editing a metric definition, makes them all count as out of date.
- **`--no-cache` does not recompute.** It only downloads inputs again. To force a recompute, use `--cache-policy recompute-all`.
- **`--release-plan` beats `--cache-policy`.** The release plan is the file stage 1 writes. If you pass both, the plan's policy wins without telling you.
- **A crash leaves no report.** `publish-report.json` is written at the end. To see what finished, look in `<output-dir>/cache/`.

**(Planned)** `run_release.py` will keep a progress file, `run-status.json`, naming the exact scenario and AOI level that failed, and `--plan-only` will show what would be recomputed before you commit to a long run.

---

## 7. How we know the numbers are right

Two different questions:

**Are this batch's numbers correct? (stage 6)**

| Numbers | Checked against |
| -- | -- |
| Species totals for all of Colombia | the national summary CSVs: exactly 8,123 species |
| Species numbers for a whole SIRAP region | that scenario's regional summary CSV |
| Departments, municipalities and other AOIs | **nothing external: no ground truth exists.** We rely on the whole-extent numbers being right, plus rules such as "an AOI can't have more species than the country" |
| File structure | the metrics contract: every metric present, valid status, finite numbers |

`check_species_summaries.py` is **not run automatically** by `publish.py`, so run stage 6 yourself before publishing.

**A known oddity.** Two "percent of area" metrics, #17 and #19, read 100% in 3.8.0 wherever they have a value (checked in 37 of the 228 scenarios). They divide the selected area by the area where the scenario map has data, and the map only has data in selected cells. Don't rely on them until that is settled.

**What changed since the last release? (stage 8, planned)** A report with one table per metric family: how many scopes changed, the largest difference, an example. You read it and decide whether it matches what you meant to change. For work that should change nothing, `--expect-no-change` turns any difference into a failure.

---

## 8. Finding your way in the code

This folder has more than 60 scripts at the top level, but you only need a few:

| Looking for | Open |
| -- | -- |
| The pipeline, stage by stage | [`stages/`](stages/) |
| What a metric is | [`metric_definitions.py`](metric_definitions.py) |
| How a metric is calculated | [`calculators/`](calculators/), one file per topic: `carbon.py`, `species.py`, `water.py` and so on |
| The loop over scenarios and AOIs | [`main.py`](main.py): `_process_solution`, then `_build_metrics` |
| The species breakdown | [`species_goals.py`](species_goals.py) |
| The ecosystem breakdown | [`mec_compact.py`](mec_compact.py) |
| Everything SIRAP-only | [`../sirap_release/`](../sirap_release/) |
| Tests | [`../tests/`](../tests/) |

Each stage script starts with a short header: what it reads, what it writes, and which stage comes next.

**Words that differ between this README and the code**

| This README says | The code says | Watch out |
| -- | -- | -- |
| scenario | `solution`, `solutionId` | everywhere |
| batch | no name; a SIRAP scenario has `scope == "sirap"` | in code, "batch" usually means a group of scenarios processed together for speed |
| AOI level | `geography_level` | `national` counts as a level |
| scope | `scopeId` | a scenario's `scope` field means something else: which batch it belongs to |
| whole SIRAP region | `national`, `sirap` or `siraps`, depending on the file | stage 2 writes `national`; published metric files use `sirap`; species breakdowns use `siraps` |
| species breakdown | `species-goals`, "Calculator A" | despite the name, it holds coverage per species |
| ecosystem breakdown | `mec` | Mapa de Ecosistemas de Colombia |
| newly selected / already protected | `newPrioritizr` / `preExisting` | raster values `1` / `2` |
| detailed / small metric files | `verbose` / `compact` | |

<details>
<summary><b>Map of all the scripts</b></summary>

| Group | Scripts |
| -- | -- |
| **Stage scripts** | listed under "Which script does each stage run?" in section 2 |
| **Prepare inputs, before stage 1** | `prepare_solution_release.py`, `upload_solution_sources.py`, `regenerate_frozen_signatures.py`, `species_universe.py`, `../build_pinned_species_metadata.py` |
| Helpers: reading and writing files, command-line plumbing | `cli_utils.py`, `console_encoding.py`, `local_io.py`, `metrics_candidate.py`, `platform_io.py`, `vercel_cli.py` |
| Helpers: SIRAP packets | `sirap_land_use_aoi.py`, `sirap_packet.py`, `../sirap_release/goal_summary.py` |
| Helpers: metric definitions and raster calculation | `calculator_registry.py`, `coverage_parity_contract.py`, `mesa_coverage.py`, `mesa_ecosystem_coverage.py`, `metric_definitions.py`, `metric_output.py`, `raster_align.py`, `raster_metrics.py` |
| Helpers: release files and contracts | `blob_manifest.py`, `metrics_contract.py`, `path_contracts.py`, `public_data_host.py`, `release_config.py`, `release_selection.py`, `solution_catalog.py`, `solution_domain.py`, `solution_input_signature.py` |
| Helpers: species | `species_data.py`, `species_exception.py`, `species_goals.py`, `species_overlap.py`, `species_pinned_metadata.py`, `species_solution_batch.py`, `species_solution_buffered.py`, `species_summary_checks.py`, `species_summary_csv_gate.py`, `species_summary_reconciliation.py`, `species_target_policy.py`, `species_taxonomy.py`, `summary_metadata.py`, `summary_species_coverage.py` |
| Helpers: comparison with the science team's tool | `../mesa_parity/main.py` |
| **Repair one metric in finished files** | `backfill_land_use_of_aoi.py`, `backfill_sirap_land_use_of_aoi.py`, `backfill_endemic_species_count.py`, `backfill_threatened_species_secured.py`, `prepare_regular_metrics_patch_release.py`, `reconcile_all_species_metrics.py`, `repair_species_goals_targets.py` |
| One-time script, not part of the pipeline | `publish_land_use_aoi_test_catalog.py` |
| Purpose not confirmed: ask before relying on it | `species_target_overlays.py`, `strategic_ecosystem_outcomes.py`, `../mesa_parity/combine_smtx.py`, `../mesa_parity/run_all.py`, `../scripts/print_tool_versions.py`, `../sirap_release/audit_species_join.py` |

| Folder | Holds |
| -- | -- |
| `stages/` | one script per stage, plus `check_inputs.py` |
| `calculators/` | the maths for each metric topic |
| `boundaries/` | loading AOI shapes and turning them into raster masks |
| `sparse/` | builds and reads the compact matrix form of species and layers |
| `validation/` | cache inspection (used by stage 6) and benchmarks |
| `artifacts/` | the two tracked species lists |

</details>

---

## 9. What is still planned

| Order | Planned | Why it helps |
| -- | -- | -- |
| 1 | Stage 8 compare, plus a small automatic test on real data | proves that later changes don't move any number |
| 2 | Progress file and `--plan-only` preview | makes long runs predictable |
| 3 | `run_release.py`, one command for the whole run | makes the diagram in section 2 literally true |
| 4 | Stage 6 checks run automatically before publishing | nobody has to remember |
| 5 | One assemble and one publish for all batches; one standard folder layout | a release is always complete |
| 6 | Backfill scripts replaced by "recompute this metric for these scenarios" | one way to do it, not seven |
| 7 | Progress saved within a scenario | a failure costs minutes, not a whole scenario |

The finished pipeline has one acceptance test: rerun 3.8.0's inputs as release 3.8.1 and get identical numbers for all 228 scenarios.
