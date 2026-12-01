"""Independent Carbon v2 audit tests: Week 14 S10 brief invariants, REL-01/02 corner cases, and xfail defect repros."""
from dataclasses import replace
import gzip
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.api import app
from backend.dispatch import DispatchConfig, Sim, World, make_world, run_dispatch
from backend.routing import RoadNetwork

BUNDLE = Path(__file__).resolve().parents[1] / 'data/processed/dispatch/bundle.json.gz'
needs_data = pytest.mark.skipif(not BUNDLE.exists(), reason='dispatch bundle not prepared')
client = TestClient(app)


def _edge(u, v, rid, km, sens=0.0):
    return [u, v, km, [[-93 + u * 0.01, 45 + v * 0.001], [-93 + v * 0.01, 45 + u * 0.001]], rid, sens]


def _bidir(pairs):
    out = []
    for item in pairs:
        u, v, rid, km = item[:4]
        sens = item[4] if len(item) > 4 else 0.0
        out.append(_edge(u, v, rid, km, sens))
        out.append(_edge(v, u, rid, km, sens))
    return out


def _world_from_edges(n_nodes, pairs, zone_nodes, initial, target_schedule, depot=0, horizon=180, **extra):
    nodes = [[-93 + i * 0.01, 45] for i in range(n_nodes)]
    edges = _bidir(pairs)
    net = RoadNetwork(dict(nodes=nodes, edges=edges))
    distances = [
        [
            (net.route(u, v, 0, 20)['distance_km'] if net.route(u, v, 0, 20) is not None else None)
            for v in zone_nodes
        ]
        for u in zone_nodes
    ]
    return World(
        graph=dict(nodes=nodes, edges=edges),
        zone_nodes=list(zone_nodes),
        distances=distances,
        initial=list(initial),
        target_schedule=list(target_schedule),
        depot=depot,
        horizon=horizon,
        **extra,
    )


def _conserved(result, total):
    for frame in result['frames']:
        count = sum(frame['stock']) + frame['in_vans'] + frame['in_rides'] + sum(frame['depot'].values())
        if count != total:
            return False
    return len({s['id'] for s in result['final_scooters']}) == total


@pytest.fixture(scope='module')
def bundle():
    with gzip.open(BUNDLE, 'rt') as stream:
        return json.load(stream)


# ---- 1. Week 14 S10 invariants & API/UI contract boundaries ---------------------------------

@needs_data
@pytest.mark.parametrize('period', ['morning', 'daytime', 'evening', 'night'])
def test_s10_all_task_periods_start_empty_and_report_honest_distance_and_makespan(bundle, period):
    w = make_world(bundle, '2024-06-10', 'task', period, 175, 1, 2026)
    for method in ('none', 'greedy', 'sa'):
        r = run_dispatch(w, DispatchConfig(mode='task', method=method, vehicles=3, capacity=10, iterations=40))
        m = r['metrics']
        f0 = r['frames'][0]
        assert f0['in_vans'] == 0 and all(t['load'] == 0 for t in f0['trucks'])
        assert not r['depot_releases']
        assert _conserved(r, 175) and m['constraint_violations'] == 0
        assert max(t['load'] for f in r['frames'] for t in f['trucks']) <= 10
        assert m['distance_km'] == pytest.approx(sum(s['distance_km'] for s in r['route_sheets']), abs=1e-2)
        assert m['distance_km'] == pytest.approx(sum(mv['distance_km'] for mv in r['moves']), abs=1e-2)
        if m['completed']:
            assert m['remaining_imbalance'] == 0 and r['frames'][-1]['in_vans'] == 0
            assert m['makespan_minutes'] == pytest.approx(
                max(s['finished_at'] for s in r['route_sheets'] if s['finished_at'] is not None), abs=1e-3
            )
        else:
            assert m['makespan_minutes'] is None


@needs_data
def test_api_return_to_depot_mode_defaults_and_horizon_closure_boundary():
    road = client.get('/api/dispatch/bootstrap').json()['map']['roads'][0]['id']
    # Default None -> False in task, True in operations; explicit boolean preserved
    t_def = client.post('/api/dispatch/run', json=dict(date='2024-06-10', mode='task', period='evening', iterations=20))
    assert t_def.status_code == 200 and t_def.json()['config']['return_to_depot'] is False
    assert not [m for m in t_def.json()['results']['sa']['moves'] if m['action'] == 'return']

    t_on = client.post(
        '/api/dispatch/run',
        json=dict(date='2024-06-10', mode='task', period='evening', iterations=20, return_to_depot=True),
    )
    assert t_on.status_code == 200 and t_on.json()['config']['return_to_depot'] is True
    assert [m for m in t_on.json()['results']['sa']['moves'] if m['action'] == 'return']
    # Soft return adds physical distance when actually driven, without changing makespan
    assert t_on.json()['results']['sa']['metrics']['makespan_minutes'] == (
        t_def.json()['results']['sa']['metrics']['makespan_minutes']
    )

    o_def = client.post('/api/dispatch/run', json=dict(date='2024-06-10', mode='operations', days=1, iterations=20))
    assert o_def.status_code == 200 and o_def.json()['config']['return_to_depot'] is True

    # Closure at exact horizon (180 for morning) is rejected with 422; strictly before horizon is accepted
    at_end = client.post(
        '/api/dispatch/run',
        json=dict(date='2024-06-10', mode='task', period='morning', iterations=20,
                  closures=[dict(road_id=road, minute=180, duration=30)]),
    )
    before_end = client.post(
        '/api/dispatch/run',
        json=dict(date='2024-06-10', mode='task', period='morning', iterations=20,
                  closures=[dict(road_id=road, minute=179.5, duration=30)]),
    )
    assert at_end.status_code == 422
    assert before_end.status_code == 200


# ---- 2. Corner cases: diverted load > deficit, chained receiver loss, deploy/collect, partial horizons ----

def test_diverted_load_larger_than_receiver_deficit_conserves_stock_and_allows_subsequent_pickup():
    # Van carries 10 units for cut Zone 1; Zone 2 (closer, deficit=1) receives all 10, then 8 surplus go to Zone 3
    w = _world_from_edges(
        5,
        [(0, 1, 'a', 1.0), (1, 2, 'b', 2.0), (1, 3, 'c', 1.5), (1, 4, 'd', 2.0)],
        zone_nodes=[0, 2, 3, 4],
        initial=[19, 0, 0, 0],
        target_schedule=[(0, [0, 10, 1, 8])],
        horizon=120,
    )
    r = run_dispatch(w, DispatchConfig(mode='task', method='greedy', vehicles=1, capacity=10),
                     closures=[dict(road_id='b', minute=4.0, duration=120)])
    assert any(e['kind'] == 'diverted' for e in r['events'])
    assert _conserved(r, 19) and r['metrics']['constraint_violations'] == 0
    assert not r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None
    assert r['frames'][-1]['stock'][1] == 0 and r['frames'][-1]['stock'][3] == 8


def test_chained_diversion_when_alternative_receiver_closes_and_original_reopens():
    w = _world_from_edges(
        6,
        [(0, 1, 'a', 1.0), (1, 2, 'b', 2.0), (1, 5, 'c1', 1.0), (5, 3, 'c2', 2.0), (5, 4, 'd2', 3.0)],
        zone_nodes=[0, 2, 3, 4],
        initial=[4, 0, 0, 0],
        target_schedule=[(0, [0, 4, 1, 1])],
        horizon=120,
    )
    # 1 -> 2 -> 3 when 'b' then 'c2' close
    r_chain = run_dispatch(
        w,
        DispatchConfig(mode='task', method='greedy', vehicles=1, capacity=10),
        closures=[dict(road_id='b', minute=3.0, duration=100), dict(road_id='c2', minute=6.0, duration=100)],
    )
    divs = [e for e in r_chain['events'] if e['kind'] == 'diverted']
    assert len(divs) == 2
    rel = next(m for m in r_chain['moves'] if m['action'] == 'relocate')
    assert rel['destination'] == 3 and rel['completed'] and 'b' not in rel['roads'] and 'c2' not in rel['roads']
    assert _conserved(r_chain, 4) and r_chain['metrics']['constraint_violations'] == 0

    # 1 -> 2 -> blocked (both 'c2' and 'd2' close) -> 'b' reopens -> diverts back to 1
    r_reopen = run_dispatch(
        w,
        DispatchConfig(mode='task', method='greedy', vehicles=1, capacity=10),
        closures=[
            dict(road_id='b', minute=3.0, duration=30),
            dict(road_id='c2', minute=6.0, duration=100),
            dict(road_id='d2', minute=6.0, duration=100),
        ],
    )
    rel2 = next(m for m in r_reopen['moves'] if m['action'] == 'relocate')
    assert rel2['destination'] == 1 and rel2['completed']
    assert r_reopen['frames'][-1]['stock'] == [0, 4, 0, 0]
    assert _conserved(r_reopen, 4) and r_reopen['metrics']['constraint_violations'] == 0


def test_deploy_diverts_full_soc_units_while_collect_never_diverts_low_units():
    # Deploy from depot_stock diverts to reachable deficit zone when target is cut
    w_dep = _world_from_edges(
        4,
        [(0, 1, 'a', 1.0), (1, 2, 'b', 2.0), (1, 3, 'c', 2.5)],
        zone_nodes=[0, 2, 3],
        initial=[0, 0, 0],
        target_schedule=[(0, [0, 3, 2])],
        depot=0,
        depot_stock=3,
        horizon=120,
    )
    r_dep = run_dispatch(
        w_dep,
        DispatchConfig(mode='operations', method='greedy', vehicles=1, capacity=10, battery=True, unit_value=100),
        closures=[dict(road_id='b', minute=4.0, duration=120)],
    )
    assert any(e['kind'] == 'diverted' for e in r_dep['events'])
    assert r_dep['metrics']['deployed'] == 3 and r_dep['frames'][-1]['stock'] == [0, 0, 3]
    assert all(x['soc'] == 1.0 for x in r_dep['depot_releases'])
    assert _conserved(r_dep, 3)

    # Collect carries low-battery units to depot (node 0): if road to depot closes, it waits instead of dumping in city
    w_col = _world_from_edges(
        4,
        [(0, 1, 'a', 2.0), (1, 2, 'b', 2.0), (1, 3, 'c', 2.0)],
        zone_nodes=[0, 2, 3],
        initial=[0, 2, 0],
        target_schedule=[(0, [0, 0, 2])],
        depot=0,
        horizon=300,
    )
    r_col = run_dispatch(
        w_col,
        DispatchConfig(mode='operations', method='greedy', vehicles=1, capacity=10, battery=True,
                       soc_min=0.0, soc_max=0.0, charge_minutes=30, unit_value=200),
        closures=[dict(road_id='a', minute=15.0, duration=300)],
    )
    assert not [e for e in r_col['events'] if e['kind'] == 'diverted']
    assert r_col['frames'][-1]['trucks'][0]['status'] == 'blocked'
    assert r_col['frames'][-1]['stock'][2] == 0
    assert _conserved(r_col, 2)


def test_partial_horizon_during_diversion_and_during_unloading_keeps_honest_metrics():
    w = _world_from_edges(
        4,
        [(0, 1, 'a', 2.0), (1, 2, 'b', 2.0), (1, 3, 'c', 4.0)],
        zone_nodes=[0, 2, 3],
        initial=[4, 0, 0],
        target_schedule=[(0, [0, 4, 4])],
        horizon=16.0,   # planned 0->2 is 12m + 4m = 16m; pickup ends 2.0, node 1 at 8.0, diverts onto 'c' (12m, ends 20.0 > 16.0)
        start_hour=12,
    )
    r_mid_edge = run_dispatch(
        w,
        DispatchConfig(mode='task', method='greedy', vehicles=1, capacity=10),
        closures=[dict(road_id='b', minute=4.0, duration=100)],
    )
    assert any(e['kind'] == 'diverted' for e in r_mid_edge['events'])
    assert not r_mid_edge['metrics']['completed'] and r_mid_edge['metrics']['makespan_minutes'] is None
    assert r_mid_edge['frames'][-1]['in_vans'] == 4 and _conserved(r_mid_edge, 4)
    # 2 km on 'a' + (16 - 8)/12 * 4 km on 'c' = 4.6667 km
    assert r_mid_edge['metrics']['distance_km'] == pytest.approx(2.0 + 4.0 * (8.0 / 12.0), abs=1e-3)

    # Horizon at 21.0: arrived at node 3 at 20.0, 1.0 min into 2.0 min unloading service
    r_mid_unload = run_dispatch(
        replace(w, horizon=21.0),
        DispatchConfig(mode='task', method='greedy', vehicles=1, capacity=10),
        closures=[dict(road_id='b', minute=4.0, duration=100)],
    )
    assert not r_mid_unload['metrics']['completed'] and r_mid_unload['metrics']['makespan_minutes'] is None
    assert r_mid_unload['frames'][-1]['in_vans'] == 4 and _conserved(r_mid_unload, 4)
    # 2.0 min pickup + 18.0 min travel + 1.0 min partial unload = 21.0 min
    assert r_mid_unload['metrics']['vehicle_minutes'] == pytest.approx(21.0, abs=1e-3)


@needs_data
def test_real_bundle_diversion_and_overlapping_closures_conserve_fleet(bundle):
    w = make_world(bundle, '2024-06-10', 'task', 'daytime', 175, 1, 2026)
    # Closing road '15459' right after Van 1 loads for single-road Zone 31 triggers real-graph diversion
    r = run_dispatch(
        w,
        DispatchConfig(mode='task', method='sa', iterations=200, seed=42, environment_seed=2026),
        closures=[dict(road_id='15459', minute=58.4, duration=240)],
    )
    assert any(e['kind'] == 'diverted' for e in r['events'])
    assert _conserved(r, 175) and r['metrics']['constraint_violations'] == 0


# ---- 3. Executable reproductions of newly discovered defects (xfail) -------------------------

@pytest.mark.xfail(
    strict=False,
    reason='Medium-1: blocked loaded van never wakes when peer reposition job aborts and frees incoming deficit',
)
def test_defect_blocked_van_wakes_when_peer_job_aborts():
    w = _world_from_edges(
        6,
        [(0, 1, 'a', 1.0), (1, 2, 'b', 3.0), (1, 3, 'c', 3.0), (0, 4, 'm', 4.0), (4, 5, 'd', 3.0)],
        zone_nodes=[0, 2, 3, 5],
        initial=[3, 0, 0, 3],
        target_schedule=[(0, [0, 3, 3, 0])],
        horizon=180,
    )
    r = run_dispatch(
        w,
        DispatchConfig(mode='task', method='greedy', vehicles=2, capacity=10),
        closures=[dict(road_id='b', minute=3.0, duration=200), dict(road_id='d', minute=3.0, duration=200)],
    )
    assert _conserved(r, 6)
    assert r['frames'][-1]['stock'][2] == 3 and r['frames'][-1]['trucks'][0]['load'] == 0


@pytest.mark.xfail(
    strict=False,
    reason='Medium-1b: blocked loaded van in operations never wakes when rentals or target schedule create deficit',
)
def test_defect_blocked_van_wakes_on_operations_demand_or_target_shift():
    w = _world_from_edges(
        4,
        [(0, 1, 'a', 3.0), (1, 2, 'b', 3.0), (1, 3, 'c', 3.0)],
        zone_nodes=[0, 2, 3],
        initial=[3, 0, 3],
        target_schedule=[(0, [0, 3, 3]), (60, [0, 3, 6])],
        horizon=240,
        requests=[['r1', 15, 5, 2, 0, 1.0], ['r2', 16, 5, 2, 0, 1.0], ['r3', 17, 5, 2, 0, 1.0]],
    )
    r = run_dispatch(
        w,
        DispatchConfig(mode='operations', method='greedy', vehicles=1, capacity=10, unit_value=100),
        closures=[dict(road_id='b', minute=3.0, duration=300)],
    )
    assert _conserved(r, 6)
    assert r['metrics']['relocated'] == 3 and r['frames'][-1]['trucks'][0]['load'] == 0


@pytest.mark.xfail(
    strict=False,
    reason='Medium-2: begin_job skips src->dst reachability check and apply_closed clears blocked on no-op overlap',
)
def test_defect_isolated_destination_does_not_cause_empty_reposition_tour_across_donors():
    w = _world_from_edges(
        6,
        [(0, 1, 'r01', 2.0), (1, 2, 'r12', 2.0), (2, 3, 'r23', 2.0), (3, 4, 'cut', 1.0), (0, 5, 'r05', 8.0)],
        zone_nodes=[0, 1, 2, 3, 4, 5],
        initial=[0, 4, 4, 4, 0, 0],
        target_schedule=[(0, [0, 0, 0, 0, 4, 4])],
        horizon=180,
    )
    r = run_dispatch(
        w,
        DispatchConfig(mode='task', method='greedy', vehicles=1, capacity=10),
        closures=[dict(road_id='cut', minute=0.0, duration=120), dict(road_id='cut', minute=60.0, duration=120)],
    )
    assert _conserved(r, 12)
    # Without wasted tours to donors 1, 2, 3 for already-cut Zone 4, only one reposition (0 -> 1, 2 km) is needed
    reposition_km = sum(m['distance_km'] for m in r['moves'] if m['action'] == 'reposition')
    assert reposition_km <= 2.0 + 1e-6


@pytest.mark.xfail(
    strict=False,
    reason='Low-1: mid-service rentals or road closures still charge full planned handling minutes in on_service_done',
)
def test_defect_mid_service_rental_does_not_charge_handling_for_unloaded_units():
    w = _world_from_edges(
        2,
        [(0, 1, 'r01', 2.0)],
        zone_nodes=[0, 1],
        initial=[0, 10],
        target_schedule=[(10, 0)][0:0] + [(0, [10, 0])],
        horizon=120,
        requests=[[f'r{i}', 7.0, 100.0, 1, 0, 1.0] for i in range(9)],
    )
    r = run_dispatch(w, DispatchConfig(mode='task', method='greedy', vehicles=1, capacity=10))
    assert _conserved(r, 10)
    # Only 1 scooter was loaded and dropped: 6 min + 1.25 min + 6 min + 1.25 min = 14.5 min (currently 16.75 min)
    assert r['metrics']['vehicle_minutes'] == pytest.approx(14.5, abs=1e-3)


@pytest.mark.xfail(
    strict=False,
    reason='Low-2: divert() counts outgoing reserved scooters in zone stock unlike plan()',
)
def test_defect_divert_accounts_for_outgoing_reservations_in_candidate_zone():
    w = _world_from_edges(
        5,
        [(0, 1, 'a', 2.0), (1, 2, 'b', 3.0), (1, 3, 'c', 3.0), (0, 3, 'd', 8.0), (3, 4, 'e', 3.0)],
        zone_nodes=[0, 2, 3, 4],
        initial=[3, 0, 3, 0],
        target_schedule=[(0, [0, 3, 0, 3]), (5, [0, 3, 3, 3])],
        horizon=200,
    )
    r = run_dispatch(
        w,
        DispatchConfig(mode='operations', method='greedy', vehicles=2, capacity=10, unit_value=100),
        closures=[dict(road_id='b', minute=6.0, duration=200)],
    )
    assert _conserved(r, 6)
    assert any(e['kind'] == 'diverted' for e in r['events'])
