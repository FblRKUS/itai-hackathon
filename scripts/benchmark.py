"""Run a local reproducible benchmark, distinct from any official class benchmark."""

import csv
from dataclasses import replace
import json
from pathlib import Path
import statistics
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.api import load_bundle, scenario_for
from backend.engine import Config, simulate


def main():
    bundle = load_bundle()
    output = ROOT / "data/processed/benchmark"
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for fraction in [1.0, 0.5, 0.25]:
        for date in bundle["dates"]:
            scenario = scenario_for(bundle, date)
            for seed in [7, 42, 101]:
                for method in ["none", "greedy", "sa"]:
                    config = Config(method=method, fleet_fraction=fraction, seed=seed)
                    started = perf_counter()
                    result = simulate(scenario, config)
                    rows.append({"date": date, "initial_stock_fraction": fraction, "seed": seed,
                                 "method": method, **result["metrics"],
                                 "runtime_ms": round((perf_counter() - started) * 1000, 3)})
            print(f"Completed {date}, initial stock {fraction:.0%}", flush=True)
    with (output / "runs.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    summary = []
    for fraction in [1.0, 0.5, 0.25]:
        for method in ["none", "greedy", "sa"]:
            selected = [row for row in rows if row["initial_stock_fraction"] == fraction and row["method"] == method]
            metrics = {key: {"mean": round(statistics.mean(r[key] for r in selected), 4),
                             "stddev": round(statistics.pstdev(r[key] for r in selected), 4)}
                       for key in ["served", "unserved", "service_rate", "distance_km", "relocated", "runtime_ms"]}
            summary.append({"initial_stock_fraction": fraction, "method": method, "runs": len(selected), "metrics": metrics})
    report = {"seeds": [7, 42, 101], "dates": bundle["dates"], "training_dates": bundle["manifest"]["training_dates"],
              "run_count": len(rows), "iterations_per_decision": 300, "vehicle_capacity": 20,
              "van_speed_kmh": 20, "summary": summary,
              "notes": ["Local benchmark, not an official shared class benchmark", "Stock fractions below 100% are explicitly modeled stress scenarios", "Demand replay and boundary inflows are the same across policies", "Stddev combines different dates and seeds; it is not a confidence interval", "Runtime depends on hardware and current load"]}
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
