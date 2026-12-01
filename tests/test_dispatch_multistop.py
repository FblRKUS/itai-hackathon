"""Multi-stop task outings (config.multistop): physical executor, capacity at every stop, closures, honesty."""
import gzip
import json

import pytest

from backend.dispatch import DispatchConfig, Sim, make_world, run_dispatch
from backend.dispatch_routes import verify_trace
from tests.test_dispatch_model import BUNDLE, needs_data, two_zone
from tests.test_dispatch_reliability import conserved, star

MS = dict(vehicles=1, method='greedy', multistop=True)


def fragments(targets=(0, 1, 1, 1), initial=(4, 0, 0, 0), horizon=600, **kw):
    """Line  depot(A)-hub-B ; hub-C ; hub-D, 2 km each; A holds 4 units that must reach B, C, D one by one."""
    def edge(u, v, rid, km):
        return [u, v, km, [[-93 + u * .01, 45 + v * .001], [-93 + v * .01, 45 + u * .001]], rid, 0]
    edges = []
    for u, v, rid in [(0, 1, 'a'), (1, 2, 'b'), (1, 3, 'c'), (1, 4, 'd')]:
        edges += [edge(u, v, rid, 2), edge(v, u, rid, 2)]
    nodes = [[-93, 45], [-92.99, 45], [-92.98, 45], [-92.99, 45.01], [-92.99, 44.99]]
    dist = [[0, 4, 4, 4], [4, 0, 4, 4], [4, 4, 0, 4], [4, 4, 4, 0]]
    from backend.dispatch import World
    return World(graph=dict(nodes=nodes, edges=edges), zone_nodes=[0, 2, 3, 4], distances=dist, initial=list(initial),
                 target_schedule=[(0, list(targets))], depot=0, horizon=horizon, **kw)


def test_one_outing_consolidates_three_single_unit_deliveries():
    w = fragments()
    base = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy'))
    one = run_dispatch(w, DispatchConfig(**MS))
    assert one['metrics']['completed'] and base['metrics']['completed']
    assert verify_trace(w, DispatchConfig(**MS), one) == []
    pickups = [s for s in one['route_sheets'][0]['stops'] if s['action'] == 'pickup']
    assert len(pickups) == 1 and pickups[0]['quantity'] == 3            # one load, three drops
    assert one['metrics']['distance_km'] < base['metrics']['distance_km']
    assert one['metrics']['makespan_minutes'] < base['metrics']['makespan_minutes']


def test_flag_defaults_off_and_is_task_only():
    assert DispatchConfig().multistop is False
    with pytest.raises(ValueError):
        DispatchConfig(mode='operations', multistop=True)
    with pytest.raises(ValueError):
        DispatchConfig(multistop=True, battery=True)
    w = fragments()
    a = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy'))
    b = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy', multistop=False))
    assert a['metrics'] == b['metrics']


def test_capacity_holds_at_every_stop_even_when_surplus_exceeds_capacity():
    w = fragments(initial=(12, 0, 0, 0), targets=(0, 4, 4, 4))
    cfg = DispatchConfig(vehicles=1, method='sa', iterations=60, multistop=True, capacity=10)
    r = run_dispatch(w, cfg)
    assert verify_trace(w, cfg, r) == [] and r['metrics']['constraint_violations'] == 0
    loads = []
    load = 0
    for s in r['route_sheets'][0]['stops']:
        load += s['quantity'] if s['action'] == 'pickup' else -s['quantity']
        loads.append(load)
    assert max(loads) <= 10 and r['metrics']['completed']


def test_sa_and_greedy_use_the_same_moves_and_sa_is_not_worse_on_first_plan():
    w = fragments(initial=(6, 0, 0, 0), targets=(0, 2, 2, 2))
    g = run_dispatch(w, DispatchConfig(vehicles=2, method='greedy', multistop=True))
    s = run_dispatch(w, DispatchConfig(vehicles=2, method='sa', iterations=80, multistop=True))
    for r in (g, s):
        assert verify_trace(w, DispatchConfig(vehicles=2, multistop=True), r) == []
    assert s['metrics']['remaining_imbalance'] <= g['metrics']['remaining_imbalance']
    s2 = run_dispatch(w, DispatchConfig(vehicles=2, method='sa', iterations=80, multistop=True))
    assert s2['metrics'] == s['metrics']                                 # seeded, deterministic


def test_no_duplicate_pickups_across_vans():
    w = fragments(initial=(6, 0, 0, 0), targets=(0, 2, 2, 2))
    sim = Sim(w, DispatchConfig(vehicles=3, method='greedy', multistop=True), [])
    sim.run()
    ids = [s.id for z in sim.zone_scooters for s in z] + [s.id for v in sim.vans for s in v.cargo]
    assert len(ids) == len(set(ids)) == 6
    assert all(s.reserved is None for s in sim.scooters)                 # no dangling reservations after the run


def test_closure_after_load_replans_the_remaining_stops_without_losing_cargo():
    w = star(initial=(4, 0, 0), targets=(0, 2, 2))
    cfg = DispatchConfig(**MS)
    base = run_dispatch(w, cfg)
    assert base['metrics']['completed'] and len([s for s in base['route_sheets'][0]['stops'] if s['action'] == 'pickup']) == 1
    # road to B is cut for good right after loading: C is still delivered, B stays honestly unmet
    r = run_dispatch(w, cfg, closures=[dict(road_id='b', minute=4, duration=1000)])
    assert conserved(r, 4) and verify_trace(w, cfg, r) == []
    assert not r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None
    assert r['frames'][-1]['stock'][2] == 2 and r['frames'][-1]['trucks'][0]['load'] == 2


def test_unfinished_cargo_never_reports_a_makespan_and_partial_leg_is_physical():
    w = fragments(horizon=14)
    cfg = DispatchConfig(**MS)
    r = run_dispatch(w, cfg)
    assert not r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None
    assert verify_trace(w, cfg, r) == []
    assert r['metrics']['distance_km'] == pytest.approx(sum(x['distance_km'] for x in r['moves']), abs=1e-3)
    assert r['metrics']['vehicle_minutes'] <= 14 + 1e-6


def test_clients_rent_units_between_planning_and_pickup_clamps_without_false_delivery():
    w = fragments(initial=(4, 0, 0, 0), targets=(0, 1, 1, 1))
    w.requests = [[0, 0.5, 5000, 0, 1, 0.1], [1, 0.6, 5000, 0, 1, 0.1]]   # two units leave A before loading ends
    cfg = DispatchConfig(**MS)
    r = run_dispatch(w, cfg)
    assert conserved(r, 4) and r['metrics']['constraint_violations'] == 0
    assert sum(x['quantity'] for x in r['route_sheets'][0]['stops'] if x['action'] == 'pickup') <= 2


@needs_data
@pytest.mark.parametrize('period', ['morning', 'evening'])
def test_real_graph_trace_matches_the_physical_checker(period):
    bundle = json.load(gzip.open(BUNDLE, 'rt'))
    w = make_world(bundle, '2024-06-10', 'task', period, 175, 1, 2026)
    cfg = DispatchConfig(method='sa', iterations=60, multistop=True)
    r = run_dispatch(w, cfg)
    assert verify_trace(w, cfg, r) == []
    assert r['metrics']['constraint_violations'] == 0
    assert any(s['quantity'] > 1 for v in r['route_sheets'] for s in v['stops'] if s['action'] == 'pickup')
    assert not (r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None)


def test_closure_during_a_loaded_leg_replans_through_the_detour_and_completes():
    w = two_zone(initial=(4, 0), targets=(0, 4), horizon=600)
    cfg = DispatchConfig(**MS)
    base = run_dispatch(w, cfg)
    t = base['moves'][0]['departure'] + 1          # the van is on its first edge, loaded
    r = run_dispatch(w, cfg, closures=[dict(road_id='b', minute=t, duration=1000)])
    assert r['metrics']['completed'] and r['metrics']['replans'] >= 1
    assert r['metrics']['distance_km'] > base['metrics']['distance_km']        # the detour is driven, not teleported
    assert verify_trace(w, cfg, r) == [] and conserved(r, 4)


# ---- review fixes: tours never use divert(), reservations are fully released ----------------
def test_cut_off_loaded_tour_waits_instead_of_diverting_and_never_unloads_in_the_wrong_zone():
    w = star(targets=(0, 1, 3))                       # zone C (2) has the larger deficit, B (1) is cut off
    cfg = DispatchConfig(**MS)
    r = run_dispatch(w, cfg, closures=[dict(road_id='b', minute=3, duration=1000)])
    assert not [e for e in r['events'] if e['kind'] == 'diverted']
    assert verify_trace(w, cfg, r) == []              # every stop is where the van physically is
    assert conserved(r, 4) and r['metrics']['constraint_violations'] == 0
    at = {}
    for s in r['route_sheets'][0]['stops']:
        if s['action'] == 'dropoff':
            at[s['zone']] = at.get(s['zone'], 0) + s['quantity']
    assert at.get(1, 0) == 0 or any(m['destination'] == 1 and m['completed'] for m in r['moves'])
    assert not r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None


def test_verify_trace_catches_a_stop_in_a_zone_the_van_never_reached():
    w = star(targets=(0, 1, 3))
    cfg = DispatchConfig(**MS)
    r = run_dispatch(w, cfg)
    r['route_sheets'][0]['stops'][-1]['zone'] = 0     # forge a teleport
    assert any('van is in zone' in b for b in verify_trace(w, cfg, r))


def test_single_job_diversion_still_works_without_multistop():
    w = star()
    r = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy'), closures=[dict(road_id='b', minute=3, duration=1000)])
    assert [e for e in r['events'] if e['kind'] == 'diverted']


def test_first_stop_is_the_preflight_target_not_an_arbitrary_pair():
    w = fragments()
    sim = Sim(w, DispatchConfig(**MS), [])
    van = sim.vans[0]
    pairs = [dict(src=0, dst=1, qty=1), dict(src=0, dst=2, qty=1)]
    sim.net.close({'a'})                              # nothing leaves the depot node 0 ... but zone 0 is the depot itself
    # first stop of pair 1 is zone 3? build an order whose first stop differs from pairs[0]
    sim2 = Sim(fragments(initial=(0, 2, 2, 0), targets=(0, 0, 0, 4)), DispatchConfig(**MS), [])
    sim2.net.close({'d'})                             # zone 3 (node 4) unreachable; zone 1 reachable
    pairs = [dict(src=1, dst=3, qty=1), dict(src=2, dst=3, qty=1)]
    tour = dict(kind='tour', pairs=pairs, stops=[('pick', 1), ('pick', 0), ('drop', 0), ('drop', 1)])
    assert sim2.begin_tour(sim2.vans[0], tour)        # first stop is zone 2 (node 3), reachable
    assert all(s.reserved in (None, 0) for s in sim2.scooters)


def test_abort_releases_every_reservation_including_topped_up_units():
    # B holds 4 units; clients take the unreserved ones and one reserved unit, a returning ride supplies a
    # replacement that the van tops up; after the van delivers, the next (empty) leg is cut and the tour aborts.
    w = star(initial=(0, 4, 2), targets=(2, 0, 0))
    w.requests = [[0, 0.05, 5, 2, 1, 0.1],            # C -> B, returns at 5.05
                  [1, 1.0, 5000, 1, 2, 0.1], [2, 1.1, 5000, 1, 2, 0.1], [3, 1.2, 5000, 1, 2, 0.1]]
    cfg = DispatchConfig(**MS)
    sim = Sim(w, cfg, [dict(road_id='c', minute=40, duration=5000)])
    pairs = [dict(src=1, dst=0, qty=2), dict(src=2, dst=0, qty=1)]
    tour = dict(kind='tour', pairs=pairs, stops=[('pick', 0), ('drop', 0), ('pick', 1), ('drop', 1)])
    assert sim.begin_tour(sim.vans[0], tour)
    r = sim.run()
    assert sim.vans[0].job is None or sim.vans[0].status == 'blocked'
    assert all(s.reserved is None for s in sim.scooters if not sim.vans[0].job)
    assert conserved(r, 6)


def test_reviewer_repro_fragments_cut_road_d_no_teleport_no_false_completion():
    w = fragments()
    cfg = DispatchConfig(**MS)
    r = run_dispatch(w, cfg, closures=[dict(road_id='d', minute=3, duration=1000)])
    assert not [e for e in r['events'] if e['kind'] == 'diverted']
    assert verify_trace(w, cfg, r) == []
    assert r['frames'][-1]['stock'][3] == 0                      # zone 3 (node 4) is cut off: nothing arrives
    assert not r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None
    assert conserved(r, 4)


def test_multistop_sa_cools_the_temperature_like_the_single_trip_planner(monkeypatch):
    """Toy: two feasible pairs but one pair per outing, so greedy takes the cheaper pair and every swap is worse by the
    same amount. With a rejected swap each time, the acceptance exponent delta/T must become more negative as T cools."""
    import math as real_math
    import random as real_random
    import backend.dispatch as dispatch
    w = star(initial=(2, 0, 0), targets=(0, 1, 1))
    w.distances = [[0, 6, 12], [6, 0, 6], [12, 6, 0]]            # (A->B) is cheaper than (A->C)
    cfg = DispatchConfig(vehicles=1, method='sa', iterations=40, multistop=True, tour_pairs=1)
    sim = Sim(w, cfg, [])
    sim.targets, sim.epoch = w.target_schedule[0][1], 1

    class Rng:                                                   # swap pair 0/1 every time; acceptance draw 0.99
        def __init__(self, *a):
            self.draws = 0

        def sample(self, population, k):
            return [0, 1]

        def random(self):
            self.draws += 1
            return 0.0 if self.draws % 2 else 0.99

    exps, real_exp = [], real_math.exp
    monkeypatch.setattr(real_random, 'Random', Rng)
    monkeypatch.setattr(dispatch.math, 'exp', lambda x: exps.append(x) or real_exp(x))
    plan = sim.plan(sim.vans)
    monkeypatch.undo()
    assert plan[0][0]['pairs'][0]['dst'] == 1                    # the cheaper pair is still the plan (all swaps rejected)
    assert len(exps) == 40 and all(x < 0 for x in exps)
    assert all(b < a - 1e-9 for a, b in zip(exps, exps[1:]))     # same worsening, falling T -> ever more negative
    assert exps[-1] / exps[0] > 1.5                              # cooled substantially over 40 iterations
