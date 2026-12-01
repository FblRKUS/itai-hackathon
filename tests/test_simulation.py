from dataclasses import replace

import pytest

from backend.engine import Config, Scenario, Trip, simulate
from backend.planners import decode, optimize


def fixture(initial=(2, 0), trips=(), targets=None):
    n = len(initial)
    distances = [[0.0 if i == j else 1.0 for j in range(n)] for i in range(n)]
    return Scenario(list(initial), list(trips), targets or [[0] * n for _ in range(24)], distances, depot=0, horizon=180)


def test_returns_are_unavailable_until_trip_finishes():
    scenario = fixture(trips=[Trip("a", 0, 10, 0, 1), Trip("b", 1, 10, 1, 0), Trip("c", 10, 20, 1, 0)])
    result = simulate(scenario, Config(method="none"))
    assert result["metrics"]["served"] == 2
    assert result["metrics"]["unserved"] == 1
    assert result["frames"][-1]["stock"] == [2, 0]


def test_every_frame_conserves_scooters_and_has_nonnegative_stock():
    scenario = fixture(trips=[Trip(str(i), i * 2, i * 2 + 11, i % 2, 1 - i % 2) for i in range(30)])
    for method in ["none", "greedy", "sa"]:
        result = simulate(scenario, Config(method=method, iterations=20))
        for frame in result["frames"]:
            assert min(frame["stock"]) >= 0
            assert sum(frame["stock"]) + frame["in_transit"] + frame["truck_load"] == 2


def test_external_flows_have_an_explicit_boundary_ledger():
    scenario = fixture(initial=(1, 0), trips=[Trip("out", 0, 10, 0, None), Trip("in", 5, 15, None, 1)])
    result = simulate(scenario, Config(method="none"))
    assert result["metrics"]["boundary_in"] == result["metrics"]["boundary_out"] == 1
    for frame in result["frames"]:
        assert sum(frame["stock"]) + frame["in_transit"] + frame["truck_load"] == 1 + frame["boundary_in"] - frame["boundary_out"]


def test_capacity_and_travel_time_are_enforced():
    targets = [[0, 4] for _ in range(24)]
    scenario = fixture(initial=(4, 0), trips=[Trip("early", 0, 10, 1, 0), Trip("later", 10, 20, 1, 0)], targets=targets)
    config = Config(method="greedy", capacity=1, speed_kmh=20, handling_minutes=1, decision_interval=30)
    result = simulate(scenario, config)
    assert result["metrics"]["unserved"] >= 1
    assert all(frame["truck_load"] <= 1 for frame in result["frames"])
    assert next(m for m in result["moves"] if m["distance_km"] > 0)["arrival"] >= 3
    assert result["metrics"]["distance_km"] > 0


def test_same_seed_same_result_and_input_unchanged():
    scenario = fixture(initial=(10, 0), targets=[[0, 10] for _ in range(24)])
    config = Config(method="sa", iterations=30, seed=7)
    assert simulate(scenario, config) == simulate(scenario, config)
    assert scenario.initial == [10, 0]


def test_annealing_keeps_the_best_plan_including_initial_greedy_solution():
    distances = [[0, 2, 1], [2, 0, 4], [1, 4, 0]]
    jobs = [(0, 1), (0, 2)]
    initial_plan, initial_score = decode(jobs, [10, 0, 0], [0, 5, 5], distances, 0, Config())
    plan, score = optimize(jobs, [10, 0, 0], [0, 5, 5], distances, 0, Config(iterations=80))
    assert score >= initial_score
    assert sum(q for _, _, q in plan) <= 10


@pytest.mark.parametrize("initial,trips", [([-1, 0], []), ([1, 0], [Trip("bad", 10, 0, 0, 1)]), ([1, 0], [Trip("bad", 0, 1, 9, 0)])])
def test_rejects_invalid_scenarios(initial, trips):
    with pytest.raises(ValueError):
        simulate(fixture(initial=initial, trips=trips), Config())


def test_trips_finishing_after_horizon_stay_in_transit():
    result = simulate(fixture(initial=(1, 0), trips=[Trip("long", 179, 250, 0, 1)]), Config(method="none"))
    assert result["frames"][-1]["in_transit"] == 1


def test_empty_jobs_and_unreachable_roads_cannot_create_movements():
    scenario = fixture(initial=(3, 0), targets=[[0, 3] for _ in range(24)])
    scenario = replace(scenario, distances=[[0, None], [None, 0]])
    assert simulate(scenario, Config(method="sa", iterations=10))["moves"] == []
