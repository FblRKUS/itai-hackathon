# Streets, neighborhoods, and their functions

City: Minneapolis (D-04). Prepared December 1, 2026. This task collects geographic data and descriptive features; the router and demand forecast have not yet been implemented.

## Three layers

1. **Streets:** `MPLS_Centerline` segment geometry with `GBSID`. This identifier is needed to join scooter data's `StartCenterlineID`, `EndCenterlineID`, and `ClosestCenterlineID`. Types `street` and `trail` remain separate ID namespaces.
2. **Neighborhoods:** official neighborhood boundaries. These provide convenient names and boundaries for explaining results; computational zone size may be defined separately using trip density.
3. **Actual land use:** Metropolitan Council Generalized Land Use 2020. `LUSE2020` defines the category; `DESC2020` its description. This interprets actual use from aerial imagery and additional information, not permitted development under zoning or Future Land Use 2040.

## Sources and terms

| Layer | Source | Terms / time |
| --- | --- | --- |
| Streets | [MPLS Centerline metadata page](https://www.arcgis.com/home/item.html?id=e68d01d782c04d88876bbd51e1c40702), [API](https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/MPLS_Centerline/FeatureServer/0) | CC0 in city metadata; current download, not a historical 2024 slice |
| Neighborhoods | [Minneapolis Neighborhoods metadata page](https://www.arcgis.com/home/item.html?id=ea0561bb00a94ba8b286a736464ee326), [API](https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/Minneapolis_Neighborhoods/FeatureServer/0) | CC0 in city metadata; current download |
| Land use | [Metropolitan Generalized Land Use — 2020 metadata page](https://www.arcgis.com/home/item.html?id=02083b659b744f3e8f0867cf06c8fdb4), [API](https://arcgis.metc.state.mn.us/data1/rest/services/planning/Land_Use/FeatureServer/0) | Source metadata explicitly states public domain; 2020 observations |

City layers `Existing_Land_Use` and `CitywideLandUse` were also found, but the inspected metadata pages contain little version and terms information. The documented regional 2020 layer was selected for reproducible classification. The version source and checksum for each downloaded layer are recorded in the manifest; full metadata is stored beside the raw cache.

## Interpreting “residential / work / leisure”

Do not assign neighborhood roles by name or a single landmark. First calculate **area shares** of land use categories within each neighborhood:

| Our feature | LUSE2020 codes | Interpretation |
| --- | --- | --- |
| `residential` | 111–116 | Housing of different types, including farmstead/seasonal where present |
| `office` | 130 | Office land; an indicator of possible workplaces |
| `commercial` | 120 | Retail and other commerce; not exclusively evening leisure |
| `industrial` | 151, 153 | Industry, utilities, and extraction; a separate workplace type |
| `institutional` | 160 | Institutions; not only universities but also healthcare and others |
| `recreation` | 170, 173 | Parks, recreation, natural areas, golf |
| `mixed_use` | 141–143 | Mixed use; cannot be separated into housing and offices without additional data |
| `transport` | 201–203 | Major roads, railways, and airports; not a list of transfer hubs |
| `water` / `undeveloped` / `other` | 220 / 210 / remaining codes | Water, undeveloped, and other areas |

The CSV retains all shares. For example, `residential_share=0.60` is a share of the entire neighborhood's area, not of residents, trips, or jobs. Areas use metric projection EPSG:26915; output geometry uses EPSG:4326. `landuse_coverage` is calculated from the union of intersected polygons, without double counting. Simplified category boundaries may create small overlaps: their share is recorded in `landuse_overlap_share`, and the area sum before deduplication in `landuse_area_sum_ratio`. Original shares may therefore sum to slightly more than 1; do not use them as an exact probability mixture.

Overview labels use a working rule: among the first seven categories describing active use, the dominant category must occupy at least **55% of their combined area**. Otherwise the label is `mixed`. The 55% threshold is our map-description heuristic, not a statistically validated demand classification. The table separately retains the dominant category, its share, and neighborhood coverage by source polygons. Land area alone may underrepresent dense multistory office or residential development.

Do not automatically specify demand as “housing → morning outflow.” Check hourly scooter OD flows in the training period. Land types help interpret these flows; held-out dates are used to evaluate the algorithm.

## Files and reproduction

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/pip install -r scripts/requirements-geography.txt
.venv/bin/python scripts/prepare_geography.py
```

The script lists source object IDs, downloads them in batches, and checks completeness and uniqueness; it does not present the first 1000 records as the full layer. Streets are downloaded by ID ranges to stay within the ArcGIS URL length limit. Land use polygons are simplified by approximately 8–11 m to keep the download size reasonable; calculated shares are approximate. Regional polygons are clipped to the union of neighborhood boundaries. Geometries pass through `make_valid` before intersections.

Raw layers and full metadata are saved in Git-ignored `data/raw/geography/`. Reruns use the cache. For a fresh download, rename the cache and repeat the command; the new date and checksum are recorded in the manifest. ID/count checks detect live-source changes between queries, but this is not a transactional server snapshot.

## Check results

Retrieved 87 neighborhoods, 13 842 street segments, and 11 124 clipped land use polygons. Neighborhood geometry coverage by the polygon union is **97.55–99.82%**; the maximum category overlap share is **1.53%**, recorded in the CSV. Heuristic labels: 55 predominantly residential, 27 mixed, 2 industrial, 2 recreational, and 1 institutional. No neighborhood having a dominant office area does not mean there are no business districts: offices remain a separate feature visible on the map.

For example, approximately 64% of Linden Hills' area is residential; approximately 69% of University of Minnesota is institutional; Downtown West retains a mixed label. These are calculated land use features, not ready-made demand estimates.

The check found that rounding coordinates to 6 decimal places collapsed 207 very short streets. Downloading again at 9 decimal places preserved all 13 842 geometries as valid. ID completeness, checksums, geometry validity, and uniqueness of the 87 neighborhoods were checked. Topology and transport restrictions had not yet been checked.

## Highway connections to local streets (GEO-06)

The flat `MPLS_Centerline` download contains no elevation or `Z_LEVEL` (`hasZ=false`), and `prepare_dispatch.py` rounds segment endpoints to 1 m in EPSG:26915. Matching highway (`A10`/`A15`) and local street endpoints therefore proves neither an actual ramp nor an overpass. An internal audit named 4 nodes; a repeat check of classes `A10`/`A15` against `A25`/`A30`/`A40` found **7** nodes (three are `INTERSTATE 35W` with `HIGHWAY 65`/`62` of class `A25`, absent from the initial four).

The check uses the city's own `F_XSTREET_1..3`/`T_XSTREET_1..3` fields (cross streets at a segment's start/end). The snapshot of values used is stored in `data/processed/geography/cross_streets.json` (source, retrieval date, hash; retrieved by `scripts/fetch_cross_streets.py`; these are current service values, not a 2024 archive). Rule in `prepare_dispatch.py`:

1. A node joining `A10`/`A15` and `A25`/`A30`/`A40` is **retained** if the specific segment pair `A10`/`A15` ↔ `A25`/`A30`/`A40` mutually names each other in the cross-street fields at that endpoint (each side's street is mentioned by the other). This covers 5 nodes: `INTERSTATE 394` ↔ `WASHINGTON AVE N`/`3RD AVE N`, `INTERSTATE 94` ↔ `BUTLER PL`, and three `INTERSTATE 35W` ↔ `HIGHWAY 65`/`62` nodes. These are city-recorded intersections, not proof of legal vehicle access.
2. Without confirmation, the node is **conservatively split**: local streets receive a separate node, and turns between sides are prohibited. This covers 2 `DUNWOODY TO 394 HOV` ↔ `VAN WHITE MEMORIAL BLVD` nodes (EPSG:26915: 476718/4980005 and 476734/4980017). An empty field means “unknown,” not an established prohibition; splitting is a model assumption, not proven grade separation.

The code ties the rule to coordinates and `GBSID`, not node numbers; split-node lists and the snapshot hash are recorded in `manifest.json` (`junction_rule`).

Measured after regeneration (old and new `bundle.json.gz`): edges 24 253 → 24 252, nodes 7 912 → 7 912 (one new node, one excluded outside the strongly connected component); the graph remains strongly connected, all 87 service points retain their coordinates, edge directions are preserved (one edge removed). Shortest distances between the 87 points: **0 of 7 482** pairs changed; control routes and a route with `INTERSTATE 394` closed matched in length. Demand, profiles, depot, and initial fleet are identical. For comparison, splitting all 7 nodes would change 90 pairs (up to +2.4%, +0.113 km).

Consequence: `bundle_sha256` changed (`f45a5069…` → `cde3a888…`). Results using the dispatch bundle are affected: the main 216-run corpus `data/processed/dispatch-benchmark/` (`scripts/benchmark_dispatch.py`), sensitivity on this graph, and stored traces with the old hash; their previous numbers do not describe the new graph. Legacy replay 189 (`scripts/benchmark.py`) uses a separate experiment bundle and is unaffected. The stored trace hash is not replaced at this stage; the full rerun is scheduled for integration after OPT-01.

Confirmation requires mutual mention of the specific pair `A10`/`A15` ↔ `A25`/`A30`/`A40` at that segment endpoint; one-sided references, empty fields, a different street, or an unrelated class (such as `A63`) do not confirm it. All 5 real nodes meet the condition. Splitting is tested at individual graph-node level using artificial geometry (`tests/test_junction_rule.py`).

## Finer neighborhood subdivision (MODEL-02)

Research dated 02.12.2026, not production: the 87-neighborhood bundle, API/UI, tariffs, and `backend/dispatch.py` were unchanged. Code: `scripts/model02_zones.py`; tests: `tests/test_model02_zones.py`; data and results: `data/processed/model02-zones/`.

**Subdivision.** Each of the 87 neighborhoods is split in half (174 zones) or into 4 parts (348 zones) by recursively cutting along the principal axis of its street-segment midpoints, at the weighted median using `training pickups + 1`. Weights use only June 3–9; evaluation days, depots, and vans do not influence selection. Subzones are nested within neighborhoods. A subzone's service point is the graph node of its most active training street. One subzone retains the neighborhood's production point, keeping the depot on its original node. Zone nodes are unique; distances use the same dispatch graph; discrepancies from the bundle for the 87 production points do not exceed 1e-5 km.

**Observed versus assumed.** Requests are the same 13 575 production-pool rows. Their subzones are determined by original street-type `StartCenterlineID`/`EndCenterlineID`, so exact coordinates are not assigned to trips. Subzone training profiles sum to production profiles within < 1e-3, and each request endpoint falls in a subzone of its production neighborhood. This is checked in `prepare`. June 10, 07:00 snapshot: **1 641** of 2 850 units are linked by street `ClosestCenterlineID` within the selected neighborhood. The remaining **1 209** (847 with NULL, 285 trail, the rest with streets outside the neighborhood) are allocated to their neighborhood's subzones in proportion to training returns. This allocation is **synthetic**; each neighborhood's sum exactly matches production.

**Comparison against the same ground truth.** In every scenario, both branches receive the same fleet of 175, 3 vans with capacity 10, 20 km/h, planner seeds 42, SA 200 iterations, OPT-03 parameters (refusal penalty 100), and identical fine initial inventory; the coarse branch sees its neighborhood sums. Batteries are disabled. Each plan is replayed in the fine-grained world: movements follow the van stop log, and customers follow the same requests. The coarse branch collects within a neighborhood for free and with full knowledge: first from the service-point subzone, then from the fullest subzones. Unloading occurs in the service-point subzone. This assumption favors the coarse branch. For the fine branch, replay exactly reproduces the simulator's own `served/unserved` (test).

**Corpus.** task: June 10–14 × morning/daytime/evening/night × environment seeds 2026–2028 = 60 scenarios; operations: 1 weekday × 5 dates × 3 seeds = 15. Total: 450 runs per resolution. No constraint violations (0). Scenario means:

| Resolution, method | operations: served in fine ground truth out of ≈175 | km | Van minutes | Planning time, ms |
| --- | --- | --- | --- | --- |
| none (both branches) | 147.9 (174 zones) / 126.8 (348 zones) | 0 | 0 | ≈ 60 |
| 87 → ground truth 174, greedy / SA | 149.8 / 150.1 | 76.9 / 70.6 | 327 / 295 | 621 / 1 489 |
| 174, greedy / SA | **160.4 / 160.3** | 143.1 / 121.3 | 627 / 522 | 1 457 / 3 126 |
| 87 → ground truth 348, greedy / SA | 126.1 / 126.2 | 76.4 / 69.8 | 320 / 289 | 603 / 1 646 |
| 348, greedy / SA | **139.2 / 140.3** | 128.9 / 118.0 | 621 / 542 | 2 816 / 5 387 |

In operations, the fine branch serves more in 14 of 15 scenarios at 174 zones; one greedy scenario ties. At 348 zones, the fine branch is better in 15 of 15. The coarse plan barely improves fine ground truth over none (+2 at 174, ≈0 at 348). The coarse branch's own metric (168 served) is inflated: it allows a customer to take a scooter anywhere in the neighborhood. The fine branch costs 1.7–1.9 times as many km, roughly twice the van minutes, and 2–3 times the planning time. An economic estimate using SA means at 174 zones: +10.2 trips against ≈186 model units of additional van cost. At average revenue ≈3.2 per trip, finer resolution breaks even if refusal penalty exceeds ≈15. At 348 zones the threshold is ≈10; for greedy at 174 it is ≈20. This is an estimate from means, not a recalculated objective.

task: comparison against fine targets. Coarse plans meet their aggregate goal (daytime/night 15/15), but fine ground truth retains **38–44** (174) and **56–66** (348) missing units, starting from 48–57 and 60–70. Fine plans leave 0–14 and 0–23 units. By construction, this metric favors the fine branch because the coarse branch cannot see subzone targets. Cost of detail: daytime makespan 196–201 → 246–248 min (174) and → 310–312 min (348), night 218–230 → 273–284 and → 367 min; km increase by 25–55%. In the evening, the coarse branch completes the task in 5–9 of 15 scenarios, the fine branch in 0–2.

**Conclusion and decision.** Measurements show that if customers may take a scooter only within their own subzone, planning with 174 zones adds approximately +10 served trips per day for 175 scooters, at a substantial mileage and makespan cost. Evaluation on 87 neighborhoods yields 8% more “served” trips under none (160 versus 148 in 174-zone fine ground truth); with 348-zone ground truth, the difference is 19% (157 versus 127). The key assumption is unverified: there is no data on how far customers are willing to walk. It is therefore unknown which of the three resolutions is closer to reality; 348 zones show the same trend. **Do not switch** the production model: the 87-neighborhood model remains primary, and finer subdivision remains a validated optional experiment. Adoption requires a team decision and BENCH-07 against fine ground truth. Batteries, multistop trips, closures, and 2–3-day operations were not included in this corpus. SA and greedy are heuristics; optimality is unproven. This is a small research corpus, not the final benchmark.

Reproduction (raw `trips.json`/`availability.json` and manifest are in `data/raw/experiment/`, outside Git):

```bash
python scripts/model02_zones.py prepare --raw data/raw/experiment --parts 2   # and --parts 4
python scripts/model02_zones.py run --parts 2 --workers 6                     # and --parts 4
```

Hashes: production bundle `55a1ecda…`, trips `0753e075…`, availability `86841e74…`, overlay p2 `341f2834…` and p4 `2124d418…`, code `8131aa7d…`, `backend/dispatch.py` `56f6e296…` (OPT-03, base `928cdfb`). Full values are recorded in `manifest-p*.json` and `results-p*.json`. Runs used commit `b28217b`. Repeating `prepare` reproduced the overlay byte for byte.

## Prepared files

Prepared outputs are listed in the [data catalog](../../data/README.md). They are in `data/processed/geography/`:

- `streets.geojson` — all downloaded segments and original keys.
- `neighborhoods.geojson` — neighborhood boundaries and calculated features.
- `landuse2020.geojson` — clipped actual-use polygons with original codes and our grouping.
- `neighborhood_profiles.csv` — one row per neighborhood with shares and a descriptive label.
- `manifest.json` — sources, versions, parameters, and checks.
- `minneapolis_map.png` — overview map with streets, boundaries, and actual land use coloring.

## Before full routing and demand classification

- Check road graph topology: endpoint connections, interchanges, bridges, directions, and turn restrictions. Confirm `SPEED_LIM`/`ONEWAY` units and values before calculating time. A road polygon or drawn line does not prove vehicle access.
- Separate the **service vehicle** network from the **scooter** network: pedestrian and bicycle paths are not driving edges for the van. Separate trail geometry is also needed to locate some trips.
- Add transfer hubs from [Metro Transit](https://svc.metrotransit.org/index.html). Its official [GTFS ZIP](https://svc.metrotransit.org/mtgtfs/gtfs.zip) contains current stops and schedules. It is not a 2024 archive; before using it in a historical scenario, find the corresponding version or explicitly label it as present-day context. GTFS was not downloaded in this task.
- Additional POIs are needed to distinguish universities from hospitals and identify late-night bars/restaurants. The `institutional` category and general commercial land do not make these distinctions. OSM data could be considered separately with its date and ODbL attribution; it was not used here.
- Land use from 2020 and current streets/boundaries create temporal inconsistency relative to 2024 trips. This is a prototype limitation; do not present the layers as a single historical snapshot.

The MVP graph, selected-slice joins, and profiles have already been prepared: see [experiment.md](experiment.md). The items above describe limitations and further improvements; there is still no complete trail join.
