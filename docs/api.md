# New dispatcher contract

Agreed contract for parallel implementation. The old `/api/bootstrap`, `/api/compare` and `backend/engine.py` remain for reproducing the old benchmark. The new interface is at `/`, the old one at `/legacy`.

## Input

`GET /api/dispatch/bootstrap`: `zones` (same GeoJSON, id 0–86), `dates` (5 weekdays), `depot` (neighborhood index), `depot_position` `[lon,lat]`, `manifest`, `map` (`roads`/`water` as in the old API). No real depot is claimed. Where needed, `roads` is an array of `{id, path: [lon,lat][]}` for selecting a closure.

`POST /api/dispatch/run`:

```json
{"date":"2024-06-10","mode":"task","period":"morning","fleet_size":175,"vehicles":3,"capacity":10,"speed_kmh":20,"days":1,"battery":false,"iterations":200,"seed":42,"environment_seed":2026,"charging_places":20,"charge_minutes":240,"van_cost_multiplier":1.5,"return_weight":1.1,"closures":[]}
```

`mode`: task or operations. `period`: morning/daytime/evening/night. Task is an independent fixed rebalancing task without customer trips, with a horizon ending at the next slot and batteries disabled. Operations spans 1–3 continuous days starting at 07:00, using only consecutive weekdays from the extract (no crossing a weekend); batteries are optional. `fleet_size` 150–200, `vehicles` 2–5 (default 3), `capacity` exactly 10 in the new API. `iterations` 20–800. Unknown fields and dates are rejected. All numeric parameters are bounded; NaN/inf are forbidden.

Additional field `return_to_depot`: boolean or null. null/omission means a return preference in operations and disabled return in task; the UI stores an unselected value as null and sends the computed boolean for the current mode; a manual choice persists across mode changes. The `return_weight` does not make returning a hard constraint. `maintenance_blocked` is a subset of physically empty refusals where neighborhood stock taken for charging has not yet been replaced; the energy penalty uses `energy_blocked + maintenance_blocked`.

Closure: `{road_id: string, minute: number, duration: number}`. Time is relative to the experiment start, with no planner foresight of the event; up to 10 events, IDs from the prepared graph, duration 5–240 minutes. In the UI, adding an event at the current minute triggers deterministic recalculation with the same seed: the past is preserved, the future changes. A vehicle may finish an edge it already occupies; replanning occurs at the next node. Traffic events change future times/paths.

## Output

Comparison of all three policies in the same environment: `{date, mode, period, start_hour, horizon, config, results: {none,greedy,sa}}`.

For each result:

- `metrics`: `requests, served, unserved, service_rate` (null without requests), `empty_blocked, energy_blocked, initial_scooters, relocated, collected, deployed, charged, distance_km, vehicle_minutes, runtime_ms, constraint_violations, remaining_imbalance, completed, makespan_minutes` (null if the task is incomplete; both completed/makespan are null in operations), `replans, revenue, van_cost, charging_cost, operating_profit, energy_penalty, terminal_return_cost, objective`.
- `frames` every simulated minute: `minute, stock[], targets[], low_battery[], in_transit, mean_soc, served, unserved, depot: {ready,charging,queued}, trucks[]`. Truck: `id` (0–2), `position: [lon,lat]`, `node`, `load`, `status`, `next_road_id: string|null`. Position is interpolated along the actual edge being traveled. `closed_roads[]` and per-zone served/unserved may be added.
- `moves[]`: `{id, truck_id, departure, arrival: number|null, completed: boolean, origin, destination, action, quantity, distance_km, path: [lon,lat][], roads: string[], segments?: [{departure,arrival,path}]}`. Origin/destination are neighborhood indices; geometry is stored directly in the move, and different replanned paths for the same pair do not overwrite one another. A null origin is allowed for movement from an intermediate node; the path is always specified. An unfinished trip has arrival=null and completed=false; timed segments correspond to roads by index.
- `customer_trips[]`: served simulation rides only, `{id, scooter_id, departure, arrival, origin, destination, distance_km}`. Times are minutes from scenario start; endpoints are neighborhood indices. Arrival retains its scheduled time even beyond the horizon. Refused requests are absent; task mode has an empty array. This additive presentation trace does not change decisions, physics or metrics. There is no customer street route or GPS track; the UI draws explicitly schematic zone connections (loops for same-zone trips). Older responses without this field remain displayable.
- `route_sheets[]`: per van, `{truck_id, distance_km, vehicle_minutes, delivered, collected, finished_at, stops[]}`; stop `{minute, zone, action, quantity}`. Assignments can be derived from moves, but route sheets show actual actions separately from planned ones.
- `events[]`: `{minute, kind, text, truck_id?, road_id?}` for closures/reopenings/replanning/unreachability and charging. If `truck_id` is present, the first number in `text` is the same zero-based number (in any language): the UI replaces it with a one-based number.
- `initial_scooters`/`final_scooters`: individual `{id,soc,health,location,...}` for auditing; `depot_releases[]` with SOC=1. The full set of units is conserved.

`constraint_violations` counts failed checks, not individual violations. Fleet conservation, SOC in 0–1, health no greater than 1, and capacity are checked when building each frame and once again at the end of the horizon, so a persistent violation is counted in each frame and the count depends on `frame_interval` (web: 1 min; Python default: 5 min). Multistop also checks capacity at every loading operation. Zero means no violations were found by these checks; states outside frames and multistop loading operations are not checked.

Charging parameters/rates/wear are synthetic and labeled in the UI. Profit does not replace makespan for the required task. In task, show residual imbalance; in operations, show service/energy/economics rather than presenting an ongoing current deficit as a completed static task.

`refusal_penalty` (0–1000, default 100) sets the same penalty for any unserved request in operations: ordinary emptiness, energy or maintenance. It is also explicit in the response configuration; the Python coefficients `energy_penalty`/`empty_penalty` equal the chosen value. Metrics add `empty_penalty` and `service_penalty`; the total penalty is the sum of the energy component and ordinary emptiness without double-counting maintenance, i.e. `refusal_penalty × unserved`. `objective = operating_profit − service_penalty − terminal_return_cost`. Zero disables penalties. Older clients omitting the new field receive the default 100.

Responses larger than 1000 bytes support gzip with `Accept-Encoding: gzip` and `Vary: Accept-Encoding`. Decompressed JSON is identical; the browser decompresses automatically. Without compression negotiation, ordinary JSON is returned. The cache holds at most 4 prepared uncompressed JSON responses rather than result object trees; compression is a separate transport layer. A ready cached response does not occupy a computation slot and is served even when both slots are busy; a new calculation then receives 429.

## Data

`data/processed/dispatch/bundle.json.gz`, recipe `scripts/prepare_dispatch.py`: graph `{nodes: [lon,lat][], edges: [u,v,km,coords,road_id,sensitivity][]}`, `zone_nodes`, `zones`, `profiles`, `initial` (historical neighborhood weights), `distances`, `requests: [id,minute_from_June10_07,duration_minutes,origin,destination,km][]`, `dates`, `depot`, `manifest`. The closed urban scenario explicitly excludes unknown/trail endpoints. Scooters/requests are scaled to 175; original aggregates are not trajectories of identifiable scooters.

The modeled depot was chosen among neighborhoods with >=10% industrial land use by minimizing round-trip distance weighted by training demand: North Loop. One depot, 20 simultaneous charging slots, 240 minutes for 0→100% by default; depot stock is included in the total fleet. These are working implementation parameters, not real operator information.
