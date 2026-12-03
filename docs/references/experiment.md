# Experiment and MVP design

Description of the implementation based on the initially incomplete brief. The full Week 14 requires additions: [requirements.md](../requirements.md), CORE-01–03 in [table.md](../table.md). The new dispatcher with batteries/3 vans/economics is described separately in [model.md](../model.md).

## Data and reproduction

The [preparation script](../../scripts/prepare_experiment.py), [manifest](../../data/processed/experiment/manifest.json), and [source description](datasets.md) record queries, dates, checksums, and exclusions. The City of Minneapolis publishes trips and availability with CC0 in metadata. Primary tables: [Trips 2024](https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/Motorized_Foot_Scooter_and_eBike_Trips_2024/FeatureServer/0) and [Availability 2024](https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/Scooter_and_Bike_Availability_2024/FeatureServer/0).

Slice: June 3, 00:00 — June 17, 00:00, 2024 in America/Chicago. API times are interpreted according to the declared UTC; the original clock semantics have not been independently confirmed. Only 14 availability snapshots at 07:00 local time are requested. This is the entire selected slice, not a full-season download.

Retrieved 50 300 trips and 18 004 availability records: counts and ObjectId sets match the ID query. The script resumes batches from `data/raw/experiment/`, checks response limits and completeness; completed cache files are checked by SHA-256. Raw files are excluded from Git. The prepared `bundle.json.gz` is included in the repository, so running the application does not require downloading the source again.

Lime/Veo/Spin scooters are included; bicycle companies are excluded. Spin is absent from this slice. Durations ≤60 seconds and >7 hours are excluded. The quality filter leaves 35 517 trips. Origins are resolved for 34 810 and destinations for 34 739; 204 with both endpoints unknown are excluded. Trail IDs and unknown endpoints are handled as separate boundary flows. 25 availability rows are unresolved; detailed counts are in the manifest.

87 neighborhoods are computational zones. A street ID is linked to a neighborhood through the segment midpoint; ambiguity is resolved using the first neighborhood ID in sorted order. Availability is linked first by explicit neighborhood name, then by street. This is spatial aggregation, not the precise position of each scooter.

## Profiles and road network

Only June 3–9 is used for average hourly departures/returns, split into weekday/weekend, and selection of each neighborhood's service point. Evaluation uses June 10–16. Returns after the training-week boundary do not enter the profile.

Hourly target inventory: `ceil(max(0, pickups_next_2h - returns_next_2h + 0.5 * pickups_next_2h))`. This is a simple heuristic with a buffer, not a trained forecast. Algorithms cannot see future evaluation-week trips.

The van network is built from city streets: B means both directions, F follows the geometry, T reverses it. Endpoints are rounded to a one-meter grid in EPSG:26915. Trail-class and degenerate segments are excluded. The largest strongly connected component contains 7 912 nodes and 24 253 directed edges. Dijkstra shortest paths are computed between all neighborhood service points; distances determine travel time. All 87 points were located without fallback snapping. Turn restrictions, congestion, bridge heights, and legal access on all edges have not been checked; matching endpoints do not guarantee correct interchange topology.

## Simulator

[engine.py](../../backend/engine.py) replays 07:00–22:00. Initial fleet inventory comes from the observed 07:00 snapshot; source departure times are rounded to 30 minutes, and return times are calculated using TripDuration. A customer trip can start when inventory is positive; the scooter is unavailable until return. A refused trip creates no return. Trips starting before the window and ending within it enter as external arrivals.

For simultaneous events, the order is: returns/external arrivals, van, departures, decision, map frame. Quantity conservation is checked:

`inventory + on customer trips + in van = initial inventory + boundary inflow − boundary outflow`.

One van starts empty in Downtown West. Defaults: capacity 20, speed 20 km/h, service time 1 minute per stop + 0.25 minutes per scooter. Transport takes actual model time; actual pickup is limited by current inventory and capacity. Decisions occur every 30 minutes, plans cover up to 60 minutes, with at most three pickup/drop pairs. Returning to the depot by the end of the day is not required.

Fleet fractions 50%/25% reduce only initial neighborhood inventories, rounded down. Demand, target profiles, and external arrivals remain unchanged. This is a stress modification, not observed historical fleets.

## Methods

[planners.py](../../backend/planners.py) compares:

- `none`: the van is unused.
- `greedy`: surplus→deficit pairs are ranked by quantity / (km + 0.5); the decoder respects time and capacity.
- `sa`: simulated annealing reorders the same candidates, starting from greedy; accepts deterioration with probability `exp(delta/T)` and retains the best solution found. Defaults: 300 iterations, T=100, cooling 0.985 to a minimum of 0.1, reproducible seed.

Planner objective: `100 × units of target deficit transported − 2 × km`. Coefficients are in model units, not money. The best solution for this objective does not guarantee fewer customer refusals: actual future events are unknown to the algorithm. SA's connection to the lectures is in the [course map](../course.md).

## Code and checks

[api.py](../../backend/api.py) provides `/api/health`, `/api/bootstrap`, POST `/api/compare`, and the built UI. Dates and numeric parameters are validated; two computations may run concurrently; the last 24 comparisons are cached. [App.tsx](../../frontend/src/App.tsx) contains the map, day playback, parameters, and strategy table. The API runs locally, without keys or external requests.

`make test`: 25 tests, backend coverage 93.45%; checks cover time/returns, boundary flows, fleet conservation, constraints, seeds, API, and real data. The UI was checked manually in a browser: changing day/method/parameters, recalculation, neighborhood selection, timeline, sources window, and 390 px width. The TypeScript/Vite build is checked separately. Comparison protocol and results: [benchmark.md](benchmark.md).

## Limits of the conclusions

Every scooter in a neighborhood is available to every request in that neighborhood: there is no walking distance or within-block routing. Observed trips represent fulfilled demand under the original operator, not all rental attempts. A high baseline service rate is therefore expected and does not demonstrate real service quality. There are no batteries/charging, breakdowns, competing operators, weather, or prices. One training week poorly represents seasonality. Land use from 2020 and current streets are not an archived 2024 snapshot. Results compare policies within this model; they do not promise an effect for an operator.
