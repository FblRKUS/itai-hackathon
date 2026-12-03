from dataclasses import replace

import pytest

from backend.dispatch import DispatchConfig, World, run_dispatch


def world(initial=(4, 0), targets=(0, 4), horizon=120, requests=()):
    return World(graph={'nodes': [[-93, 45], [-92.99, 45]],
                        'edges': [[0, 1, 1, [[-93, 45], [-92.99, 45]], 'a', .5],
                                  [1, 0, 1, [[-92.99, 45], [-93, 45]], 'a', .5]]},
                 zone_nodes=[0, 1], distances=[[0, 1], [1, 0]], initial=list(initial),
                 target_schedule=[(0, list(targets))], depot=0, horizon=horizon,
                 requests=list(requests))


def test_three_vans_share_stock_without_duplicate_pickups():
    result = run_dispatch(world(), DispatchConfig(method='greedy', vehicles=3, capacity=2))
    assert result['metrics']['completed']
    assert result['metrics']['remaining_imbalance'] == 0
    assert result['metrics']['makespan_minutes'] > 0
    assert len(result['route_sheets']) == 3
    assert sum(r['delivered'] for r in result['route_sheets']) == 4
    assert all(max(t['load'] for f in result['frames'] for t in f['trucks']) <= 2 for _ in [0])
    assert result['frames'][-1]['stock'] == [0, 4]
    assert result['metrics']['constraint_violations'] == 0


def test_customer_trace_contains_only_served_rides_including_unfinished_and_local():
    w = world(initial=(1, 0), targets=(1, 0), horizon=10, requests=[
        ['served', 1, 2, 0, 0, .5], ['refused', 2, 2, 0, 1, .5], ['unfinished', 5, 8, 0, 1, 1],
    ])
    result = run_dispatch(w, DispatchConfig(mode='operations', method='none', frame_interval=1))
    trips = result['customer_trips']
    assert [r['id'] for r in trips] == ['served', 'unfinished']
    assert trips[0] == dict(id='served', scooter_id='s000', departure=1, arrival=3,
                           origin=0, destination=0, distance_km=.5)
    assert trips[1]['arrival'] == 13  # actual scheduled arrival, not clipped to the horizon
    assert len(trips) == result['metrics']['served'] == 2
    for frame in result['frames']:
        assert sum(r['departure'] <= frame['minute'] < r['arrival'] for r in trips) == frame['in_rides']
    assert result['metrics']['constraint_violations'] == 0


def test_customer_trace_is_empty_without_requests_and_on_energy_refusal():
    assert run_dispatch(world(), DispatchConfig(method='none'))['customer_trips'] == []
    w = world(requests=[['flat', 1, 5, 0, 1, 1]])
    result = run_dispatch(w, DispatchConfig(mode='operations', method='none', battery=True, soc_min=0, soc_max=0))
    assert result['metrics']['energy_blocked'] == 1
    assert result['customer_trips'] == []


def test_unfinished_is_not_reported_as_completed_makespan():
    result = run_dispatch(world(horizon=1), DispatchConfig(method='greedy'))
    assert not result['metrics']['completed']
    assert result['metrics']['makespan_minutes'] is None
    assert result['metrics']['remaining_imbalance'] == 4


def test_battery_charge_cycle_and_finite_depot_stock():
    w = world(initial=(1, 0), targets=(0, 1), horizon=120,
              requests=[['rent', 60, 5, 1, 0, 1]])
    c = DispatchConfig(mode='operations', method='greedy', battery=True, vehicles=3,
                       soc_min=0, soc_max=0, charge_minutes=10, charging_places=1,
                       unit_value=100)   # one deployed unit must outweigh the van cost and terminal-return delta
    result = run_dispatch(w, c)
    assert result['metrics']['charged'] >= 1
    assert result['metrics']['served'] == 1
    assert all(row['soc'] == 1 for row in result['depot_releases'])
    assert len({s['id'] for s in result['final_scooters']}) == 1
    assert result['metrics']['initial_scooters'] == 1


def test_state_continues_across_midnight_and_next_morning():
    w = world(initial=(1, 0), targets=(1, 0), horizon=1500,
              requests=[['one', 5, 5, 0, 0, 10], ['two', 1450, 5, 0, 0, 10]])
    config = DispatchConfig(mode='operations', method='none', battery=True,
                            soc_min=.8, soc_max=.8, health_min=1)
    result = run_dispatch(w, config)
    assert result['metrics']['served'] == 2
    assert result['final_scooters'][0]['soc'] == pytest.approx(.4)
    assert next(f for f in result['frames'] if f['minute'] == 1440)['mean_soc'] == pytest.approx(.6)


def test_waiting_without_requests_has_no_energy_penalty():
    result = run_dispatch(world(initial=(1, 0), targets=(1, 0)),
                          DispatchConfig(mode='operations', method='none', battery=True, soc_min=0, soc_max=0))
    assert result['metrics']['energy_blocked'] == 0
    assert result['metrics']['energy_penalty'] == 0
    assert result['frames'][-1]['low_battery'] == [1, 0]


def test_energy_refusal_separate_from_empty_zone():
    w = world(initial=(1, 0), targets=(1, 0), requests=[['dead', 1, 5, 0, 1, 1], ['empty', 2, 5, 1, 0, 1]])
    r = run_dispatch(w, DispatchConfig(mode='operations', method='none', battery=True, soc_min=0, soc_max=0))
    assert r['metrics']['energy_blocked'] == 1
    assert r['metrics']['empty_blocked'] == 1
    assert r['metrics']['energy_penalty'] == 100
    assert r['metrics']['operating_profit'] == 0
    assert r['metrics']['objective'] <= -100


def test_common_environment_and_deterministic_sa():
    w = world(initial=(2, 0), targets=(0, 2))
    config = DispatchConfig(method='sa', iterations=30)
    a, b = run_dispatch(w, config), run_dispatch(w, config)
    assert a == b
    none = run_dispatch(w, replace(config, method='none'))
    assert a['initial_scooters'] == none['initial_scooters']
    assert w.initial == [2, 0]


def test_actual_van_cost_uses_multiplier_and_counts_service_time():
    r = run_dispatch(world(), DispatchConfig(method='greedy', van_cost_multiplier=1.5))
    m = r['metrics']
    assert m['van_cost'] == pytest.approx(1.5 * (2 * m['distance_km'] + .1 * m['vehicle_minutes']), abs=.001)


def test_closed_only_road_leaves_tasks_unfinished_with_explanation():
    r = run_dispatch(world(), DispatchConfig(method='greedy'),
                     closures=[{'minute': 0, 'road_id': 'a', 'duration': 120}])
    assert not r['metrics']['completed']
    assert any(e['kind'] == 'road_closed' for e in r['events'])
    assert r['metrics']['remaining_imbalance'] > 0


def test_invalid_configuration_rejected():
    with pytest.raises(ValueError):
        run_dispatch(world(), DispatchConfig(vehicles=0))


def test_minute_snapshots_preserve_simulation_and_capture_motion():
    w = world(horizon=12)
    cfg = DispatchConfig(method='greedy', vehicles=1, speed_kmh=20)
    coarse = run_dispatch(w, cfg)
    fine = run_dispatch(w, replace(cfg, frame_interval=1))
    assert [f['minute'] for f in fine['frames']] == list(range(13))
    assert [f for f in fine['frames'] if f['minute'] % 5 == 0 or f['minute'] == 12] == coarse['frames']
    assert fine['moves'] == coarse['moves']
    assert fine['metrics'] == coarse['metrics']
    driving = [f for f in fine['frames'] if f['trucks'][0]['next_road_id']]
    assert len(driving) >= 2
    assert driving[0]['trucks'][0]['position'] != driving[1]['trucks'][0]['position']


@pytest.mark.parametrize('interval', [0, -1, float('nan'), float('inf')])
def test_invalid_frame_interval(interval):
    with pytest.raises(ValueError):
        DispatchConfig(frame_interval=interval)
