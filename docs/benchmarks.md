# Benchmarks

Two separate protocols; their results are not mixed:

1. **Shared benchmark v2** (below): 1000 synthetic cases for all teams, scored by the unmodified evaluator. This is not Minneapolis telemetry.
2. **Web dispatcher benchmark** using Minneapolis 2024 data (model `backend/dispatch.py`; conclusions in [model.md](model.md)).

Shared v2 result: our greedy and SA complete 1000 of 1000 cases; mean distance is 77.7 km (greedy) and 59.9 km (SA); SA has lower distance in 975 cases, ties in 25, and is worse in 0. The heuristics do not prove optimality.

## Local experiment data (in Git)

| What | Where | Command |
| --- | --- | --- |
| Shared v2: solutions, evaluations, summary | `data/processed/shared-benchmark/results/` (`results.csv`, `summary.json`, `solutions.jsonl.gz`, `coordinator-replay.json`) | `make shared-benchmark`; quick version: `make shared-smoke` |
| Main dispatcher benchmark (216-run corpus) | `data/processed/dispatch-benchmark/` (`runs.json`, `summary.csv`, `summary.json`) | `make dispatch-benchmark` |
| Sensitivity (900 runs): seed, SA budget, speed, modeled rates | `data/processed/dispatch-sensitivity/` | `make dispatch-sensitivity` |
| Multistop trips (540 runs, mode disabled by default) | `data/processed/dispatch-multistop/` | `make dispatch-multistop` |
| Legacy replay (different model) | `data/processed/benchmark/`, described in [references/benchmark.md](references/benchmark.md) | `make benchmark` |
| Backend resource profiling | `data/processed/backend-profile/summary.json`, see [deployment.md](deployment.md) | `scripts/profile_backend.py` |

Dispatcher experiment limitations: economic rates are model assumptions without source justification; sensitivity uses the June 10–16 evaluation week without an independent transfer check; computation times were measured in a parallel pool and are not precise timing measurements; the independent repeat audit of multistop remains unfinished, so it is excluded from API/UI. Detailed run logs stay local and are not committed; current numbers are in the artifacts listed above.

### Final BENCH-07 rerun, December 2, 2026

Version `d78e861` was fixed after OPT-03/QA-11: the main dispatcher uses 87 neighborhoods, one depot, `multistop=False`, and a shared penalty of 100 for any refusal. All **216 main runs and 900 sensitivity runs** were completed, with 0 constraint violations (checks at 5-minute frames and at the end of the horizon, see [api.md](api.md)). Exact grids, identical method conditions, economic components, JSON/CSV/summary consistency and input/output SHA values were checked. Full parameters and environment: [main provenance](../data/processed/dispatch-benchmark/provenance.json), [sensitivity provenance](../data/processed/dispatch-sensitivity/provenance.json).

In task, greedy completes 35/60 and SA 39/60; morning completion is 0/15 for both. In forecast operations, SA improves service and objective over none in all 6 main pairs but reduces profit. Fleet SA has a worse objective than none in 4/6 pairs. In sensitivity, SA budgets 50/200/800 yield 36/35/33 completions out of 48: more budget does not guarantee a better result under sequential replanning. Tables, qualifications and service costs are in [model.md](model.md#benchmark).

These artifacts replace the earlier pre-OPT-02/03 results for 216/900; history remains in Git. Raw objectives using different formulas are not mixed. Optional multistop 540 and its sample trace **were not rerun**; they remain historical and disabled in API/UI. Shared v2 was also fully rerun on the same clean version: **1000 cases × 5 methods = 5000 solutions**, all valid; reevaluation with the original evaluator confirms stored metrics with no differences. Quality in all 5000 rows matches the previous run; runtime was measured again. [Shared v2 provenance](../data/processed/shared-benchmark/results/provenance.json), [saved solution verification](../data/processed/shared-benchmark/results/coordinator-replay.json). BENCH-07 is complete; these corpora use different models and are not combined into one quality sample.

QA-09 establishes reproducibility of the archived multistop trace without replacing its provenance: [bundle-compatibility.json](../data/processed/dispatch-multistop/bundle-compatibility.json) records both gzip SHA values and equality of all 10 original JSON fields. The only addition in the current bundle is road_names. `python scripts/replay_multistop_trace.py` performs offline byte, model data and physics checks. The manifest can be prepared again with `python scripts/replay_multistop_trace.py --prepare-manifest /path/to/original/bundle.json.gz` if the original file with SHA `10e93423…` is available; normal replay does not need it. Runtime/test require neither the old working copy nor Git. QA-09 itself did not rerun the corpora. BENCH-07 updated 216/900; optional 540 and the archived trace are unchanged.

The repeat QA-06 check on `3929eea` includes existing regressions and 252 limited scenarios, not the final benchmark or completion of the previous broad StageB audit. The recommendation is to keep multistop Python-only pending the coordinator’s decision; current validator fixes do not prove planner improvement or optimality of morning remainders. This check does not cover future MODEL-02/GEO-05 integration.

## Shared benchmark v2 (BENCH-04)

Source: Egor’s archive `14856_benchmarks_v2.zip` (SHA-256 `7dd6c9f8…63d7d`) and `14855_uniform_rules_for_everyone.txt`
(`52026633…e1ef`); adopted after Munir’s request (t.me/c/3930028457/384, /385) and updates 14855–14858. There is no explicit
license; we do not invent one. Authorship and hashes: `vendor/shared_benchmark/NOTICE.md`,
`data/processed/shared-benchmark/manifest.json`. Data is synthetic. Version v1 (14801) was replaced and is unused.

## Repository contents

| Path | Contents |
|---|---|
| `vendor/shared_benchmark/` | `benchmark.py`, `README.md`, rules, `reference/*.json`: byte-for-byte copies of the source; `backend/shared_benchmark.py` refuses to run with a different hash |
| `data/processed/shared-benchmark/cases.jsonl.gz`, `manifest.json` | 1000 cases (compact JSON, gzip with mtime 0); original file and normalized line hashes, node/edge/van/event counts, deadline |
| `data/processed/shared-benchmark/results/` | `results.csv` (one row per case×method), `summary.json`, `solutions.jsonl.gz` (all solutions), `solutions/`, `cases/`, `metrics/` (representatives: 9 controls + one per difficulty×period) |
| `scripts/prepare_shared_benchmark.py` | Reads the archive using an allowlist (no `extractall`; verifies SHA for archive, rules and every case) |
| `scripts/run_shared_benchmark.py` | `run` (pool ≤4), `solve`, `evaluate`; accepts the default package, a file or a case directory |
| `backend/shared_benchmark.py`, `tests/test_shared_benchmark.py` | Adapter and 20 tests |

Reproduction: `python scripts/prepare_shared_benchmark.py <zip> <rules.txt>`; `python scripts/run_shared_benchmark.py run --smoke --out /tmp/itai-shared-benchmark-smoke`
(21 cases), or omit `--smoke` (1000, ~10.5 min on 4 processes). A full run refuses to start with uncommitted code.

## Comparison mode

The main table uses **complete solutions with explicit `edge_ids` at every stop** (empty list for a zero-length leg). Our router
builds the path: at each node it uses closures known at that time and the fastest path using the period’s exact minutes;
an edge already occupied when closed is finished, then the route is replanned. Future events are not avoided in advance. The
`check_explicit` gate (independent of the evaluator’s permissive schema) requires one route per van and `edge_ids` everywhere.
Quality is measured by the **unmodified** `evaluate`. `official_greedy_auto` (no `edge_ids`, evaluator router)
has a separate table and is not mixed with the main one. `official_greedy_adapted` uses the official greedy stop plan
routed by our router. A static run does not prove response to a live event (rules, item 3).

## Decoder and methods

The genotype is an ordered list of trips `(source, recipient, max quantity, preferred van)`. A trip
loads at the source and unloads at the recipient; loading uses only initial surplus, unloading only initial deficit
(reservations), so shared stocks do not conflict and van trajectories are independent. Each van starts at its own
node, capacity is 10, and the deadline is checked on every arrival. A greedy rule fills remaining deficit; the mode without
tokens is **greedy** itself (pair and van with the lowest km per scooter). **SA** starts from the greedy plan, using the same decoder and
objective. Operators: swap/relocate/replace/insert/delete a trip, change quantity or van; cooling uses `cool()` from
`backend.dispatch`; 150 steps × 10 proposals, seed 2026, a separate `random.Random` per case. Selection is lexicographic
(complete/unmet, then `distance_km`, then `makespan_minutes`); there is no official combined “km+minutes” score. From
`sa`, `greedy` and the empty candidate, the best passing `evaluate` is chosen by that key; invalid candidates enter
`notes` and are not compared (0 in this run). This is not the web simulator `backend/dispatch.py`: its model differs,
and metrics are not transferred.

Worse-solution acceptance uses scalar energy `unmet*1e7 + distance_km*1e3 + makespan`. This is a heuristic measure for an SA step, not the official score or a strict encoding of lexicographic order for arbitrary fractional changes. The best saved result and final selection are compared directly using `(unmet,distance,makespan)`.

## Final full run result (BENCH-07, clean `d78e861`)

Command: `python scripts/run_shared_benchmark.py run --workers 2`, other defaults: seed 2026, 150 SA steps × 10 proposals. All **5000 solutions** (1000 cases × 5 methods) are valid, invalid 0. Our greedy and SA, official_greedy_adapted and official_greedy_auto complete 1000/1000; none completes 1/1000 (only `edge_balanced`). The main 4000 solutions are none/greedy/SA/official_greedy_adapted with explicit paths; official_greedy_auto uses the evaluator’s router and is considered separately.

| Method | easy km / min | medium km / min | hard km / min | overall km / min (mean) | solution time, ms (mean) |
|---|---|---|---|---|---|
| greedy (ours) | 16.7 / 28.0 | 57.5 / 67.8 | 161.2 / 133.8 | 77.7 / 75.8 | 6.5 |
| SA (ours) | 11.9 / 19.5 | 41.4 / 46.4 | 128.3 / 93.3 | 59.9 / 52.6 | 2556.4 |
| official_greedy_adapted | 18.4 / 25.0 | 71.8 / 61.8 | 216.5 / 112.1 | 101.3 / 65.7 | 10.4 |

SA versus greedy (both complete): lower distance in 975, tied in 25, worse in 0; earlier completion in 872, tied in 25,
worse in 103. SA versus official_greedy_adapted: lower distance in 990 / tied in 10 / worse in 0; better makespan in 837 / worse in 153.
SA does not guarantee a makespan improvement: distance is the primary criterion and time is secondary. `lb_distance_km`
(a lower bound on loaded distance) is displayed alongside; it holds in all 1000 cases and is not the optimum, with a large gap.

For example, in `hard_evening_s41`, SA travels 148.06 km instead of greedy’s 157.32 but finishes in 177.97 min instead of 109.42. A lower mean makespan does not mean improvement in every case. Control `edge_closure_detour`: makespan 8, distance 4.9, deficit 0 (without the closure: 4 min / 3.5 km).

After the full run, all 1000 inputs were compared with the original ZIP by JSON values and source/normalized SHA; all 5000 saved solutions were reevaluated using evaluator bytes from the original archive (matching vendor). Explicit edge_ids were checked at 107 170 stops in the 4000 main solutions. Statuses, complete, distance, makespan, working time, deficit, coverage and reroutes matched CSV with no differences; the summary was recalculated, 21 representative inputs and 63 solutions/evaluations were consistent, with no extra files. Machine-readable result: `results/coordinator-replay.json`. Replay did not rerun the planners and does not replace an independent code audit. During integration, the coordinator separately checked code/input/all output SHA values, uniqueness of 5000 rows, and the replay’s association with the current CSV/solution archive.

Quality and the solution archive reproduce byte-for-byte relative to the previous run: no differences in the 5000 rows except runtime fields; solutions.jsonl.gz has the same SHA. Mean SA solve_ms is now 2556.4 versus 2486.8 previously; greedy 6.51 versus 6.45. Current times were measured in a pool of 2 processes alongside another experiment; the earlier run used 4 processes. This is not an isolated performance measurement or site latency. Full environment, commands and SHA values are in `results/provenance.json`.

## Limitations

- Trips use “one pickup → one dropoff”: combined trips with multiple sources/recipients are not built, leaving room for improvement.
- The lower bound is weak; optimality is not claimed. Runtime depends on the machine and is separate from quality.
- Results concern a synthetic dataset, not operator observations or Minneapolis profit.
- `official_greedy_auto` and `_adapted` differ in router; their distances differ in 33 of 1000 cases (mean 0.02 km, maximum 4.41 km); `auto` is excluded from the main table.
