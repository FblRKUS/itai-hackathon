"""Tests for GEO-05 isolated multi-depot experiment."""

import gzip
import json
from pathlib import Path

from backend.dispatch import DispatchConfig, World, make_world, run_dispatch
from scripts.geo05_depots import run_multi_depot, select_model_depots

ROOT = Path(__file__).resolve().parents[1]


def _load_bundle():
    with gzip.open(ROOT / 'data/processed/dispatch/bundle.json.gz', 'rt') as f:
        return json.load(f)


def test_one_depot_parity_task_and_operations():
    bundle = _load_bundle()
    for mode, period, battery, days in [
        ('task', 'daytime', False, 1),
        ('operations', 'morning', True, 1),
    ]:
        world = make_world(bundle, '2024-06-10', mode=mode, period=period, fleet_size=175,
                           days=days, environment_seed=2026, battery=battery)
        cfg = DispatchConfig(mode=mode, method='sa', battery=battery, iterations=40,
                             seed=42, environment_seed=2026)
        base = run_dispatch(world, cfg)
        multi = run_multi_depot(
            world, cfg,
            depots=(bundle['depot'],),
            charging_places_per_depot=(cfg.charging_places,),
            reserves_per_depot=(world.depot_stock,),
            van_start_depots=(bundle['depot'],) * cfg.vehicles,
        )
        assert multi['metrics'] == base['metrics']
        assert multi['final_scooters'] == base['final_scooters']
        assert multi['moves'] == base['moves']


def test_two_depot_conservation_queues_and_100pct_release():
    bundle = _load_bundle()
    world = make_world(bundle, '2024-06-10', mode='operations', period='morning', fleet_size=175,
                       days=2, environment_seed=2026, battery=True)
    cfg = DispatchConfig(mode='operations', method='sa', battery=True, iterations=40,
                         seed=42, environment_seed=2026)
    res = run_multi_depot(
        world, cfg,
        depots=(79, 86),
        charging_places_per_depot=(10, 10),
        reserves_per_depot=(8, 7),
        van_start_depots=(79, 79, 86),
    )
    assert res['metrics']['constraint_violations'] == 0
    assert res['metrics']['initial_scooters'] == 175
    # Vans start empty at t=0
    assert all(t['load'] == 0 for t in res['frames'][0]['trucks'])
    # Only 100% SOC released from depots
    assert all(rel['soc'] == 1.0 for rel in res['depot_releases'])
    for d, dm in res['depot_metrics'].items():
        assert dm['non_full_releases'] == 0
        assert dm['max_charging'] <= dm['charging_places']
    # Fleet conservation at horizon
    final_depot_total = sum(
        dm['final_ready'] + dm['final_charging'] + dm['final_queued']
        for dm in res['depot_metrics'].values()
    )
    last_frame = res['frames'][-1]
    assert sum(last_frame['stock']) + last_frame['in_transit'] + final_depot_total == 175


def test_separate_depot_queues_and_capacities_on_synthetic_graph():
    # 4 zones: zone 0 (depot A, cap 1), zone 1 (near A), zone 2 (near B), zone 3 (depot B, cap 1)
    graph = {
        'nodes': [[0.0, 0.0], [1.0, 0.0], [6.0, 0.0], [7.0, 0.0]],
        'edges': [
            [0, 1, 1.0, [[0.0, 0.0], [1.0, 0.0]], 1, 1.0],
            [1, 0, 1.0, [[1.0, 0.0], [0.0, 0.0]], 1, 1.0],
            [1, 2, 5.0, [[1.0, 0.0], [6.0, 0.0]], 2, 1.0],
            [2, 1, 5.0, [[6.0, 0.0], [1.0, 0.0]], 2, 1.0],
            [2, 3, 1.0, [[6.0, 0.0], [7.0, 0.0]], 3, 1.0],
            [3, 2, 1.0, [[7.0, 0.0], [6.0, 0.0]], 3, 1.0],
        ],
    }
    dist = [
        [0.0, 1.0, 6.0, 7.0],
        [1.0, 0.0, 5.0, 6.0],
        [6.0, 5.0, 0.0, 1.0],
        [7.0, 6.0, 1.0, 0.0],
    ]
    # 2 low-SOC scooters in zone 1 and 2 in zone 2; high demand triggers collect->charge->deploy at both depots
    world = World(
        graph=graph,
        zone_nodes=[0, 1, 2, 3],
        distances=dist,
        initial=[0, 2, 2, 0],
        target_schedule=[(0, [0, 3, 3, 0])],
        forecast_schedule=[(0, [0.0, 3.0, 3.0, 0.0])],
        horizon=450.0,
        depot=0,
        depot_stock=0,
        requests=[],
    )
    cfg = DispatchConfig(
        mode='operations', method='greedy', vehicles=2, capacity=10, speed_kmh=30,
        battery=True, soc_min=0.05, soc_max=0.05, charging_places=2, charge_minutes=120.0,
        van_cost_multiplier=0.5, environment_seed=99,
    )
    res = run_multi_depot(
        world, cfg,
        depots=(0, 3),
        charging_places_per_depot=(1, 1),
        reserves_per_depot=(0, 0),
        van_start_depots=(0, 3),
    )
    assert res['metrics']['constraint_violations'] == 0
    for d in (0, 3):
        dm = res['depot_metrics'][d]
        assert dm['collected'] == 2
        assert dm['max_charging'] == 1
        assert dm['max_queue'] >= 1
        assert dm['queue_entries'] == 2
        assert dm['mean_wait_minutes'] > 0
        assert dm['charged'] >= 1
        assert dm['deployed'] >= 1
        assert dm['non_full_releases'] == 0
    assert {rel['depot'] for rel in res['depot_releases']} == {0, 3}
    assert all(rel['soc'] == 1.0 for rel in res['depot_releases'])


def test_select_model_depots_training_only():
    bundle = _load_bundle()
    sel = select_model_depots(bundle)
    assert sel['one_depot']['depot']['zone'] == 79
    assert sel['one_depot']['depot']['name'] == 'North Loop'
    assert [d['zone'] for d in sel['two_depots']['depots']] == [79, 86]
    assert [d['name'] for d in sel['two_depots']['depots']] == ['North Loop', 'East Phillips']
    assert sel['two_depots']['weighted_round_trip_km'] < sel['one_depot']['weighted_round_trip_km']
