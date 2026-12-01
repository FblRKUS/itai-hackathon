"""REL-01/REL-02 and empty-start/distance regressions (Week 14 green changes, pp. 20-24)."""
import gzip
import json

import pytest

from backend.dispatch import DispatchConfig, Sim, World, make_world, run_dispatch
from tests.test_dispatch_model import BUNDLE, diamond, needs_data, two_zone


def star(initial=(4, 0, 0), targets=(0, 3, 1), horizon=240, **extra):
    """Zone A node0 (depot), hub node1, zone B node2, zone C node3; roads a(0-1) b(1-2) c(1-3), 3 km each."""
    def edge(u, v, rid, km):
        return [u, v, km, [[-93 + u * .01, 45 + v * .001], [-93 + v * .01, 45 + u * .001]], rid, 0]
    edges = []
    for u, v, rid in [(0, 1, 'a'), (1, 2, 'b'), (1, 3, 'c')]:
        edges += [edge(u, v, rid, 3), edge(v, u, rid, 3)]
    nodes = [[-93, 45], [-92.99, 45], [-92.98, 45], [-92.99, 45.01]]
    return World(graph=dict(nodes=nodes, edges=edges), zone_nodes=[0, 2, 3],
                 distances=[[0, 6, 6], [6, 0, 6], [6, 6, 0]], initial=list(initial),
                 target_schedule=[(0, list(targets))], depot=0, horizon=horizon, **extra)


def conserved(r, total):
    last = r['frames'][-1]
    return sum(last['stock']) + last['in_vans'] + last['in_rides'] + sum(last['depot'].values()) == total


CFG = dict(vehicles=1, method='greedy')


# ---- REL-01: loaded van and a completely cut destination -----------------------------------
def test_loaded_van_diverts_to_reachable_deficit_zone_and_conserves_units():
    w = star()
    r = run_dispatch(w, DispatchConfig(**CFG), closures=[dict(road_id='b', minute=3, duration=1000)])
    assert [e for e in r['events'] if e['kind'] == 'diverted']
    first = r['moves'][1]
    assert first['action'] == 'relocate' and first['destination'] == 2 and first['completed']
    drops = [s for s in r['route_sheets'][0]['stops'] if s['action'] == 'dropoff']
    assert drops[0]['zone'] == 2 and drops[0]['quantity'] == 3     # delivered where it really arrived
    assert all(s['zone'] != 1 for s in drops)                      # nothing was "delivered" to the cut zone
    assert r['frames'][-1]['stock'][1] == 0
    assert conserved(r, 4) and r['metrics']['constraint_violations'] == 0
    assert not r['metrics']['completed']                           # B's deficit is honestly unmet


def test_loaded_van_waits_when_nothing_else_is_reachable_and_never_teleports():
    w = star()
    r = run_dispatch(w, DispatchConfig(**CFG), closures=[
        dict(road_id='b', minute=3, duration=1000), dict(road_id='c', minute=3, duration=1000)])
    assert not [e for e in r['events'] if e['kind'] == 'diverted']
    assert r['frames'][-1]['trucks'][0]['status'] == 'blocked' and r['frames'][-1]['trucks'][0]['load'] == 3
    assert not [s for s in r['route_sheets'][0]['stops'] if s['action'] == 'dropoff']
    assert r['metrics']['delivered' if 'delivered' in r['metrics'] else 'relocated'] == 0
    assert conserved(r, 4) and r['metrics']['constraint_violations'] == 0


def test_diverted_van_ignores_zone_without_deficit():
    w = star(targets=(0, 3, 0))              # C has no deficit -> not a justified destination
    r = run_dispatch(w, DispatchConfig(**CFG), closures=[dict(road_id='b', minute=3, duration=1000)])
    assert not [e for e in r['events'] if e['kind'] == 'diverted']
    assert r['frames'][-1]['trucks'][0]['load'] == 3


def test_diverted_van_does_not_add_reservations_or_duplicate_units():
    w = star()
    sim = Sim(w, DispatchConfig(**CFG), [dict(road_id='b', minute=3, duration=1000)])
    r = sim.run()
    ids = [s.id for z in sim.zone_scooters for s in z] + [s.id for v in sim.vans for s in v.cargo]
    assert len(ids) == len(set(ids)) == 4
    assert all(s.reserved is None or sim.vans[s.reserved].job for s in sim.scooters)
    assert r['metrics']['constraint_violations'] == 0


# ---- REL-02 -------------------------------------------------------------------------------
def test_explicit_decision_opens_the_soft_return_window_even_without_other_events():
    w = two_zone(horizon=240)
    r = run_dispatch(w, DispatchConfig(**CFG, return_to_depot=True, return_window=60))
    ret = [m for m in r['moves'] if m['action'] == 'return']
    assert len(ret) == 1 and ret[0]['departure'] == 180.0           # exactly horizon - return_window
    off = run_dispatch(w, DispatchConfig(**CFG, return_to_depot=False))
    assert not [m for m in off['moves'] if m['action'] == 'return']


def test_unreachability_keys_are_typed_so_node_and_zone_indices_cannot_collide():
    w = two_zone(initial=(0, 4), targets=(4, 0))
    sim = Sim(w, DispatchConfig(**CFG), [dict(road_id='a', minute=0, duration=1000)])
    sim.run()
    assert sim.blocked and all(k[0] in ('node', 'zone') and len(k) == 3 for k in sim.blocked)
    assert ('node', 0, 1) in sim.blocked
    assert ('zone', 0, 1) not in sim.blocked                       # same numbers, other index space


def test_quantity_is_revalidated_before_service_time_is_charged():
    w = two_zone(initial=(0, 4), targets=(4, 0))
    base = run_dispatch(w, DispatchConfig(**CFG))
    arrival = base['moves'][0]['arrival']
    w.requests = [[0, 5, 5000, 1, 0, 0.1], [1, 6, 5000, 1, 0, 0.1], [2, 7, 5000, 1, 0, 0.1]]  # 3 of 4 rented away
    r = run_dispatch(w, DispatchConfig(**CFG))
    pick = next(s for s in r['route_sheets'][0]['stops'] if s['action'] == 'pickup')
    assert pick['quantity'] == 1
    assert pick['minute'] == pytest.approx(arrival + 1 + 0.25 * 1, abs=1e-3)   # not 1 + 0.25 * 4
    assert any(e['kind'] == 'job_clamped' for e in r['events']) and conserved(r, 4)


def test_units_rented_during_service_release_the_job_without_false_load():
    w = two_zone(initial=(0, 1), targets=(1, 0))
    base = run_dispatch(w, DispatchConfig(**CFG))
    arrival = base['moves'][0]['arrival']
    w.requests = [[0, arrival + 0.5, 5000, 1, 0, 0.1]]         # the only unit leaves while the van is loading
    r = run_dispatch(w, DispatchConfig(**CFG))
    assert any(e['kind'] == 'job_released' for e in r['events'])
    assert not [s for s in r['route_sheets'][0]['stops'] if s['action'] == 'pickup']
    assert r['frames'][-1]['trucks'][0]['load'] == 0 and conserved(r, 1)
    assert r['metrics']['constraint_violations'] == 0


def test_unreachable_destination_is_caught_before_service_minutes_accrue():
    w = two_zone(initial=(0, 4), targets=(4, 0))
    base = run_dispatch(w, DispatchConfig(**CFG))
    arrival = base['moves'][0]['arrival']
    r = run_dispatch(w, DispatchConfig(**CFG), closures=[dict(road_id='a', minute=arrival - 1, duration=1000)])
    assert not [s for s in r['route_sheets'][0]['stops'] if s['action'] == 'pickup']
    assert r['metrics']['vehicle_minutes'] == pytest.approx(arrival, abs=1e-3)   # travel only, no service
    assert conserved(r, 4)


# ---- Week 14 green changes: empty start, physical distance ---------------------------------
def test_partial_leg_distance_is_physical_and_return_cost_is_not_distance():
    w = two_zone(initial=(4, 0), targets=(0, 4), horizon=32)
    # the closure after loading forces the 8 km detour, which does not fit before the horizon: partial last leg
    r = run_dispatch(w, DispatchConfig(**CFG), closures=[dict(road_id='b', minute=5, duration=1000)])
    m = r['metrics']
    assert not m['completed'] and r['frames'][-1]['trucks'][0]['load'] == 4
    assert m['distance_km'] == pytest.approx(20 * (32 - 2) / 60, abs=1e-3)       # moving 30 min of 32 (2 min loading)
    assert m['distance_km'] == pytest.approx(sum(v['distance_km'] for v in r['route_sheets']), abs=1e-3)
    assert m['distance_km'] == pytest.approx(sum(x['distance_km'] for x in r['moves']), abs=1e-3)
    assert m['terminal_return_cost'] > 0 and not any(x['action'] == 'return' for x in r['moves'])


@needs_data
@pytest.mark.parametrize('mode,period,kw', [('task', 'morning', {}), ('task', 'evening', {}),
                                            ('operations', 'morning', {'battery': True})])
def test_public_scenarios_start_with_empty_vans_and_no_preloaded_depot_cargo(mode, period, kw):
    bundle = json.load(gzip.open(BUNDLE, 'rt'))
    w = make_world(bundle, '2024-06-10', mode, period, 175, 1, 2026, **kw)
    r = run_dispatch(w, DispatchConfig(mode=mode, method='greedy', iterations=20, battery=bool(kw)))
    first = r['frames'][0]
    assert first['in_vans'] == 0 and all(t['load'] == 0 for t in first['trucks'])
    assert all(t['node'] == w.zone_nodes[w.depot] for t in first['trucks'])
    assert not [x for x in r['moves'] if x['action'] != 'reposition' and x['departure'] == 0.0]
    assert sum(first['stock']) + sum(first['depot'].values()) + first['in_rides'] == 175
    assert all(rel['minute'] > 0 for rel in r['depot_releases'])                 # nothing issued at t=0
    assert r['metrics']['distance_km'] == pytest.approx(sum(v['distance_km'] for v in r['route_sheets']), abs=1e-2)
    assert r['metrics']['constraint_violations'] == 0


# ---- Carbon v2 fixes (Medium-1/2, Low-1/2) -------------------------------------------------
def _line(initial, targets, horizon=240, **kw):
    from tests.test_dispatch_model import two_zone
    return two_zone(initial=initial, targets=targets, horizon=horizon, **kw)


def test_overlapping_closure_of_an_already_closed_road_is_a_noop_that_keeps_blocked_pairs():
    w = star()
    sim = Sim(w, DispatchConfig(**CFG), [])
    sim.on_close('b')                                  # real change: closed set {b}
    version = sim.version
    sim.blocked.add(('zone', 0, 1))
    sim.on_close('b')                                  # overlapping interval of the same road: nothing changes
    assert sim.version == version and ('zone', 0, 1) in sim.blocked
    sim.on_open('b')                                   # the first interval ends, road still closed
    assert sim.version == version and ('zone', 0, 1) in sim.blocked
    assert [e['kind'] for e in sim.events].count('road_closed') == 1
    sim.on_open('b')                                   # really reopened: the pair is forgotten
    assert sim.version == version + 1 and not sim.blocked
    assert [e['kind'] for e in sim.events][-1] == 'road_opened'


def test_cut_off_destination_is_checked_before_reserving_or_driving_empty():
    w = star(initial=(0, 4, 4), targets=(8, 0, 0))      # deficit zone A (node 0) is cut off from B and C
    r = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy'), closures=[dict(road_id='a', minute=0, duration=1000)])
    assert not [m for m in r['moves'] if m['action'] == 'reposition']      # no empty drive for an unreachable zone
    assert conserved(r, 8) and r['metrics']['vehicles' if False else 'distance_km'] == 0


def test_waiting_van_does_not_repeat_unreachable_events_for_unrelated_closures():
    from tests.test_dispatch_multistop import MS, fragments
    w = fragments(targets=(0, 0, 0, 1))      # one delivery only (to the cut-off zone D): the van can only wait
    r = run_dispatch(w, DispatchConfig(**MS), closures=[dict(road_id='d', minute=3, duration=1000),
                                                       dict(road_id='b', minute=20, duration=10)])
    assert [e['kind'] for e in r['events']].count('unreachable') == 1


def test_blocked_single_job_van_retries_diversion_when_demand_appears_later():
    w = star(initial=(4, 0, 0), targets=(0, 4, 0), horizon=300)
    w.target_schedule = [(0, [0, 4, 0]), (60, [0, 4, 4])]            # C needs units only from minute 60
    r = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy'), closures=[dict(road_id='b', minute=3, duration=1000)])
    ev = [e for e in r['events'] if e['kind'] == 'diverted']
    assert ev and ev[0]['minute'] >= 60 and conserved(r, 4) and r['frames'][-1]['stock'][2] == 4


def test_mid_service_rental_reschedules_loading_without_time_travel():
    # 2 zones, 6 min apart; the van reaches the source at 6.0; loading of 10 would end at 9.5
    w = _line((0, 10), (10, 0), horizon=120)
    w.requests = [[i, 7.0, 100.0, 1, 0, 1.0] for i in range(9)]
    r = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy', speed_kmh=60))
    assert r['metrics']['vehicle_minutes'] == pytest.approx(14.5, abs=1e-3)        # 1 unit moved, 1.25 + 1.25
    w.requests = [[i, 7.0, 100.0, 1, 0, 1.0] for i in range(10)]
    r = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy', speed_kmh=60))
    assert not [s for s in r['route_sheets'][0]['stops'] if s['action'] == 'pickup']
    assert r['metrics']['vehicle_minutes'] == pytest.approx(7.0, abs=1e-3)         # 1 min of work already elapsed stays


def test_divert_counts_units_reserved_by_other_vans_like_the_planner():
    w = star()
    sim = Sim(w, DispatchConfig(vehicles=2, method='greedy'), [])
    sim.targets = w.target_schedule[0][1]
    assert sim.incoming_by_zone() == [0, 0, 0]
    sim.vans[1].job = dict(kind='relocate', src=0, dst=2, qty=3, ids=[])
    assert sim.incoming_by_zone() == [0, 0, 3] and sim.incoming_by_zone(exclude=sim.vans[1]) == [0, 0, 0]
    sim.vans[1].job = dict(kind='tour', pairs=[dict(src=0, dst=2, qty=2)], stops=[('pick', 0), ('drop', 0)], k=1)
    assert sim.incoming_by_zone() == [0, 0, 2]          # only the pending drop counts, once


def test_disconnected_static_graph_does_not_crash_the_priority_sort():
    w = star(initial=(4, 0, 0), targets=(0, 2, 2))
    w.distances = [[0, None, 6], [None, 0, None], [6, None, 0]]       # zone B unreachable from A in the matrix
    r = run_dispatch(w, DispatchConfig(vehicles=2, method='sa', iterations=20))
    assert conserved(r, 4)
    r = run_dispatch(w, DispatchConfig(vehicles=2, method='sa', iterations=20, multistop=True))
    assert conserved(r, 4)


@needs_data
def test_real_graph_isolated_zone_31_overlapping_closures_cause_no_empty_tours():
    bundle = json.load(gzip.open(BUNDLE, 'rt'))
    w = make_world(bundle, '2024-06-10', 'task', 'daytime', 175, 1, 2026)
    cfg = DispatchConfig(mode='task', method='sa', iterations=60, seed=42)

    def empty_km(r):
        return sum(m['distance_km'] for m in r['moves'] if m['action'] == 'reposition')
    base = run_dispatch(w, cfg)
    r = run_dispatch(w, cfg, closures=[dict(road_id='15459', minute=0, duration=240),
                                       dict(road_id='15459', minute=180, duration=240)])
    assert empty_km(r) <= empty_km(base) + 1.0           # was +13 km of useless empty driving to cut-off zone 31
    assert r['metrics']['constraint_violations'] == 0
