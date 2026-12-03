# Local benchmark

This is our reproducible benchmark, not the hackathon's mandatory shared benchmark. Coordination with other teams remains BENCH-01.

Run: `make benchmark`. [Raw results](../../data/processed/benchmark/runs.csv) and the [summary](../../data/processed/benchmark/summary.json) are included in Git. There are 189 runs: 7 evaluation days × 3 initial fleet fractions × 3 seeds (7, 42, 101) × 3 methods. All use identical events and inventories, capacity 20, speed 20 km/h, and 300 SA iterations. Training uses the previous week; details are in the [model](experiment.md).

Averages are over days and seeds; service rate is the mean of daily fractions. Runtime depends on the machine and load. Standard deviations in JSON combine days and seeds; they are not confidence intervals. Repeating seeds for deterministic none/greedy adds no independent observations.

| Initial fleet | Method | Served, % | Refusals/day | Van, km/day | Computation, ms |
| --- | --- | ---: | ---: | ---: | ---: |
| 100% | none | 99.08 | 20.4 | 0 | 4.7 |
| 100% | greedy | 99.84 | 3.6 | 86.0 | 5.8 |
| 100% | SA | 99.85 | 3.2 | 83.5 | 65.2 |
| 50% | none | 98.80 | 26.3 | 0 | 4.7 |
| 50% | greedy | 99.62 | 7.6 | 146.6 | 6.1 |
| 50% | SA | 99.61 | 7.7 | 140.4 | 86.4 |
| 25% | none | 97.63 | 52.9 | 0 | 4.4 |
| 25% | greedy | 98.67 | 29.6 | 182.3 | 7.1 |
| 25% | SA | 98.81 | 26.2 | 172.9 | 86.2 |

In the model, both policies reduce refusals relative to none at the cost of mileage. On average, SA reduces mileage relative to greedy, but takes more computation and does not always serve more requests: at 50% fleet, refusals are slightly higher. Methods may coincide on individual days.

50% and 25% are artificial stress scenarios. The high baseline reflects observed fulfilled demand and access to every scooter within a neighborhood; this limits transfer to a real city. Useful next checks: another season/week, several vans, sensitivity to target inventories and objective weights, smaller zones and walking distance, and batteries. Agree on the shared benchmark format first.
