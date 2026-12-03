# Minneapolis scooter depots: source checks

Checked December 1, 2026. We are looking for operators' service warehouses, not passenger parking, railway depots, or electric car chargers. Information dates are particularly important for a 2024 trip scenario.

## Search result

The primary sources inspected **did not yield a confirmed complete list of depots, their addresses, and charging-place counts**. This is the result of a limited search, not a claim that such data exists nowhere. Operator count does not determine warehouse count; one warehouse may serve several cities.

| Source | What it confirms | What it does not provide |
| --- | --- | --- |
| [MPRB Resolution 2024-53, 20.03.2024](https://agendasuite.org/iip/mprb/file/getfile/17553), pp. 1–3 | Lime and Veo participation in the 2024 program | Warehouse count, addresses, and charging places |
| [Operations Specialist vacancy, Lime, Minneapolis](https://jobs.ashbyhq.com/lime/58073d6b-1e49-44a7-a8a0-abff52058b6f/) | Search index describes field work in a van and warehouse operations in Minneapolis | Warehouse address, historical 2024 state, and capacity. Direct opening provides a JS shell, limiting verification |
| [City plan: Technology Strategy 3](https://go.minneapolismn.gov/final-plan/technology/strategy-3) | Mobility hubs combine transfers and different transport services | Not a registry of operator warehouses; hub count cannot be treated as depot count |
| [Saint Paul: EV Spot Network](https://www.stpaul.gov/departments/public-works/transportation-and-transit/ev-spot-network/ev-spot-network-project), updated 20.11.2023 | Charging network for Evie cars and personal electric vehicles | Its locations and power cannot be transferred to scooter charging |

Lime/Spin agreements from 2026 were also found in the city's LIMS; opening PDFs directly returned HTTP 403. A search excerpt requires charging in suitable premises but gives no addresses/capacity. These excerpts are not used as a confirmed list of 2024 warehouses.

Rejected as evidence: a Reddit mention of a warehouse in 2019 without an exact address; apartments named Lime; ordinary warehouses advertised for rent; Union Depot; car EV Spots. They do not confirm the required infrastructure.

## What our model can do

Real trips and the map remain real; depots and capacity will be explicitly synthetic until a source is found. Downtown West in the old MVP is currently an arbitrary starting point, not a known operator warehouse.

The user has already chosen **3** vans. Depot count has not yet been chosen and need not match van count. Proposal for the next discussion:

- One model warehouse: easier to check the cycle and fleet conservation; serves as the baseline.
- Two warehouses on opposite sides of the main flows/river: check mileage savings relative to one with the same total charging capacity.
- Three warehouses only as a separate experiment if measurable benefit justifies the infrastructure.

Select points from industrial/warehouse areas in the land use layer, snap them to accessible directed-graph nodes, and minimize access time weighted by training demand. Do not select locations using future evaluation-week events or present a point as an active Lime/Veo address. Before implementation, specific coordinates, road-access checks, and a recorded choice are required.

Separate depot parameters: total storage, simultaneous charging places, charging rate/time, ready inventory at experiment start, loading/unloading time. Building area and city fleet size do not determine these quantities. Numbers have not yet been assigned; preserve identical total resources when comparing several depots. Depot inventory is part of the total fleet, not silently added to it.

## GEO-05 experiment: one model depot versus two (after OPT-03)

A separate reproducible experiment (`scripts/geo05_depots.py`, `scripts/benchmark_geo05_depots.py`, `tests/test_geo05_depots.py`, artifacts in `data/processed/geo05-depots/`) compares 1 model depot and 2 model depots on the post-OPT-03 base (`refusal_penalty = 100`, fleet of 175 scooters, 3 initially empty vans with capacity 10 each, 20 charging places, 15 ready reserve scooters). The production bundle, API/UI, and `backend/dispatch.py` were unchanged.

### Selecting model locations (training flows and graph only)

From 19 neighborhoods with industrial land use share `industrial_share >= 0.1`, using training weekdays June 3–9, 2024 and the directed graph's shortest-distance matrix (`bundle.json.gz` SHA-256 `55a1ecdab2ea9b0b672e0f89332e36c69552e192a32020d44c3165860b26c64a`):

- **1 depot:** `79 North Loop` (`industrial_share = 0.2144`, graph node `3565`) — round-trip mileage weighted by training demand **6.6999 km**.
- **2 depots:** `79 North Loop` + `86 East Phillips` (`industrial_share = 0.1259`, graph node `5513`) — **5.1349 km** (**−1.5650 km / −23.36%**; nearest-depot training demand shares `51.57% / 48.43%`). This pair is also optimal for returns (`5.1675 km`) and total activity (`5.1512 km`). The runner-up pair is `26 Marcy Holmes + 79 North Loop` (`5.2509 km`). Locations are hypothetical, not actual warehouse addresses.

Equal-resource allocation for 2 depots: charging places `10 + 10 = 20`, initial reserve `8 + 7 = 15` (within the fleet of 175), empty van starts `2 + 1` (`79, 79, 86`), and a separate `3 + 0` control (`79, 79, 79`). In the simulator, each depot has separate waiting queues, charging places, ready inventories, and release only at `SOC = 100%`.

### Static evaluation and `task` mode (without charging or queues)

The static transport evaluation and `task` mode (60 scenarios: 4 slots × 5 weekdays June 10–14 × 3 environment seeds `2026–2028`, SA 200 iterations) **do not test the charging cycle**:

| Variant | Completed | Remaining imbalance | Mileage, km | Makespan of completed scenarios, min |
| --- | ---: | ---: | ---: | ---: |
| 1 depot (`North Loop`) | 39 / 60 | 1.85 ± 3.15 | 151.51 ± 34.25 | 224.46 ± 38.80 |
| 2 depots (`North Loop + East Phillips`) | 39 / 60 | 1.80 ± 3.12 | 152.10 ± 33.79 | 223.50 ± 35.77 |

The paired difference `2 depots − 1 depot` in `task` is close to zero (`+0.59 ± 13.04 km`, makespan `−1.27 ± 19.42 min` on 38 shared completions), because all transport after the initial depot departure is between neighborhoods.

### Full `operations` cycle (3 weekdays from June 10, 5 seeds `2026–2030`, SA 100 iterations, fixed optimizer `seed = 42`)

| Variant and method | Served | Unserved | Mileage, km | Profit (model units) | Objective (model units) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `none` (both) | 417.60 | 48.00 | 0.00 | 1383.72 | −3416.28 ± 713.57 |
| 1 depot, `greedy` | 449.20 | 16.40 | 344.01 | 244.98 | −1395.02 ± 131.25 |
| 2 depots, `greedy` | 449.20 | 16.40 | 354.84 | 211.29 | −1428.71 ± 199.95 |
| 1 depot, `sa` | 449.40 | 16.20 | 310.34 | 366.49 | −1253.51 ± 327.54 |
| 2 depots (start `2+1`), `sa` | 450.40 | 15.20 | 271.12 | 521.09 | −998.91 ± 243.39 |
| 2 depots (start `3+0`), `sa` | 450.00 | 15.60 | 296.55 | 425.19 | −1134.81 ± 180.68 |

In a paired comparison on this limited 5-seed corpus (with fixed `sa_seed = 42`), under `sa`, 2 depots (`2+1`) outperform 1 depot in **5 / 5** cases for mileage (`−39.23 ± 28.22 km`), van working time (`−151.71 ± 115.56 min`), profit (`+154.60 ± 99.99`), and `objective` (`+254.60 ± 97.11`, averaging `+84.87` model units/day). Descriptively, across controls: with a `3+0` start, the average `objective` improvement relative to 1 depot is `+118.70` (`−1134.81` versus `−1253.51`); with a `2+1` start, it is `+254.60` (`−998.91` versus `−1253.51`). Nonlinear SA search and discrete plan selection on a limited sample of 5 seeds prevent interpreting this difference as an exact causal decomposition of contributions. Under `greedy`, by contrast, 2 depots are slightly worse (`−33.69` in `objective`, `+10.84 km`).

At the standard 50 km range, on-road collections and charging do not occur within the 3-day window (`collected = 0`, `charged = 0`), so this corpus does not stress charging queues. A separate synthetic stress run tested queues (`nominal_range_km = 20`, `soc = 0.05..0.35`, 3 days, 5 seeds, SA):

- **1 depot (20 places):** `98.2` collected, `98.2` charged, charger utilization `0.2144`, mean queue wait **`79.76 min`**, mileage `1146.29 km`, `objective = −5583.55 ± 437.12`.
- **2 depots (10 + 10 places):** `97.4` collected, `97.4` charged, charger utilization `0.2133`, mileage **`1063.56 km`** (`−82.74 ± 98.09 km`, better in 4 / 5), `objective = −5136.86 ± 274.24` (`+446.69 ± 638.73`, better in 4 / 5), but **mean queue wait increased to `114.64 min` (`+34.88 ± 15.14 min`, worse in 5 / 5)** due to loss of pooling and uneven load (`North Loop`: `60.4` collections and `173.77 min` wait versus `East Phillips`: `37.0` and `15.38 min`).

### Conclusion and conditional infrastructure assessment

Actual depot rents, power connection costs, and maintenance rates are unknown, so no claim of real profitability is made. Under a conditional break-even threshold in model units, a second depot under SA is justified only if its additional fixed costs are below `~84.9` model units/day for `objective` (or `~51.5` units/day for `operating_profit`). For the baseline MVP and `task` mode, switching to 2 depots provides no benefit and is not introduced into production defaults.
