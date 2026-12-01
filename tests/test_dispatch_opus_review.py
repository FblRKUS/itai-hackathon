"""QA-06: independent Opus review of the optional multistop executor, Carbon fixes and verify_trace (base da9380b).

`physical()` below is an independent replay of a task-mode result on the road graph: every segment must be a real
directed edge leaving the van's current node, driven in the edge time at its departure traffic level, never entered
while its road is closed; stops happen at the zone node where the van stands, at least one stop long; per-zone stock is
replayed from the stop ledger and must match the last frame, remaining_imbalance/completed/makespan are recomputed.
It reads only the result and the World (no planner/executor code). Report: docs/review-dispatch-opus.md.
The strict xfail markers of the open defects (H-1, M-1, M-2) were removed after the fixes (REL-04 recovery, edge-level verify_trace);
the `closed` forgery now passes the scenario closures explicitly because that trace carries no closure event."""
import copy
import gzip
import json
import random

import pytest

from backend.dispatch import DispatchConfig, Sim, make_world, run_dispatch
from backend.dispatch_routes import verify_trace
from backend.routing import traffic_level
from tests.test_dispatch_model import BUNDLE, needs_data
from tests.test_dispatch_multistop import fragments
from tests.test_dispatch_reliability import conserved, star

TOL = 2e-3


def physical(w, cfg, r, closures=()):
    bad, nodes = [], w.graph['nodes']
    out = {}
    for a, b, km, coords, rid, sens in w.graph['edges']:
        out.setdefault(a, []).append((b, km, coords, rid, sens))
    offset = (w.start_hour - 7) * 60
    horizon = w.horizon

    def closed(rid, t):
        return any(c['road_id'] == rid and c['minute'] + TOL < t < c['minute'] + c['duration'] - TOL for c in closures)

    def minutes(km, sens, t):
        return [km / cfg.speed_kmh * 60 * (1 + sens * (traffic_level(x + offset) - 1)) for x in (t - TOL, t, t + TOL)]

    depot = w.zone_nodes[w.depot]
    ledger = []
    for sheet in r['route_sheets']:
        vid = sheet['truck_id']
        cur, clock, timeline = depot, 0.0, []       # timeline: (dep, arr, from_node, to_node)
        km_total = 0.0
        for mv in sorted((m for m in r['moves'] if m['truck_id'] == vid), key=lambda m: m['id']):
            if mv['path'][0] != nodes[cur]:
                bad.append(f'van {vid} move {mv["id"]}: starts at {mv["path"][0]} not at node {cur}')
            if len(mv['roads']) != len(mv['segments']):
                bad.append(f'van {vid} move {mv["id"]}: roads/segments length differ')
            km_move = 0.0
            for rid, seg in zip(mv['roads'], mv['segments']):
                hit = [e for e in out.get(cur, []) if e[3] == rid and e[2] == seg['path']]
                if not hit:
                    bad.append(f'van {vid} move {mv["id"]}: segment {rid} is not an edge leaving node {cur}')
                    break
                b, km, _, _, sens = hit[0]
                if seg['departure'] < clock - TOL:
                    bad.append(f'van {vid} move {mv["id"]}: segment overlaps the previous one')
                if not any(abs(seg['arrival'] - seg['departure'] - x) < 2 * TOL for x in minutes(km, sens, seg['departure'])):
                    bad.append(f'van {vid} move {mv["id"]}: edge {rid} driven in {seg["arrival"] - seg["departure"]:.3f} min')
                if closed(rid, seg['departure']):
                    bad.append(f'van {vid} move {mv["id"]}: entered closed road {rid} at {seg["departure"]}')
                if seg['arrival'] <= horizon + TOL:
                    km_move += km
                else:
                    km_move += km * (horizon - seg['departure']) / (seg['arrival'] - seg['departure'])
                timeline.append((seg['departure'], seg['arrival'], cur, b))
                clock, cur = seg['arrival'], b
            if abs(km_move - mv['distance_km']) > 1e-2:
                bad.append(f'van {vid} move {mv["id"]}: distance {mv["distance_km"]} but edges give {km_move:.4f}')
            km_total += km_move
            if mv['completed'] and cur != w.zone_nodes[mv['destination']]:
                bad.append(f'van {vid} move {mv["id"]}: completed at node {cur}, not in zone {mv["destination"]}')
        if abs(km_total - sheet['distance_km']) > 1e-2:
            bad.append(f'van {vid}: sheet distance {sheet["distance_km"]} != edges {km_total:.4f}')
        load, last_event = 0, 0.0
        for st in sheet['stops']:
            t = st['minute']
            if any(d + TOL < t < a - TOL for d, a, _, _ in timeline):
                bad.append(f'van {vid}: {st["action"]} at {t} while driving')
            before = [x for x in timeline if x[1] <= t + TOL]
            node = before[-1][3] if before else depot
            if st['action'] in ('pickup', 'dropoff'):
                if node != w.zone_nodes[st['zone']]:
                    bad.append(f'van {vid}: {st["action"]} in zone {st["zone"]} at {t} but van is at node {node}')
                arrived = before[-1][1] if before else 0.0
                if t + TOL < max(arrived, last_event) + cfg.stop_minutes:
                    bad.append(f'van {vid}: {st["action"]} at {t} shorter than one stop')
                last_event = t
                load += st['quantity'] if st['action'] == 'pickup' else -st['quantity']
                if not 0 <= load <= cfg.capacity:
                    bad.append(f'van {vid}: load {load} at {t}')
                ledger.append((t, 1 if st['action'] == 'dropoff' else 0, st['zone'],
                               st['quantity'] if st['action'] == 'dropoff' else -st['quantity']))
        if load != r['frames'][-1]['trucks'][vid]['load']:
            bad.append(f'van {vid}: final load {r["frames"][-1]["trucks"][vid]["load"]} != ledger {load}')
    stock = list(r['frames'][0]['stock'])
    if stock != list(w.initial):
        bad.append('first frame stock differs from the initial stock')
    for t, _, z, dq in sorted(ledger, key=lambda x: (x[0], -x[1])):
        stock[z] += dq
        if stock[z] < 0:
            bad.append(f'zone {z} stock negative at {t}')
    if stock != r['frames'][-1]['stock']:
        bad.append('per-zone stock replay differs from the last frame')
    targets = w.target_schedule[0][1]
    rem = sum(max(0, t - s) for t, s in zip(targets, stock))
    m = r['metrics']
    if rem != m['remaining_imbalance']:
        bad.append(f'remaining_imbalance {m["remaining_imbalance"]} != replay {rem}')
    aboard = r['frames'][-1]['in_vans']
    if m['completed'] != (rem == 0 and aboard == 0):
        bad.append('completed flag inconsistent with the replay')
    drops = [t for t, kind, _, _ in ledger if kind == 1]
    if m['completed'] and abs((m['makespan_minutes'] or 0) - (max(drops) if drops else 0.0)) > 1e-2:
        bad.append('makespan is not the last drop')
    if not m['completed'] and m['makespan_minutes'] is not None:
        bad.append('makespan for unfinished run')
    if abs(sum(s['distance_km'] for s in r['route_sheets']) - m['distance_km']) > 1e-2:
        bad.append('total distance != sum of sheets')
    return bad


def bundle():
    return json.load(gzip.open(BUNDLE, 'rt'))


def isolating_closures(w, zones, minute, duration):
    """Close every road incident to the zone nodes: the zones become unreachable (both directions)."""
    roads = sorted({e[4] for e in w.graph['edges'] for z in zones if w.zone_nodes[z] in (e[0], e[1])})
    return [dict(road_id=x, minute=minute, duration=duration) for x in roads]


# ---- independent physical replay: sanity on valid runs --------------------------------------------------
@needs_data
@pytest.mark.parametrize('period', ['morning', 'evening'])
@pytest.mark.parametrize('multistop', [False, True])
def test_physical_replay_accepts_real_graph_runs_with_and_without_isolating_closures(period, multistop):
    b = bundle()
    w = make_world(b, '2024-06-11', 'task', period, 175, 1, 2027)
    cfg = DispatchConfig(method='sa', iterations=40, multistop=multistop)
    r = run_dispatch(w, cfg)
    assert physical(w, cfg, r) == [] and verify_trace(w, cfg, r) == []
    rng = random.Random(f'{period}:{multistop}')
    cl = isolating_closures(w, rng.sample(range(len(w.zone_nodes)), 2), 20, 90)
    r = run_dispatch(w, cfg, cl)
    assert physical(w, cfg, r, cl) == [] and r['metrics']['constraint_violations'] == 0


def test_physical_replay_rejects_forged_traces():
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy')
    base = run_dispatch(w, cfg)
    assert physical(w, cfg, base) == []
    fast = copy.deepcopy(base)                   # time compression: every edge driven twice as fast
    for m in fast['moves']:
        for s in m['segments']:
            s['arrival'] = s['departure'] + (s['arrival'] - s['departure']) / 2
    assert any('driven in' in x for x in physical(w, cfg, fast))
    closed = [dict(road_id='b', minute=0, duration=1000)]   # the same route is illegal under a closure of b
    assert any('closed road b' in x for x in physical(w, cfg, base, closed))
    cut = fragments()
    cl = [dict(road_id='d', minute=0, duration=1000)]
    honest = run_dispatch(cut, cfg, cl)
    assert not honest['metrics']['completed'] and physical(cut, cfg, honest, cl) == []
    forged = copy.deepcopy(honest)               # claim completion although zone 3 never got its unit
    forged['metrics'].update(completed=True, remaining_imbalance=0, makespan_minutes=max(
        s['minute'] for s in forged['route_sheets'][0]['stops'] if s['action'] == 'dropoff'))
    assert physical(cut, cfg, forged, cl)
    teleport = copy.deepcopy(base)               # unload in a zone the van never reached
    teleport['route_sheets'][0]['stops'][1]['zone'] = 2
    assert physical(w, cfg, teleport)


@pytest.mark.parametrize('forgery', ['time', 'closed', 'completed'])
def test_verify_trace_should_reject_physically_invalid_traces(forgery):
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy')
    r = run_dispatch(w, cfg)
    if forgery == 'time':
        for m in r['moves']:
            for s in m['segments']:
                s['arrival'] = s['departure'] + (s['arrival'] - s['departure']) / 2
            if m['arrival'] is not None:
                m['arrival'] = m['segments'][-1]['arrival'] if m['segments'] else m['arrival']
        bad = verify_trace(w, cfg, r)
    elif forgery == 'closed':                   # verify_trace has no closure input at all
        cl = [dict(road_id='b', minute=0, duration=1000)]   # the trace carries no closure event: pass the scenario closures
        assert physical(w, cfg, r, cl)
        bad = verify_trace(w, cfg, r, closures=cl)
    else:
        w = fragments()
        cl = [dict(road_id='d', minute=0, duration=1000)]
        r = run_dispatch(w, cfg, cl)
        r['metrics'].update(completed=True, remaining_imbalance=0, makespan_minutes=max(
            s['minute'] for s in r['route_sheets'][0]['stops'] if s['action'] == 'dropoff'))
        bad = verify_trace(w, cfg, r)
    assert bad


# ---- OPEN defect: verify_trace false positive after an aborted empty leg (default single-trip mode) --------
def test_verify_trace_accepts_a_valid_trace_with_an_aborted_empty_leg():
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy')
    cl = [dict(road_id='b', minute=1, duration=1000)]   # B is cut while the van drives there empty
    r = run_dispatch(w, cfg, cl)
    assert r['moves'][0]['arrival'] is None and not r['moves'][0]['completed']
    assert physical(w, cfg, r, cl) == []                 # the trace is physically valid
    assert verify_trace(w, cfg, r) == []


# ---- OPEN High (optional multistop): a loaded outing freezes at an unreachable stop ------------------------
def test_multistop_does_not_load_for_an_already_cut_off_zone_or_freeze_reachable_drops():
    w = fragments()
    cl = [dict(road_id='d', minute=0, duration=1000)]   # zone 3 (node 4) is cut off before the first decision
    single = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy'), cl)
    cfg = DispatchConfig(vehicles=1, method='greedy', multistop=True)
    multi = run_dispatch(w, cfg, cl)
    assert physical(w, cfg, multi, cl) == [] and conserved(multi, 4)   # honest and physical, but ...
    assert single['metrics']['remaining_imbalance'] == 1
    assert multi['metrics']['remaining_imbalance'] <= single['metrics']['remaining_imbalance']   # actual: 3
    assert multi['frames'][-1]['trucks'][0]['status'] != 'blocked'                              # actual: blocked, load 3


@needs_data
def test_real_graph_multistop_is_not_worse_than_single_trip_under_a_known_isolating_closure():
    b = bundle()
    w = make_world(b, '2024-06-10', 'task', 'morning', 175, 1, 2026)
    cl = [dict(road_id='15459', minute=0, duration=1000)]
    single = run_dispatch(w, DispatchConfig(method='sa', iterations=200), cl)
    cfg = DispatchConfig(method='sa', iterations=200, multistop=True)
    sim = Sim(w, cfg, cl)
    multi = sim.run()
    assert physical(w, cfg, multi, cl) == []
    frozen = [v.id for v in sim.vans if v.status == 'blocked' and v.cargo]
    assert frozen == []                                                   # actual: vans 0 and 1, 2 units each
    assert multi['metrics']['remaining_imbalance'] <= single['metrics']['remaining_imbalance']   # actual: 26 vs 7


# ---- default behaviour: the public API never activates the prototype --------------------------------------
@needs_data
def test_public_api_rejects_multistop_fields_and_always_runs_single_trip(monkeypatch):
    from fastapi.testclient import TestClient
    from backend import dispatch_api
    from backend.api import app
    client = TestClient(app)
    for extra in (dict(multistop=True), dict(multistop=False), dict(tour_pairs=6)):
        assert client.post('/api/dispatch/run', json=dict(date='2024-06-10', iterations=20, **extra)).status_code == 422
    seen = []
    real = dispatch_api.run_dispatch
    monkeypatch.setattr(dispatch_api, 'run_dispatch', lambda w, c, cl=None: seen.append(c) or real(w, c, cl))
    dispatch_api.calculate.cache_clear()
    r = client.post('/api/dispatch/run', json=dict(date='2024-06-11', iterations=20, seed=7))
    dispatch_api.calculate.cache_clear()
    assert r.status_code == 200 and [c.method for c in seen] == ['none', 'greedy', 'sa']
    assert all(c.multistop is False and c.tour_pairs == 6 for c in seen)


# ==== Follow-up review of the fixes on cddf4ab (docs/review-dispatch-opus-followup.md) ==================================
def spokes(n_spokes, initial, targets, horizon=600):
    """Depot node 0 -a- hub node 1; zone k (1..n) sits on node k+1 behind road 'r{k}'; every road 3 km both ways."""
    from backend.dispatch import World

    def edge(u, v, rid, km=3):
        return [u, v, km, [[-93 + u * .01, 45 + v * .001], [-93 + v * .01, 45 + u * .001]], rid, 0]
    edges = []
    for u, v, rid in [(0, 1, 'a')] + [(1, k + 1, f'r{k}') for k in range(1, n_spokes + 1)]:
        edges += [edge(u, v, rid), edge(v, u, rid)]
    n = n_spokes + 1
    return World(graph=dict(nodes=[[-93 + i * .01, 45 + (i % 3) * .01] for i in range(n + 1)], edges=edges),
                 zone_nodes=[0] + [k + 1 for k in range(1, n)],
                 distances=[[0 if i == j else 6 for j in range(n)] for i in range(n)], initial=list(initial),
                 target_schedule=[(0, list(targets))], depot=0, horizon=horizon)


def test_fixed_h1_loaded_tour_skips_a_cut_drop_serves_the_others_and_returns_after_reopening():
    w = fragments()
    cfg = DispatchConfig(vehicles=1, method='greedy', multistop=True)
    cl = [dict(road_id='b', minute=3, duration=60)]           # zone 1 (node 2) cut right after loading, reopens at 63
    sim = Sim(w, cfg, cl)
    r = sim.run()
    assert physical(w, cfg, r, cl) == [] and verify_trace(w, cfg, r, closures=cl) == []
    assert r['metrics']['completed'] and r['metrics']['remaining_imbalance'] == 0
    drops = [(s['minute'], s['zone']) for s in r['route_sheets'][0]['stops'] if s['action'] == 'dropoff']
    assert [z for _, z in drops][-1] == 1 and all(t >= 63 for t, z in drops if z == 1)     # served after reopening
    assert sum(e['kind'] == 'unreachable' for e in r['events']) <= 2
    assert all(s.reserved is None for s in sim.scooters)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='OPEN (followup H-2): tour_recover moves a pickup forward '
                   'when it fits NOW, the rest of the original order is then loaded without a capacity re-check')
def test_recovery_reorder_never_exceeds_capacity_after_a_reopening():
    w = spokes(5, initial=(5, 0, 8, 0, 3, 0), targets=(0, 5, 0, 8, 0, 3))
    cfg = DispatchConfig(vehicles=1, method='greedy', multistop=True)
    cl = [dict(road_id='r1', minute=3, duration=12)]          # the first drop (zone 1) is cut 3..15
    sim = Sim(w, cfg, cl)
    pairs = [dict(src=0, dst=1, qty=5), dict(src=2, dst=3, qty=8), dict(src=4, dst=5, qty=3)]
    stops = [('pick', 0), ('drop', 0), ('pick', 1), ('drop', 1), ('pick', 2), ('drop', 2)]   # planner-feasible, peak 8
    assert sim.begin_tour(sim.vans[0], dict(kind='tour', pairs=pairs, stops=stops))
    r = sim.run()
    load, peak = 0, 0
    for s in r['route_sheets'][0]['stops']:
        load += s['quantity'] if s['action'] == 'pickup' else -s['quantity']
        peak = max(peak, load)
    assert peak <= cfg.capacity and r['metrics']['constraint_violations'] == 0   # actual: peak 11, 5 violations


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='OPEN (followup M-3): begin_tour records a van-specific '
                   'failure (van node -> src) as the global key (zone, src, dst): a trapped van poisons pairs for all vans')
def test_a_trapped_van_does_not_blacklist_pairs_that_another_van_can_serve():
    w = spokes(3, initial=(0, 2, 0, 0), targets=(0, 0, 2, 0))
    w.distances[3][1] = w.distances[1][3] = 0.5                # the static matrix makes the trapped van look closest
    cl = [dict(road_id='r3', minute=0, duration=1000)]
    out = {}
    for ms in (False, True):
        cfg = DispatchConfig(vehicles=2, method='greedy', multistop=ms)
        sim = Sim(w, cfg, cl)
        sim.vans[0].node, sim.vans[0].zone = w.zone_nodes[3], 3   # van 0 stands in zone 3, cut off by r3
        out[ms] = sim.run()['metrics']['remaining_imbalance']
    assert out[False] == 0
    assert out[True] <= out[False]                                # actual: 2 (van 1 never gets pair 1->2)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='OPEN (followup M-4): verify_trace has no horizon bound: '
                   'stops/arrivals after the horizon (and negative partial km) certify a completion that never happened')
def test_verify_trace_rejects_work_after_the_horizon():
    cfg = DispatchConfig(vehicles=1, method='greedy', multistop=True)
    short = fragments(horizon=30)
    assert verify_trace(short, cfg, run_dispatch(short, cfg)) == []          # honest: unfinished at 30
    forged = run_dispatch(fragments(horizon=600), cfg)                        # finishes at 41.5
    roads = {e[4]: e[2] for e in short.graph['edges']}
    for m in forged['moves']:                                                 # distances recomputed the verifier's way
        m['distance_km'] = sum(roads[rid] if s['arrival'] <= 30 else roads[rid] * (30 - s['departure']) /
                               (s['arrival'] - s['departure']) for rid, s in zip(m['roads'], m['segments']))
    forged['route_sheets'][0]['distance_km'] = forged['metrics']['distance_km'] = sum(m['distance_km'] for m in forged['moves'])
    assert forged['metrics']['completed'] and forged['metrics']['makespan_minutes'] > 30
    assert verify_trace(short, cfg, forged)                                   # actual: [] (accepted)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='OPEN (followup L-3/L-4): stop length checked only against '
                   'stop_minutes (not stop + handling x quantity); an unknown truck id raises IndexError instead of a violation')
@pytest.mark.parametrize('forgery', ['handling', 'truck_id'])
def test_verify_trace_rejects_short_handling_and_unknown_truck_ids(forgery):
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy')
    r = run_dispatch(w, cfg)
    if forgery == 'handling':                     # 2 units need 1 + 0.25 x 2 = 1.5 min, forged to 1.0
        r['route_sheets'][0]['stops'][0]['minute'] = r['moves'][0]['arrival'] + 1.0
    else:
        r['route_sheets'][0]['truck_id'] = 5
    try:
        bad = verify_trace(w, cfg, r)
    except Exception as error:                    # a malformed trace must be reported, not crash the checker
        bad, crashed = [repr(error)], True
    else:
        crashed = False
    assert bad and not crashed
