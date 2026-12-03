# Synthetic full charging cycle demo (DEMO-03)

**This is a synthetic deterministic stress scenario, not observed Minneapolis behavior or a historical none/greedy/SA comparison.** The small historical fleet with a 50 km range rarely charges (see [model.md](../model.md)); to show the cycle, the demo deliberately creates conditions that require it. Demo results cannot be transferred to real fleet economics.

Artifacts: `scripts/charging_demo.py`, `data/processed/charging-demo/demo.json` (standard export, no new API schema), tests in `tests/test_dispatch_benchmarks.py` (`test_charging_demo_*`). Uses unchanged `World`/`run_dispatch`.

```
/Users/fblrkus/orca/workspaces/itai-hackathon/telescopefish/.venv/bin/python scripts/charging_demo.py      # recreates demo.json, prints metrics and 8 checks
```

## Scenario

Two zones: 0 is the depot, 1 is demand, 6 km apart on the graph. Six scooters stand in zone 1 with SOC 0 (health 1.0). Depot: 2 charging places, 60 minutes from 0 to 100% (`charge_minutes=60`). Horizon 600 min, three vans with capacity 10, return to depot disabled. Requests: at minute 5 (3 km), the zone has only depleted scooters, causing an energy refusal; at minutes 400 and 420 (5 km, within the same zone), already charged scooters are rented.

Final rerun on 3143321 (backend SHA-256 d6a309e998a8351b): physical cycle and metrics unchanged; all eight checks and single_cycle_supported are true. The fa3c948 checks account for the single-cycle boundary and reject unsupported results.

**Documented artificial condition (a deliberate demonstration, separate from defaults and the historical benchmark):** the planner collects depleted scooters only when unit value exceeds trip cost; at the default (`unit_value` = 6), it declines (`collected = 0`, same result as `none`; this variant is exported as `greedy_default_unit_value`). The demo sets `unit_value = 60`. This is not an attempt to fit a result: a different outcome falsifies nothing, and the condition is explicit.

## Cycle timeline (greedy, `demo.json`)

| min | Event |
| --- | --- |
| 5 | request in a zone with depleted scooters — `energy_blocked`, penalty 100 |
| 0–38.5 | van 0 drives to zone 1, loads 6 scooters, takes them to the depot; unloading ends at 41.0 |
| 41–101 | 2 scooters charge, 4 wait in the queue (`queued = 4`) |
| 101 / 161 / 221 | batches of 2 scooters finish charging, reaching 100% charge |
| 102.5 / 162.5 / 222.5 | vans 0 / 1 / 2 each pick up 2 charged scooters (`depot_releases`, SOC = 1) and take them to zone 1; deployment at 120.5 / 180.5 / 240.5 |
| 400, 420 | two 5 km requests are served by deployed scooters; their SOC drops to ≈0.90 |

Greedy metrics: 6 collected, 6 charged, 6 deployed, 2 of 3 served, 1 `energy_blocked`, mileage 30 km, `operating_profit` −107.6, objective −275.9. None metrics: 0 served, 3 refusals, objective −300. The +24 difference favoring greedy arises **only** because the demo is constructed so that preventing two of three refusals, with a penalty of 100 each (200), outweighs van and charging costs; this is a property of the construction, not proof that collection is beneficial. Requests and penalty are set to make the cycle visible, not to prove profitability.

## What is checked (`verify`, in tests and at runtime)

The verifier is designed for **exactly one cycle of this demo** (each of 6 scooters: one collection, one charge, one deployment); it is not a general audit of an arbitrary world. It returns 8 checks plus `single_cycle_supported`.

1. **Fleet conservation:** in every frame, scooters in zones + in transit + at depot = 6; 0 violations.
2. **Queue when places are occupied:** 2 charge simultaneously, up to 4 queue.
3. **No instant energy:** each scooter charges for ≥ 60 min (start inferred from the model duration rule ∝ deficit, 41.0 → 101.0) and starts no earlier than the first collection batch reaches the depot; mean fleet SOC over the interval increases no faster than `places/charge_minutes` per minute (frames).
4. **Release only after charging:** all 6 releases have SOC = 1.0 and occur no earlier than that scooter's charging completion.
5. **Charging cost equals added energy:** 6 × 1.0.
6. **Next rental:** deployed scooters consume `km / (50 × health)` SOC; final SOC agrees with mileage.
7. **Rentals after deployment:** both rentals occur after their scooters were deployed.
8. **`single_cycle_supported`:** exactly one `charge_complete` event and one deployment per scooter, `cycles == 1`, frames and collection arrival at the depot exist, 6 scooters.

**Fail closed.** If the result does not have this structure (missing charging event, collection arrival, frames or a frame field, duplicate or missing deployment, a second charging cycle, missing metric, or the planner legitimately declining at default `unit_value`), all checks return `False`, rather than an exception or “success” from an overwritten cycle. Previously, a missing charging event caused `TypeError`, and second-cycle records overwrote first-cycle records in dictionaries keyed by `id`. The verifier deliberately **does not support** multiple charging cycles: this is a documented boundary, not a validated case.

Tests corrupt the result (replace a frame, release SOC, cost, mean SOC jump, early charging completion, late deployment) and require the relevant check to become `False`; separately, 8 structural mutations (no charging event, no collection, no frames, frame without `depot`, duplicate deployment, second cycle, no deployment, no metric) require `verify` to return all `False` without exceptions. The authentic cycle and default planner refusal are checked separately.

## Limitations

- Synthetic data: a 4-node graph, manually set SOC and demand; unrelated to Minneapolis.
- The engine does not log charging start; it is inferred as `completion − 60·(1 − SOC₀)` and checked against frames and charging-place counters.
- The demo does not change `backend/` or introduce an API schema; UI integration (animation) is a separate task.
- The cycle is shown for greedy; SA was not run on this demo, and optimality is not proven.
