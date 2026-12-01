import gzip
import json
from pathlib import Path

import pytest

from backend.engine import Config, simulate
from backend.api import scenario_for


@pytest.fixture(scope="module")
def bundle():
    with gzip.open(Path(__file__).resolve().parents[1] / "data/processed/experiment/bundle.json.gz", "rt") as stream:
        return json.load(stream)


def test_training_and_evaluation_dates_do_not_overlap(bundle):
    manifest = bundle["manifest"]
    assert set(manifest["training_dates"]).isdisjoint(bundle["dates"])
    assert max(manifest["training_dates"]) < min(bundle["dates"])


def test_all_scenarios_have_observed_morning_stock_and_consistent_dimensions(bundle):
    n = len(bundle["zones"])
    assert n == 87
    for date in bundle["dates"]:
        scenario = bundle["scenarios"][date]
        assert scenario["snapshot_time"] == [f"{date}T07:00:00-05:00"]
        assert len(scenario["initial"]) == n
        assert sum(scenario["initial"]) > 0
        assert len({trip[0] for trip in scenario["trips"]}) == len(scenario["trips"])
        assert all(trip[2] > trip[1] >= 0 and trip[1] < 900 for trip in scenario["trips"])
        assert all(value >= 0 for row in scenario["targets"] for value in row)
    assert len(bundle["distances"]) == n
    assert all(len(row) == n and all(x >= 0 for x in row) for row in bundle["distances"])


def test_routes_connect_actual_service_points(bundle):
    for a, b in [(0, 20), (20, 0), (3, 50), (50, 3)]:
        path = bundle["paths"][f"{a}:{b}"]
        start = bundle["zones"][a]["properties"]["service_point"]
        finish = bundle["zones"][b]["properties"]["service_point"]
        assert max(abs(x - y) for x, y in zip(path[0], start)) < 0.00002
        assert max(abs(x - y) for x, y in zip(path[-1], finish)) < 0.00002


def test_real_day_conserves_stock_for_all_policies(bundle):
    scenario = scenario_for(bundle, bundle["dates"][0])
    totals = []
    for method in ["none", "greedy", "sa"]:
        result = simulate(scenario, Config(method=method, iterations=20))
        totals.append(result["metrics"]["requests"])
        for frame in result["frames"]:
            assert sum(frame["stock"]) + frame["truck_load"] + frame["in_transit"] == sum(scenario.initial) + frame["boundary_in"] - frame["boundary_out"]
    assert len(set(totals)) == 1
