"""Follow-up fixes (Opus checkpoint 855ab44): van-specific unreachability keys (M-3), horizon-bounded verifier (M-4),
handling time and malformed truck ids (L-3/L-4), explicit unsupported modes."""
import copy
import math

import pytest

from backend.dispatch import DispatchConfig, Sim, run_dispatch
from backend.dispatch_routes import verify_trace
from tests.test_dispatch_multistop import MS, fragments
from tests.test_dispatch_reliability import star
from tests.test_dispatch_tour_capacity import spokes


# ---- M-3: a trapped van must not poison the pair for the others ------------------------------------
def trapped_world():
    w = spokes((0, 2, 0, 0), (0, 0, 2, 0), n=4)              # zone 1 -> zone 2, 2 units; zone 3 trapped by road r3
    w.distances[3][1] = w.distances[1][3] = 0.5              # the static matrix makes the trapped van look closest
    return w


def test_trapped_van_uses_a_node_key_and_the_other_van_serves_the_pair():
    w = trapped_world()
    cl = [dict(road_id='r3', minute=0, duration=1000)]
    cfg = DispatchConfig(vehicles=2, method='greedy', multistop=True)
    sim = Sim(w, cfg, cl)
    sim.vans[0].node, sim.vans[0].zone = w.zone_nodes[3], 3
    r = sim.run()
    assert r['metrics']['remaining_imbalance'] == 0 and r['metrics']['completed']
    assert ('node', w.zone_nodes[3], 1) in sim.blocked                 # van-specific, typed by the origin node
    assert ('zone', 1, 2) not in sim.blocked                            # the pair itself stays plannable
    assert [e['kind'] for e in r['events']].count('unreachable') <= 3   # no retry burst


def test_zone_key_is_used_only_when_the_source_cannot_reach_the_destination():
    w = trapped_world()
    sim = Sim(w, DispatchConfig(vehicles=1, method='none', multistop=True), [])
    sim.net.close({'r2'})                                               # destination zone 2 is cut off from everybody
    key = sim.tour_pair_block(sim.vans[0], dict(src=1, dst=2, qty=1))
    assert key == ('zone', 1, 2)
    sim.net.close(set())
    sim.vans[0].node = w.zone_nodes[3]
    sim.net.close({'r3'})
    assert sim.tour_pair_block(sim.vans[0], dict(src=1, dst=2, qty=1)) == ('node', w.zone_nodes[3], 1)


# ---- M-4: the verifier is bounded by the horizon -----------------------------------------------------
def _short_and_long():
    cfg = DispatchConfig(vehicles=1, method='greedy', multistop=True)
    return fragments(horizon=30), cfg, run_dispatch(fragments(horizon=600), cfg)


def test_honest_truncated_trace_is_accepted_with_its_partial_edge():
    from tests.test_dispatch_model import two_zone
    w = two_zone(initial=(4, 0), targets=(0, 4), horizon=32)             # the detour after the closure cannot finish
    cfg = DispatchConfig(vehicles=1, method='greedy')
    cl = [dict(road_id='b', minute=5, duration=1000)]
    r = run_dispatch(w, cfg, cl)
    assert not r['metrics']['completed'] and verify_trace(w, cfg, r) == []
    assert any(sg['arrival'] > 32 for m in r['moves'] for sg in m['segments'])        # a legit ongoing segment


@pytest.mark.parametrize('forgery', ['stop_after', 'makespan_after', 'move_after', 'frame', 'minutes', 'nan', 'negative_km'])
def test_verifier_rejects_work_after_the_horizon_and_invalid_numbers(forgery):
    short, cfg, long_run = _short_and_long()
    f = copy.deepcopy(run_dispatch(short, cfg))
    assert verify_trace(short, cfg, f) == []
    if forgery == 'stop_after':
        f['route_sheets'][0]['stops'].append(dict(minute=41.5, zone=1, action='dropoff', quantity=1, job='relocate'))
    elif forgery == 'makespan_after':
        f['metrics'].update(completed=True, makespan_minutes=41.5)
    elif forgery == 'move_after':
        f['moves'][-1]['departure'] = 99.0
    elif forgery == 'frame':
        f['frames'][-1]['minute'] = 12.0
    elif forgery == 'minutes':
        f['route_sheets'][0]['vehicle_minutes'] = 75.0
    elif forgery == 'nan':
        f['moves'][0]['segments'][0]['arrival'] = math.nan
    else:
        f['moves'][0]['segments'][0]['departure'] = 31.0
        f['moves'][0]['segments'][0]['arrival'] = 40.0
    assert verify_trace(short, cfg, f)


# ---- L-3 / L-4 ---------------------------------------------------------------------------------------
def test_stop_length_includes_handling_time_per_unit_and_zero_service_is_allowed():
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy')
    r = run_dispatch(w, cfg)
    assert verify_trace(w, cfg, r) == []
    f = copy.deepcopy(r)
    f['route_sheets'][0]['stops'][0]['minute'] = f['moves'][0]['arrival'] + 1.0       # 2 units need 1 + 0.25 x 2
    assert any('stop + handling' in b for b in verify_trace(w, cfg, f))
    zero = DispatchConfig(vehicles=1, method='greedy', stop_minutes=0, handling_minutes=0)
    z = run_dispatch(w, zero)
    assert verify_trace(w, zero, z) == []                                             # no false positive without service


def test_malformed_truck_ids_are_violations_not_crashes():
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy')
    r = run_dispatch(w, cfg)
    for mutate in (lambda f: f['route_sheets'][0].update(truck_id=5), lambda f: f['route_sheets'].append(dict(f['route_sheets'][0])),
                   lambda f: f['moves'][0].update(truck_id=7)):
        f = copy.deepcopy(r)
        mutate(f)
        assert verify_trace(w, cfg, f)


def test_unsupported_modes_are_explicit_not_a_clean_certificate():
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    r = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy'))
    ops = DispatchConfig(mode='operations', method='greedy', vehicles=1)
    assert verify_trace(w, ops, r)[0].startswith('unsupported')
    w.requests = [[0, 1.0, 5, 1, 0, 1.0]]
    assert verify_trace(w, DispatchConfig(vehicles=1, method='greedy'), run_dispatch(w, DispatchConfig(vehicles=1, method='greedy')))[0].startswith('unsupported')
