"""Hard capacity of multistop outings under recovery reordering (independent Opus follow-up HIGH on cddf4ab).

Every pickup must fit in the van BEFORE the physical loading, also after recovery reordered the remaining stops and
for several pickups in one zone that share one remaining-capacity budget."""
import pytest

from backend.dispatch import DispatchConfig, Sim, World, run_dispatch
from backend.dispatch_routes import verify_trace
from tests.test_dispatch_tour_recovery import dropped
from tests.test_dispatch_reliability import conserved


def spokes(stock, targets, horizon=600, n=6):
    """Hub node 0 and `n` spoke zones (zone i on node i+1, road 'ri'), 3 km each; zone 0 is the depot."""
    def edge(u, v, rid):
        return [u, v, 3, [[-93 + u * .01, 45 + v * .001], [-93 + v * .01, 45 + u * .001]], rid, 0]
    edges = []
    for i in range(n):
        edges += [edge(0, i + 1, f'r{i}'), edge(i + 1, 0, f'r{i}')]
    nodes = [[-93, 45]] + [[-93 + (i + 1) * .01, 45] for i in range(n)]
    dist = [[0 if i == j else 6 for j in range(n)] for i in range(n)]
    return World(graph=dict(nodes=nodes, edges=edges), zone_nodes=list(range(1, n + 1)), distances=dist,
                 initial=list(stock), target_schedule=[(0, list(targets))], depot=0, horizon=horizon)


def opus_world():
    # zones: 0=A 1=A' 2=B 3=B' 4=Z 5=Z'
    return spokes((5, 0, 8, 0, 3, 0), (0, 5, 0, 8, 0, 3))


OPUS_PAIRS = [dict(src=0, dst=1, qty=5), dict(src=2, dst=3, qty=8), dict(src=4, dst=5, qty=3)]
OPUS_STOPS = [('pick', 0), ('drop', 0), ('pick', 1), ('drop', 1), ('pick', 2), ('drop', 2)]
OPUS_CLOSURE = [dict(road_id='r1', minute=3, duration=12)]               # the road to A' is closed 3..15


def run_manual(w, pairs, stops, closures=(), **kw):
    cfg = DispatchConfig(vehicles=1, method='none', multistop=True, **kw)
    sim = Sim(w, cfg, list(closures))
    assert sim.begin_tour(sim.vans[0], dict(kind='tour', pairs=[dict(p) for p in pairs], stops=list(stops)))
    return cfg, sim, sim.run()


def loads(r):
    out, load = [], 0
    for s in r['route_sheets'][0]['stops']:
        load += s['quantity'] if s['action'] == 'pickup' else -s['quantity']
        out.append(load)
    return out


def test_opus_repro_recovery_reordering_never_overloads_the_van():
    w = opus_world()
    cfg, sim, r = run_manual(w, OPUS_PAIRS, OPUS_STOPS, OPUS_CLOSURE)
    assert max(loads(r)) <= 10 and min(loads(r)) >= 0                          # EVERY stop, not 5-minute frames
    assert r['metrics']['constraint_violations'] == 0 and sim.violations == 0
    assert verify_trace(w, cfg, r) == [] and conserved(r, 16)
    assert all(len(f['trucks']) and f['trucks'][0]['load'] <= 10 for f in r['frames'])
    assert all(s.reserved is None for s in sim.scooters)


def test_opus_repro_still_delivers_everything_it_can_and_finishes_honestly():
    w = opus_world()
    cfg, sim, r = run_manual(w, OPUS_PAIRS, OPUS_STOPS, OPUS_CLOSURE)
    assert dropped(r) == {1: 5, 3: 8, 5: 3}                                    # the closure ends at 15: all delivered
    assert r['metrics']['completed'] and r['metrics']['remaining_imbalance'] == 0
    assert r['metrics']['makespan_minutes'] == pytest.approx(max(s['minute'] for s in r['route_sheets'][0]['stops']
                                                                if s['action'] == 'dropoff'))


def test_opus_repro_passes_the_independent_physical_replay_too():
    from tests.test_dispatch_opus_review import physical
    w = opus_world()
    cfg, sim, r = run_manual(w, OPUS_PAIRS, OPUS_STOPS, OPUS_CLOSURE)
    assert physical(w, cfg, r, OPUS_CLOSURE) == []


def test_pickups_in_one_zone_share_one_remaining_capacity_budget():
    # van already carries 6; the two pickups at Z (3+3) each fit alone (6+3<=10) but not together (12)
    w = spokes((6, 0, 6, 0, 0, 0), (0, 6, 0, 3, 0, 3))
    pairs = [dict(src=0, dst=1, qty=6), dict(src=2, dst=3, qty=3), dict(src=2, dst=5, qty=3)]
    stops = [('pick', 0), ('pick', 1), ('pick', 2), ('drop', 0), ('drop', 1), ('drop', 2)]
    cfg, sim, r = run_manual(w, pairs, stops)
    assert max(loads(r)) <= 10 and sim.violations == 0 and verify_trace(w, cfg, r) == []
    assert dropped(r) == {1: 6, 3: 3, 5: 3} and r['metrics']['completed'] and conserved(r, 12)


def test_pickups_that_cannot_wait_are_clamped_to_the_free_budget_and_the_rest_is_released():
    w = spokes((2, 0, 3, 0), (0, 2, 0, 3), n=4)
    pairs = [dict(src=0, dst=1, qty=2), dict(src=2, dst=3, qty=3, postponed=True)]     # already postponed once
    stops = [('pick', 0), ('pick', 1), ('drop', 0), ('drop', 1)]
    cfg, sim, r = run_manual(w, pairs, stops, capacity=4)
    assert max(loads(r)) <= 4 and sim.violations == 0 and verify_trace(w, cfg, r) == []
    assert dropped(r) == {1: 2, 3: 2}                          # only what fitted is delivered, no phantom unit
    assert r['frames'][-1]['stock'] == [0, 2, 1, 2] and conserved(r, 5)
    assert all(s.reserved is None for s in sim.scooters)       # the unit that did not fit is free again
    assert not r['metrics']['completed'] and r['metrics']['remaining_imbalance'] == 1


def test_a_postponed_pickup_waits_honestly_when_the_load_aboard_cannot_be_delivered():
    w = spokes((2, 0, 3, 0), (0, 2, 0, 3), n=4)
    pairs = [dict(src=0, dst=1, qty=2), dict(src=2, dst=3, qty=3)]
    stops = [('pick', 0), ('pick', 1), ('drop', 0), ('drop', 1)]
    cfg, sim, r = run_manual(w, pairs, stops, closures=[dict(road_id='r1', minute=1, duration=5000)], capacity=4)
    assert max(loads(r)) <= 4 and sim.violations == 0 and verify_trace(w, cfg, r) == []
    assert r['frames'][-1]['trucks'][0]['load'] == 2 and conserved(r, 5)
    assert not r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None


def test_repeated_closures_and_reopenings_keep_every_stop_within_capacity():
    w = opus_world()
    cl = [dict(road_id='r1', minute=3, duration=12), dict(road_id='r3', minute=30, duration=25),
          dict(road_id='r1', minute=60, duration=20), dict(road_id='r5', minute=70, duration=40)]
    cfg, sim, r = run_manual(w, OPUS_PAIRS, OPUS_STOPS, cl)
    assert max(loads(r)) <= 10 and sim.violations == 0 and verify_trace(w, cfg, r) == []
    assert conserved(r, 16) and r['metrics']['completed'] and dropped(r) == {1: 5, 3: 8, 5: 3}


def test_partial_horizon_reports_no_makespan_and_never_exceeds_capacity():
    w = opus_world()
    w.horizon = 45
    cfg, sim, r = run_manual(w, OPUS_PAIRS, OPUS_STOPS, OPUS_CLOSURE)
    assert max(loads(r), default=0) <= 10 and verify_trace(w, cfg, r) == [] and conserved(r, 16)
    assert not r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None
