# New dispatcher: three vans, graph, makespan, batteries and depot

Implementation: `backend/dispatch.py` (model), `backend/dispatch_api.py` (API following the [contract](api.md)), `scripts/benchmark_dispatch.py`. The old engine `backend/engine.py`, `/api/bootstrap`, `/api/compare` and old benchmark are unchanged; the old interface is available at `/legacy`. All rates and battery parameters are **synthetic model units**, not money or operator data. Solution optimality is not proven: greedy and SA are heuristics.

## Modes and defaults

| | task | operations |
| --- | --- | --- |
| Purpose | Fixed stock → fixed targets, makespan | Continuous 1–3 consecutive weekdays, from 07:00, without daily resets |
| Fleet / vans | 175 / 3 with capacity 10 | 175 / 3 with capacity 10 (15 charged scooters at the depot **are included** in 175) |
| Horizon | Selected slot: morning 07→10 = 180 min, daytime 10→17 = 420, evening 17→22 = 300, night 22→07 = 540; additional full_day 07→07 = 1440 min | 1440·days |
| Customers, batteries | None (API forbids batteries) | Scaled requests; batteries controlled by a flag |
| Initial stock | Sample of 175 scooters from the current slot’s return profile (training, environment seed, date) | Largest remainders from the June 10 07:00 snapshot (`initial`), scale 160/2850 |
| Targets | Slot: next slot’s departure profile (training), largest remainders, sum = fleet. Full_day: targets change at 07/10/17/22, always using the next slot’s profile | Departure profile for the [hour+1, hour+3) window, updated hourly |

Targets use only the training week (June 3–9). The optimizer does not see future requests or closures. Result times are minutes from the experiment start; absolute hours (slot offsets 0/180/600/900 min) are used only for traffic: `RoadNetwork.traffic_level` (07–10 ×1.7, 17–20 ×1.9, synthetic edge sensitivity).

`full_day` is an additional task option covering 07:00–07:00 the next day. Initial placement uses the morning slot’s return profile; targets follow the next slot’s demand: daytime at 07:00, evening at 10:00, night at 17:00 and next morning at 22:00. Customer trips are still not modeled in `task`; target placement and travel times change.

Map playback (UX-11) uses a continuous visual clock and timed van road segments; stocks/cargo remain minute snapshots. Operations additionally exports the served `customer_trips` trace for schematic animated zone connections. The source has no GPS tracks: curves and local loops are presentation geometry, do not determine customer distance or energy, and do not route customers around closures. No planner, physics, coefficients or benchmark artifacts change. Six deterministic task/operations results (none/greedy/SA, June 10, 175 scooters, SA60; operations batteries on) were fully equal to base `010cd8e` after removing the additive trace; this is a regression check, not a new benchmark.

## Model

- **Graph and replanning.** A van traverses edges using its actual entry time (`RoadNetwork.edge_minutes`); its position is stored and interpolated along the edge. A `road_id` closure blocks both directions and applies only when the event occurs; an edge already occupied is finished, with replanning at the next node. Traffic level changes also trigger replanning. Paths do not enter closed edges. If no path to the destination exists before loading, the job is canceled (reservations released, pair remembered until the closure set changes); with usable cargo, the van chooses the nearest reachable deficit neighborhood; without an alternative, it waits for reopening (`status: blocked`). Depleted cargo goes only to the depot. The alternative deficit quantity does not yet limit the entire unload; the original neighborhood remains unresolved. Details and regressions: engine update.
- **Reservations.** Vans share stock. A job marks specific scooters (`reserved`): this is a *soft* reservation for planning other vans; customers retain access until actual loading (preferring unreserved scooters). IDs are rechecked on loading: rented scooters are replaced by other suitable ones, otherwise quantity is reduced (`job_clamped`), or the job is removed if zero (`job_released`). Deliveries count as `incoming` using actual quantities; there is no double assignment.
- **Jobs**: `relocate` neighborhood→neighborhood; `collect` depleted scooters (<10 km range) → depot; `deploy` depot (SOC=1 only) → deficit neighborhood. Collection may wait indefinitely with no waiting penalty. **Collection has no intrinsic value** (including “emptying” a dead zone): it is assigned only if there is target deficit it can cover and the scooter can reach the depot, charge and be redeployed before the horizon ends (estimated from the training forecast, without future request knowledge).
- **Policies**: `none` does nothing. `greedy` ranks candidates by value density and chooses a van with early completion. `sa` starts from greedy order, uses swap/insertion, cooling 0.985 (temperature based on cost scale), and stores the best evaluated plan; `iterations` 20–800, deterministic seed (seed, epoch number). Up to 3 jobs per van are planned; the first is executed, and the rest are recalculated when a van becomes free, charging changes, a closure occurs, and every 15 min (operations). **Task: lexicographic scoring** — reward 10⁶ per resolved unit, then distance/working minutes and makespan (weight 2/min): a feasible unit is never discarded as “uneconomic”. **Operations:** jobs with net value ≤0 are excluded; an empty plan is possible. Ranking uses the base distance matrix; execution uses exact graph routes.
- **Makespan.** Maximum time of the last *delivery* across vans (`finished_at` is set only on unloading, not loading); optional depot return is excluded. `null` if `remaining_imbalance>0` or vans carry cargo (`completed:false`). Unfinished moves have `completed:false`, `arrival:null`. `completed`/`makespan` are `null` in operations. Van working minutes include only elapsed loading/unloading time (partial at the horizon).
- **Batteries (operations).** Initial SOC U[0, 1] (once, environment seed), health U[0.9, 1], range = 50·health·SOC km. A trip requires range ≥ trip km + 1 km reserve; energy is deducted once at departure; the scooter returns after the trip duration (served trips only). Customers take the scooter with the greatest range. `energy_blocked`: free scooters exist but none has sufficient charge; `empty_blocked`: none is free.
- **Depot** (North Loop, chosen in preparation; not real infrastructure): 20 slots, FIFO, 240 min from 0 to 100% proportional to the charge deficit, continuous charging; releases require SOC=1 (`depot_releases`). Degradation: each completed cycle decreases health by U[0, 0.001] (a function of seed, scooter and cycle number, independent of policy), no lower than 0.7 and never increasing (`min(health, max(floor, health−loss))`, even if health_min < floor). Ongoing charging is reflected linearly in frame `mean_soc` and `final_scooters` (effective SOC); charging cost is proportional to actual energy added, without double-counting.
- **Economics**: revenue 1 + 0.2·trip minutes; van 1.5·(2/km + 0.1/working minute) (movement + loading/unloading, excluding idle time); charging 1 per full charge; configurable shared `refusal_penalty` for any unserved request (0–1000, default 100; D-22). Each request is counted once, including the maintenance subset of empty neighborhoods. `operating_profit = revenue − van_cost − charging_cost`; `objective = operating_profit − service_penalty − terminal_return_cost`, where `service_penalty = energy_penalty + empty_penalty`, equal to `refusal_penalty × unserved` with a common coefficient. Soft return: terminal cost `return_weight` (default 1.1, configurable) × (path cost from the current node) is counted separately and **enters the operations plan score as a delta** (a job ending farther from the depot is penalized by the increase in future return cost). `return_to_depot` (default: **on in operations, off in task**, keeping task results comparable; API field `return_to_depot`): an idle van without a job returns only in the final `return_window`=60 minutes if (weight−1)·C > 0 and time permits; the decision is explicitly triggered when the return window opens, rather than depending on unrelated events. This move has `action:'return'` (included in distance and cost), is excluded from makespan and is optional.
- **Operations targets and utility (`target_model`).** Default `forecast`: expected departures over the next two hours from the training profile scaled to the fleet (175/2850), rounding with buffer 0.25; target sum differs from fleet size (≈15–30 versus 160). Job utility is bounded by expected trips: margin 1+0.2·11 min (brief: 10–12 min) plus the shared refusal penalty (OPT-03 / D-22), multiplied by expected service gained at the recipient minus the donor’s loss. After OPT-02, with batteries enabled, expected reduction of the energy/maintenance refusal penalty is added, also accounting for the donor (D-21). Positive fractional demand in an energy-limited zone can create a one-unit candidate even if the rounded target is 0; utility remains fractional. Collection receives no avoided-refusal bonus merely for emptying a neighborhood: it needs demand for charged scooters and time for the charging/redeployment cycle. Coefficients were not fitted to the test week. `fleet` is the earlier scheme (all 160 scooters redistributed hourly by profile), retained for comparison. Task independently keeps balanced targets totaling 175.
- **Refusals and maintenance (proxy).** Physical metrics remain: `energy_blocked` (a scooter exists but lacks suitable charge) and `empty_blocked` (no scooters in the neighborhood). To prevent collection of a depleted scooter from turning a penalized refusal into an unpenalized one, a per-neighborhood `maintenance` deficit is tracked: +1 on actual collection of a depleted scooter, −1 on actual arrival of a *usable* scooter in that neighborhood (depot deployment/relocation/customer return); depot charging and deployment elsewhere do not reduce it. `maintenance_blocked` is the subset of `empty_blocked` where neighborhood deficit >0. Energy component = `energy_penalty·(energy_blocked + maintenance_blocked)`; ordinary emptiness = `empty_penalty·(empty_blocked − maintenance_blocked)`. Their sum is the total penalty without double-counting (D-22). This is **an attribution proxy, not causal proof**: the refusal might occur without collection, and a replacement scooter from a neighboring area is not identified.
- **Closed city**: requests with unidentified endpoints are excluded in preparation; no scooters enter from outside. Requests are randomly sampled from the pool with probability 175/2850 (environment seed, identical for all policies).

## Checks actually performed

`.venv/bin/python -m pytest --cov=backend` (interpreter with dependencies from the parent worktree): **120 passed, backend coverage 96%** (threshold 80%). Tests: `tests/test_dispatch.py` (initial), `tests/test_dispatch_model.py`, `tests/test_dispatch_api.py`; the old 25 are retained. Coverage includes shared reservations and capacity, unfinished horizons, detours and inescapable closures, closures during travel (finishing the edge, preserving the prefix, replacing the path), reopening recovery, slot traffic (hour offsets 7/10/17/22), unit conservation, energy/empty refusals, finite charging slots and FIFO, wear (never increases even if health_min < floor), charge carried across days, reproducibility, the real graph, API (bounds, unknown road, weekends, >3 days, 429, 503, NaN).

Review regressions: (1) a single feasible task unit is not discarded as uneconomic (the old flat `unit_value=100` leaves it unfinished in the test); (2) loading work minutes count only elapsed time, including horizon truncation; (3) ongoing charging appears in frames and `final_scooters`, with cost equal to energy added; soft return (return penalty delta optimality, optionality, rejection on closure/insufficient time, exclusion from makespan); low forecast causes no relocations while flat value does; no fictitious collection benefit without replacement; audit: customers do not receive false `empty_blocked`/`energy_blocked` due to remote reservations (two minimal three-zone auditor reproductions), clamping/replenishing at loading, `finished_at` only on delivery, van zone update after an interrupted trip, overlapping closure log. Additional checks: no value for emptying a zone through collection; a collected but unreplaced scooter causes the same penalty as an uncollected one (`maintenance_blocked`); replacement in the same zone reduces deficit, another zone/charging/depleted return does not; terminal return delta affects the plan; return occurs only in the last 60 min and defaults on only in operations. A 500 on `NaN` was previously found and fixed.

### Repeat check QA-06 / REL-04 / QA-09, December 2, 2026

Version `3929eea` from `928cdfb` after OPT-03 was checked; changes concern validator and archive reproduction. Regressions M1 (interrupted empty trip), reachable multistop delivery recovery, capacity and horizon already passed on the initial version. No physics/planner changes were needed. Actual validator input gaps were fixed: missing/composite `truck_id` raised an exception, NaN/Infinity closure times falsely passed, strings/None raised exceptions. Such IDs and times, including closure events in the log, now return a violation.

An additional 240 limited synthetic runs (seed 20261202, single-trip/multistop, greedy/SA, varied capacity and partial horizons) and 12 Minneapolis graph runs with zone isolation before/after departure and reopening were performed. Physical replay, fleet conservation and the constraint counter found no violations. This checks a specific version and cases, not all inputs or future changes; the interrupted StageB is not declared complete. MODEL-02/GEO-05 will need another check if integrated.

`python -m pytest --cov=backend -q` on this version: **388 passed, coverage 96.05%**. In a clean Git snapshot of `3929eea` without `.git` or old caches: `python scripts/replay_multistop_trace.py` → violations=[]; `python -m pytest tests/test_dispatch_trace_compatibility.py tests/test_dispatch_validator_inputs.py tests/test_dispatch_tour_recovery.py -q` → **87 passed**. The existing Python 3.14.2 interpreter and dependencies were used; the environment was unchanged. Frontend was unaffected and not retested.

For QA-09, all 10 original bundle fields were compared with original `10e93423…`: graph, zone_nodes, zones, profiles, initial, distances, requests, dates, depot, manifest match completely. Only road_names labels were added in `55a1ecda…`. A separate [compatibility manifest](../data/processed/dispatch-multistop/bundle-compatibility.json) connects both file SHA values, the shared semantic SHA and each original field’s SHA. `python scripts/replay_multistop_trace.py` checks current bytes and all original fields before physical replay; the original trace and provenance are unchanged. Runtime does not access Git or old caches. This reproduces the physical trace, not the original search using old code.

**OPT-01 recommendation:** retain `multistop=False` and Python-only pending the coordinator’s decision. Recovery works in checked cases, but the mode is limited to task without batteries; usefulness on the final combined model has not yet been measured by final BENCH-07, and API/UI activation needs a separate verifiable contract. Archived morning 6/45 is historical, not a new benchmark result or proof that remaining cases cannot finish.

## Benchmark

### Final dispatcher corpus BENCH-07, December 2, 2026

The run used clean fixed code `d78e861` after OPT-03/QA-11: 87 neighborhoods, one depot, 175 scooters, 3 initially empty vans of capacity 10, 20 km/h, `multistop=False`, shared penalty 100. Soft return uses Python default `return_weight=1.1`; per-minute UI output does not determine CLI saved-frame frequency (5 min here). Input bundle SHA-256 `55a1ecda…`, engine `56f6e296…`; full SHA values, defaults, commands and environment: [provenance.json](../data/processed/dispatch-benchmark/provenance.json).

Command: `python scripts/benchmark_dispatch.py --workers 2`. Total **216 runs**: task — 4 periods × 5 weekdays June 10–14 × 3 environment seeds 2026–2028 × 3 methods = 180; operations — 3 consecutive weekdays from June 10 × 3 seeds × batteries on/off × forecast/fleet targets × 3 methods = 36. SA seed 42; task 200 iterations, operations 100. Parameters were not tuned to results. Constraint violations: **0**. Data: [runs.json](../data/processed/dispatch-benchmark/runs.json), [summary.json](../data/processed/dispatch-benchmark/summary.json), [summary.csv](../data/processed/dispatch-benchmark/summary.csv).

**Task**, means across 60 scenarios per method. Makespan is averaged only over successful scenarios; success sets differ, so these means are not a paired speed comparison.

| Method | Completed | Residual imbalance | Distance, km | Successful makespan, min | Computation, ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| none | 0/60 | 40.80 | 0.00 | — | 40 |
| greedy | 35/60 | 1.88 | 152.61 | 217.92 | 767 |
| sa | 39/60 | 1.85 | 151.51 | 224.46 | 866 |

| Period | Completed greedy / SA out of 15 | Remainder greedy / SA | Distance greedy / SA, km |
| --- | ---: | ---: | ---: |
| morning | 0 / 0 | 6.73 / 6.87 | 99.66 / 99.15 |
| daytime | 15 / 15 | 0.00 / 0.00 | 156.81 / 158.34 |
| evening | 5 / 9 | 0.80 / 0.53 | 182.00 / 179.68 |
| night | 15 / 15 | 0.00 / 0.00 | 171.97 / 168.86 |

Paired SA versus greedy comparison (60 pairs): lower remainder in 9, higher in 6, equal in 45; lower distance in 34 and higher in 26 (mean difference −1.10 km). Differences were not tested for statistical significance; one SA seed does not support a general superiority claim.

**Morning remains incomplete:** 180-minute window and synthetic traffic ×1.7, mean remainder 6.73 / 6.87. This is the result of these heuristics and budget, not proof that no feasible solution exists. Optional multistop is excluded from this corpus; its historical results and audit boundaries remain separate.

**Operations**, means over 3 environments, 3-day horizon. Forecast is the current forecast target model; fleet is the earlier whole-fleet placement variant; they are not mixed. With the shared penalty, `service_penalty=100 × unserved`; profit is separate from the penalized objective.

| Batteries / targets | Method | Served | Refusals | Distance, km | Profit, model units | Objective, model units |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| on / forecast | none | 409.33 | 47.67 | 0.00 | 1378.27 | -3388.39 |
| on / forecast | greedy | 441.67 | 15.33 | 348.30 | 220.97 | -1312.37 |
| on / forecast | sa | 442.67 | 14.33 | 309.20 | 368.32 | -1065.01 |
| on / fleet | none | 409.33 | 47.67 | 0.00 | 1378.27 | -3388.39 |
| on / fleet | greedy | 424.33 | 32.67 | 471.39 | -318.02 | -3584.68 |
| on / fleet | sa | 426.33 | 30.67 | 476.57 | -324.99 | -3391.66 |
| off / forecast | none | 414.33 | 42.67 | 0.00 | 1411.96 | -2854.71 |
| off / forecast | greedy | 443.33 | 13.67 | 214.27 | 719.95 | -646.72 |
| off / forecast | sa | 444.67 | 12.33 | 168.61 | 890.58 | -342.75 |
| off / fleet | none | 414.33 | 42.67 | 0.00 | 1411.96 | -2854.71 |
| off / fleet | greedy | 429.33 | 27.67 | 532.79 | -495.68 | -3262.35 |
| off / fleet | sa | 430.67 | 26.33 | 482.78 | -300.37 | -2933.70 |

With forecast, SA has a better objective than none in all 6 pairs across both battery variants; service increases while operating profit is below none. With fleet, SA is worse than none in 4 of 6 pairs: mean objective difference −3.26 with batteries and −78.99 without. Higher service or penalized scores do not prove financial viability. Raw pre-OPT-03 objectives are not compared with the new formula.

### BENCH-07 sensitivity: separate 900-run corpus

Command: `python scripts/dispatch_sensitivity.py --workers 2`; 720 task + 180 operations. Task: two weekdays, 4 periods, 2 environment seeds, 9 conditions, none/greedy and SA with seeds 42/43/44. Operations: 3 days from June 10, 5 environment seeds, 2 target variants, 6 conditions, 3 methods, SA42. The grid was set in advance; this is the same evaluation week, without an independent transfer check. [Results](../data/processed/dispatch-sensitivity/summary.json), [rows](../data/processed/dispatch-sensitivity/runs.json), [provenance](../data/processed/dispatch-sensitivity/provenance.json). Violations: **0**.

| Task change | SA completed | Mean remainder | Mean distance, km |
| --- | ---: | ---: | ---: |
| 50 iterations | 36/48 | 1.83 | 151.16 |
| 200 iterations (base) | 35/48 | 1.92 | 151.56 |
| 800 iterations | 33/48 | 2.00 | 153.32 |
| 15 km/h | 24/48 | 3.25 | 138.66 |
| 25 km/h | 36/48 | 1.31 | 157.08 |
| 4 vans | 36/48 | 1.10 | 162.29 |
| 5 vans | 36/48 | 0.56 | 167.95 |

At base settings, SA seeds 42/43/44 give 12/11/12 completions out of 16 each. A larger budget does not guarantee better final execution under sequential replanning; settings were not changed after the run. Capacities 15/20 match base quality in this corpus, but both are **outside the brief** (capacity must be 10).

Forecast operations, SA, means over five environments:

| Refusal penalty | Served | Distance, km | Profit, model units |
| --- | ---: | ---: | ---: |
| 50 | 444.80 | 189.96 | 792.15 |
| 100 (base) | 449.40 | 310.34 | 366.49 |
| 300 | 456.20 | 488.71 | −248.61 |
| 1000 | 457.40 | 927.96 | −1815.09 |

Changing the penalty changes the objective formula itself, so the table compares service and profit rather than raw scores. Reevaluating fixed trajectories with common base rates 1.5/100 gives penalty300 a mean objective gain of +64.90 over base, penalty1000 −1386.31; this is a diagnostic comparison on the same data, not grounds for fitting coefficients retrospectively.

Reducing the van cost multiplier to 0.5 in forecast increases SA service to 454.80 and distance to 513.27 km; increasing it to 3 reduces them to 444.80 and 176.44 km. These profits use different rates and do not prove that cheap transfers are achievable in reality. For fleet at base settings, SA objective is −3717.32 versus greedy −3679.25 and none −3416.28; changing the penalty in the checked grid did not change fleet trajectories. This variant’s limitations are disclosed.

The main corpus took 81.8 s, sensitivity 452.3 s locally, with two processes at each stage alongside an independent benchmark. Artifact runtimes depend on the machine and contention; they are not site latency or isolated CPU measurements. The 216 and 900 corpora are not combined into one sample. Their checks establish artifact consistency, not an independent algorithm audit.

### Idle vans at low speed: QA-10 reproduction, December 2, 2026

Parameters from the user’s screenshot: operations, June 10, 3 days, 200 scooters, 5 vans of capacity 10, 5 km/h, batteries on, 20 charging slots, 240-minute charging, van cost ×1.5, return enabled with weight 1, SA260, seeds 42/2026. Release v0.1.3 code reproduced all vans remaining idle: none/greedy/SA have the same 0 moves, 0 km, 433 served requests of 488; 31 energy refusals and 24 due to no scooter, 0 constraint violations.

The cause is the `Sim.plan` score: expected benefit is bounded by a two-hour forecast and unprofitable jobs are discarded. At 5 km/h off-peak, modeled movement cost per kilometer is `1.5 × (2 + 0.1 × 12) = 4.8` illustrative units plus service; expected margin per trip is 3.2, while additional zone demand may be less than one trip. A 3-day operations horizon does not mean 3-day planning: one evaluation is limited to 90 minutes. With an empty/nonpositive initial plan, SA does not start searching (`best_score > 0`); more iterations do not change this branch. At return weight 1, soft return also produces no movement: `(weight − 1) × cost = 0`.

Control on identical inputs: changing only speed to 20 km/h gives SA 4 moves, 3 transferred scooters, 3.6643 km and 439 served requests. A diagnostic reduction of van cost to ×0.1 at 5 km/h gives 72 moves, 40 transferred, 98.3493 km and 456 served; ×0.1 is outside public UI/API bounds and is not proposed as a new rate. These are sensitivity checks, not parameter fitting or proof of optimality.

A material limitation: the energy refusal penalty of 100 enters final `objective`, but candidate utility does not estimate its expected reduction. Thus idling reflects the current approximate score’s decision, not proven unprofitability of rebalancing under the final objective. Weights must not be changed arbitrarily to make the map move. Existing regression check: `.venv/bin/python -m pytest tests/test_dispatch_model.py -k 'low_forecast or forecast_utility or uneconomic_job' -q` — 3 passed. QA-10 changed neither the engine nor published benchmark results.

### OPT-02 score change verification, December 2, 2026

Comparison with v0.1.3 on a preselected diagnostic grid: fleet 175/200 × batteries off/on × speed 5/20/40 km/h × environment seed 2026/2027; June 10, 3 days, 5 vans, SA42, 60 iterations, cost ×1.5, soft return on with weight 1. Each of 24 environments uses none/greedy/SA, totaling 72 runs before and 72 after. Inputs, rates, request streams and seeds are identical between versions; none results are unchanged. This checks a fix on the evaluation week, not independent validation or a new full benchmark.

Means over 12 scenarios with batteries:

| Method | Served, before → after | Energy refusals, before → after | Distance, km, before → after | Objective, before → after | Operating profit, before → after |
| --- | ---: | ---: | ---: | ---: | ---: |
| Greedy | 433.33 → 447.92 | 17.42 → 2.92 | 1.22 → 147.08 | −299.34 → 586.74 | 1444.58 → 924.04 |
| SA | 433.33 → 448.58 | 17.42 → 2.42 | 1.22 → 140.06 | −299.34 → 673.97 | 1444.58 → 956.78 |

In this grid, both methods improved objective in all 12 battery cases; there are no constraint violations in all 72 new runs. Without batteries, metrics match base; an empty plan remains possible. This does not guarantee improvement on other inputs. The penalty is an illustrative objective component, so higher objective accompanies lower operating profit and does not prove that van operations pay off.

At exact QA-10 settings (SA260) after the fix: SA 130.7953 km, 47 transferred scooters, 451/488 served, 5 energy and 32 no-scooter refusals, objective 317.0287, operating profit 893.2566, violations 0. Before: 0 km, 433/488, 31/24 refusals, objective −1588.5167, profit 1511.4833. empty_blocked worsened: fewer energy refusals do not imply improvement in every metric.

Avoided refusals are approximated as `energy_penalty × Δrisk`, where `risk=max(0, forecast−usable_with_incoming)` only when depleted scooters or unreplaced maintenance deficit exist; utility decreases with donor service loss. Collection for charging does not receive this bonus itself. Forecast deliveries are treated as available without fully calculating all subsequent trips; long-term charging value is not fully evaluated yet. Vans may idle because of low demand, high cost, insufficient time or decoder limits; the interface explicitly explains missing assignments. SA search from an empty plan was not added merely to create movement: the decoder rejects each unprofitable job, and reordering without a feasible first step does not change the result (D-21).

Regressions: `tests/test_operations_energy_value.py` — 7 passed, including actual refusal prevention and final objective improvement in a small scenario, fractional demand, donor loss, no collection bonus and batteries off. The full benchmark was not rerun during OPT-02; the 216/900 corpora were later updated in BENCH-07 (above). Detailed local diagnostic runs stay in ignored `.work/reports/`.

## Limitations

### Shared OPT-03 penalty (current model, D-22)

Following the user’s proposal, all unserved requests receive the same penalty, configurable in UI/API through `refusal_penalty` from 0 to 1000 (default 100). Van costs are retained. Delivery/relocation utility uses expected service gain multiplied by revenue plus penalty; donor demand loss is subtracted. Positive fractional demand creates a candidate even with rounded target 0 and without batteries. Different Python energy/empty coefficients add the OPT-02 risk adjustment. Collection itself receives no served-request bonus. Empty plans are allowed, especially at penalty 0.

Metric components `energy_penalty` and `empty_penalty` are penalty amounts; `service_penalty` is their sum. Maintenance enters the energy part and is subtracted from ordinary emptiness, so equal rates make the total penalty exactly `refusal_penalty × unserved`. Operating profit is still shown separately. Do not compare earlier versions’ objectives directly with the new formula.

The OPT-02 diagnostic grid was repeated with shared penalty 100: the same 24 environments, three methods each (72 runs), SA60. Mean none/greedy/SA service without batteries: 437.75 / 465.33 / 465.08; with batteries: 431.50 / 464.00 / 464.08. Mean greedy/SA distance without batteries: 159.05 / 141.28 km; with batteries: 316.13 / 275.33 km. No constraint violations. Compared with v0.1.4 trajectories reevaluated using the same “profit − 100×unserved − return” formula, greedy and SA objectives improved in all 24 environments. This is a limited check, not final BENCH-07, an independent week or a guarantee of improvement at other settings.

At QA-10 settings with SA260: none 433/488, 0 km, objective −3988.5167; greedy 466/488, 258.9241 km, objective −2026.3634; SA 464/488, 205.9495 km, objective −1981.4379. SA profit 534.0009, energy/empty refusals 7/17; transfer cost is not disabled. This demonstrates a service/cost tradeoff rather than promising maximum service or financial viability. The final dispatcher corpus after model fixation appears in BENCH-07 above; QA-10 remains a separate check of user settings.

Independent checks (reports kept locally, not in Git) reviewed integrated commit 089f061 and 126 backend tests: no new High/Medium blockers were found. Four Low findings entered REL-02/UX-02: waking at the soft return window boundary, separate unreachability index spaces, early quantity recheck before service, and closure controls at the timeline end. These four Low issues are now fixed (REL-02/UX-02): UI/API defaults agree, and explicit return preferences persist. A repeat check on bf76cf6/b0d5cd7 confirmed S10 and found two Medium issues (waking blocked cargo when deficit changes and departing toward an already unreachable recipient); REL-03 (abba5ad) fixed them, with all five reproductions becoming ordinary passing tests. The experimental multistop check was interrupted by provider quota and is not considered complete.

- No morning slot task completes in any of the 15 scenarios (see above); optimality is unproven, with one SA seed (42) and three environment seeds.
- Planning uses a base distance matrix between neighborhood points; execution uses the exact graph. A van interrupted at an intermediate node is assigned to the nearest neighborhood.
- A loaded single-stop van chooses a reachable deficit neighborhood when one exists; otherwise it waits. Rechecking after demand/reservation changes was fixed in REL-03. Optional multistop (default False, Python only) after REL-04 executes reachable remaining stops while respecting capacity and pickup/dropoff dependencies; unreachable ones wait for reopening. Historical StageB is unfinished; the limited version recheck is described above.
- `maintenance_blocked` is an attribution proxy, not causality; a refusal penalty in a neighborhood without a collected scooter is determined only by its neighborhood counter.
- Initial stock uses only the June 10 07:00 snapshot, also reused for other start dates; profiles cover weekdays only; the graph is flat (2D); traffic and edge sensitivity are synthetic; open data has no scooter IDs; wear and rates are working assumptions; 100% charge in a degraded battery provides less than 50 km.
