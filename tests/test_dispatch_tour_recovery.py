"""REL-04: multistop outings under closures - no pairs planned into cut-off zones, recovery of loaded outings,
no frozen cargo while other planned receivers are reachable, honest waiting/completion (Opus review of 388b41d)."""
import copy
import json
from pathlib import Path

import pytest

from backend.dispatch import DispatchConfig, Sim, make_world, run_dispatch
from backend.dispatch_routes import verify_trace
from tests.test_dispatch_multistop import MS, fragments
from tests.test_dispatch_reliability import conserved

RUNS = Path(__file__).resolve().parents[1] / 'data/processed/dispatch-multistop/runs.json'


def manual(w, pairs, stops, closures=(), **kw):
    """Run one hand-built outing on the physical executor (no planner)."""
    cfg = DispatchConfig(vehicles=1, method='none', multistop=True, **kw)
    sim = Sim(w, cfg, list(closures))
    assert sim.begin_tour(sim.vans[0], dict(kind='tour', pairs=pairs, stops=stops))
    return cfg, sim, sim.run()


def dropped(r):
    out = {}
    for s in r['route_sheets'][0]['stops']:
        if s['action'] == 'dropoff':
            out[s['zone']] = out.get(s['zone'], 0) + s['quantity']
    return out


# ---- planning: nothing is reserved or loaded for a pair that is already cut off ----------------
def test_pair_to_a_cut_off_zone_is_not_loaded_when_the_outing_starts():
    w = fragments()                                     # A holds 4, targets 1 each in B, C, D
    cfg = DispatchConfig(**MS)
    r = run_dispatch(w, cfg, closures=[dict(road_id='d', minute=0, duration=1000)])   # zone D (node 4) is cut off
    single = run_dispatch(w, DispatchConfig(vehicles=1, method='greedy'),
                          closures=[dict(road_id='d', minute=0, duration=1000)])
    assert verify_trace(w, cfg, r) == [] and conserved(r, 4)
    assert r['frames'][-1]['trucks'][0]['load'] == 0                          # nothing frozen on the van
    assert r['metrics']['remaining_imbalance'] <= single['metrics']['remaining_imbalance'] == 1
    assert r['metrics']['distance_km'] > 0 and dropped(r) == {1: 1, 2: 1}


def test_preflight_cancels_pairs_whose_source_or_destination_is_unreachable_without_reservations():
    w = fragments(initial=(2, 2, 0, 0), targets=(0, 0, 2, 2))
    cfg = DispatchConfig(vehicles=1, method='none', multistop=True)
    sim = Sim(w, cfg, [])
    sim.net.close({'d', 'b'})                           # D and B are both cut off from the hub
    pairs = [dict(src=1, dst=2, qty=2), dict(src=0, dst=3, qty=2), dict(src=0, dst=2, qty=1)]
    tour = dict(kind='tour', pairs=pairs, stops=[('pick', 0), ('pick', 1), ('pick', 2), ('drop', 0), ('drop', 1), ('drop', 2)])
    assert sim.begin_tour(sim.vans[0], tour)
    job = sim.vans[0].job
    assert [p['qty'] for p in job['pairs']] == [0, 0, 1]                   # only the reachable pair stays
    assert sum(1 for s in sim.scooters if s.reserved == 0) == 1


# ---- execution: recovery during the outing -----------------------------------------------------
def test_loaded_outing_cancels_an_unloaded_pickup_that_was_cut_and_delivers_what_it_carries():
    w = fragments(initial=(2, 2, 0, 0), targets=(0, 2, 2, 0))
    pairs = [dict(src=0, dst=2, qty=2), dict(src=1, dst=3, qty=2)]
    stops = [('pick', 0), ('pick', 1), ('drop', 0), ('drop', 1)]
    cfg, sim, r = manual(w, pairs, stops, closures=[dict(road_id='b', minute=3, duration=1000)])   # B cut after loading at A
    assert verify_trace(w, cfg, r) == [] and conserved(r, 4)
    assert dropped(r) == {2: 2}                                            # the carried units reach their planned receiver
    assert r['frames'][-1]['stock'] == [0, 2, 2, 0] and r['frames'][-1]['trucks'][0]['load'] == 0
    assert all(s.reserved is None for s in sim.scooters)                  # the cancelled pickup released its units
    assert r['metrics']['completed'] and r['metrics']['makespan_minutes'] == pytest.approx(dropped_time(r))
    assert not [e for e in r['events'] if e['kind'] == 'diverted']


def dropped_time(r):
    return max(s['minute'] for s in r['route_sheets'][0]['stops'] if s['action'] == 'dropoff')


def test_first_drop_blocked_but_a_later_drop_is_reachable_then_reopening_finishes_honestly():
    w = fragments(initial=(3, 0, 0, 0), targets=(0, 0, 2, 1))
    pairs = [dict(src=0, dst=2, qty=2), dict(src=0, dst=3, qty=1)]
    stops = [('pick', 0), ('pick', 1), ('drop', 0), ('drop', 1)]
    cut = [dict(road_id='c', minute=3, duration=1000)]                     # zone C (node 3) is cut off for good
    cfg, sim, r = manual(w, pairs, stops, closures=cut)
    assert verify_trace(w, cfg, r) == [] and conserved(r, 3)
    assert dropped(r) == {3: 1}                                            # D served, C's units stay aboard
    assert r['frames'][-1]['trucks'][0]['load'] == 2 and r['frames'][-1]['trucks'][0]['status'] == 'blocked'
    assert not r['metrics']['completed'] and r['metrics']['makespan_minutes'] is None
    n = [e['kind'] for e in r['events']].count('unreachable')              # one per blocking episode, no spam
    assert n == 2
    noise = cut + [dict(road_id='b', minute=20, duration=5), dict(road_id='b', minute=30, duration=5)]
    _, _, r2 = manual(w, pairs, stops, closures=noise)
    assert [e['kind'] for e in r2['events']].count('unreachable') == n     # unrelated open/close does not repeat it
    cfg, sim, r = manual(w, pairs, stops, closures=[dict(road_id='c', minute=3, duration=60)])
    assert verify_trace(w, cfg, r) == [] and dropped(r) == {3: 1, 2: 2}
    assert r['metrics']['completed'] and r['metrics']['makespan_minutes'] >= 63 and conserved(r, 3)


def test_everything_cut_then_reopened_resumes_with_cargo_kept():
    w = fragments(initial=(2, 0, 0, 0), targets=(0, 1, 1, 0))
    pairs = [dict(src=0, dst=1, qty=1), dict(src=0, dst=2, qty=1)]
    stops = [('pick', 0), ('pick', 1), ('drop', 0), ('drop', 1)]
    cl = [dict(road_id=x, minute=3, duration=47) for x in 'bcd']           # all three spokes closed 3..50
    cfg, sim, r = manual(w, pairs, stops, closures=cl)
    mid = next(f for f in r['frames'] if f['minute'] >= 30)
    assert mid['in_vans'] == 2 and mid['trucks'][0]['status'] == 'blocked'  # cargo kept, honest waiting
    assert verify_trace(w, cfg, r) == [] and conserved(r, 2)
    assert r['metrics']['completed'] and r['metrics']['makespan_minutes'] > 50
    assert [e['kind'] for e in r['events']].count('unreachable') == 1


def test_capacity_and_dependencies_hold_when_stops_are_reordered_by_recovery():
    w = fragments(initial=(6, 0, 0, 0), targets=(0, 3, 3, 0))
    pairs = [dict(src=0, dst=1, qty=3), dict(src=0, dst=2, qty=3)]
    stops = [('pick', 0), ('pick', 1), ('drop', 0), ('drop', 1)]
    cfg, sim, r = manual(w, pairs, stops, closures=[dict(road_id='b', minute=3, duration=1000)], capacity=6)
    assert verify_trace(w, cfg, r) == []
    loads, load = [], 0
    for s in r['route_sheets'][0]['stops']:
        load += s['quantity'] if s['action'] == 'pickup' else -s['quantity']
        loads.append(load)
    assert max(loads) <= 6 and min(loads) >= 0 and dropped(r) == {2: 3}
    assert r['frames'][-1]['trucks'][0]['load'] == 3 and not r['metrics']['completed']


# ---- compatibility ---------------------------------------------------------------------------
@pytest.mark.skipif(not RUNS.exists(), reason='multistop benchmark artifact missing')
def test_runs_without_closures_are_identical_to_the_committed_benchmark_rows():
    import gzip
    bundle = json.load(gzip.open(RUNS.parents[1] / 'dispatch/bundle.json.gz', 'rt'))
    rows = json.loads(RUNS.read_text())
    for period in ('morning', 'evening'):
        row = next(r for r in rows if r['multistop'] and r['method'] == 'sa' and r['optimizer_seed'] == 42
                   and r['period'] == period and r['date'] == '2024-06-10' and r['environment_seed'] == 2026)
        w = make_world(bundle, '2024-06-10', 'task', period, 175, 1, 2026)
        m = run_dispatch(w, DispatchConfig(mode='task', method='sa', iterations=200, seed=42, environment_seed=2026,
                                           multistop=True))['metrics']
        assert (m['remaining_imbalance'], m['distance_km'], m['vehicle_minutes'], m['makespan_minutes']) == (
            row['remaining_imbalance'], row['distance_km'], row['vehicle_minutes'], row['makespan_minutes'])


def test_verify_trace_accepts_an_aborted_leg_followed_by_new_moves_but_still_rejects_teleports():
    w = fragments(targets=(0, 1, 1, 1))
    cfg = DispatchConfig(**MS)
    r = run_dispatch(w, cfg)
    assert verify_trace(w, cfg, r) == []
    ghost = dict(r['moves'][0], id=-1, departure=0.0, arrival=None, completed=False, destination=3, distance_km=0.0,
                 roads=[], segments=[], path=[r['moves'][0]['path'][0]])   # aborted at once, never left the depot node
    r['moves'].insert(0, ghost)                           # an aborted leg: the van never arrived anywhere
    assert verify_trace(w, cfg, r) == []                  # no false positive for the following moves
    r['route_sheets'][0]['stops'][-1]['zone'] = 0         # but a stop in a zone the van never reached is still caught
    assert any('van is in zone' in b for b in verify_trace(w, cfg, r))
    stop = r['route_sheets'][0]['stops'][0]
    forged = dict(r['moves'][1], id=100, departure=stop['minute'] - 0.5, arrival=None, completed=False)
    r['moves'].append(forged)
    assert any('while moving' in b for b in verify_trace(w, cfg, r))


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / 'data/processed/dispatch/bundle.json.gz').exists(),
                    reason='dispatch bundle not prepared')
@pytest.mark.parametrize('period', ['morning', 'daytime', 'night'])
def test_real_graph_isolated_zone_31_multistop_is_no_worse_than_single_trip_and_keeps_no_frozen_cargo(period):
    import gzip
    bundle = json.load(gzip.open(RUNS.parents[1] / 'dispatch/bundle.json.gz', 'rt'))
    w = make_world(bundle, '2024-06-10', 'task', period, 175, 1, 2026)
    closure = [dict(road_id='15459', minute=0, duration=100000)]       # isolates zone 31 for the whole run
    out = {}
    for ms in (False, True):
        cfg = DispatchConfig(mode='task', method='sa', iterations=200, seed=42, environment_seed=2026, multistop=ms)
        out[ms] = run_dispatch(w, cfg, closures=closure)
        assert verify_trace(w, cfg, out[ms]) == [] and out[ms]['metrics']['constraint_violations'] == 0
    assert out[True]['metrics']['remaining_imbalance'] <= out[False]['metrics']['remaining_imbalance']
    assert out[True]['frames'][-1]['in_vans'] == 0                      # nothing frozen aboard for a cut-off receiver


# ---- edge-level validator: forged traces (independent Opus review M-1/M-2) -------------------------------
def _star_run(**kw):
    from tests.test_dispatch_reliability import star
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy', **kw)
    return w, cfg, run_dispatch(w, cfg)


def test_verify_trace_accepts_a_valid_trace_with_an_aborted_empty_leg():
    from tests.test_dispatch_reliability import star
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy')
    cl = [dict(road_id='b', minute=1, duration=1000)]            # B is cut while the van drives there empty
    r = run_dispatch(w, cfg, cl)
    assert r['moves'][0]['arrival'] is None and not r['moves'][0]['completed']
    assert verify_trace(w, cfg, r) == [] and verify_trace(w, cfg, r, closures=cl) == []


@pytest.mark.parametrize('forgery', ['time', 'road_id', 'edge_path', 'distance', 'stock', 'completed', 'short_stop'])
def test_verify_trace_rejects_forged_edges_times_stock_and_completion_claims(forgery):
    import copy
    w, cfg, r = _star_run()
    assert verify_trace(w, cfg, r) == []
    f = copy.deepcopy(r)
    if forgery == 'time':                                         # every edge driven twice as fast
        for m in f['moves']:
            for s in m['segments']:
                s['arrival'] = s['departure'] + (s['arrival'] - s['departure']) / 2
    elif forgery == 'road_id':
        f['moves'][0]['roads'][0] = 'zzz'
    elif forgery == 'edge_path':                                  # geometry of an edge that does not leave the node
        f['moves'][0]['segments'][0]['path'] = f['moves'][0]['segments'][0]['path'][::-1]
    elif forgery == 'distance':
        f['moves'][0]['distance_km'] += 3
    elif forgery == 'stock':
        f['frames'][-1]['stock'][0], f['frames'][-1]['stock'][1] = f['frames'][-1]['stock'][0] + 1, f['frames'][-1]['stock'][1] - 1
    elif forgery == 'completed':
        w, cfg, f = None, None, None
        from tests.test_dispatch_multistop import fragments
        w = fragments()
        cfg = DispatchConfig(**MS)
        f = run_dispatch(w, cfg, [dict(road_id='d', minute=0, duration=1000)])
        f['metrics'].update(completed=True, remaining_imbalance=0, makespan_minutes=max(
            s['minute'] for s in f['route_sheets'][0]['stops'] if s['action'] == 'dropoff'))
    else:
        f['route_sheets'][0]['stops'][0]['minute'] -= 0.9
    assert verify_trace(w, cfg, f), forgery


def test_verify_trace_checks_closures_when_given():
    w, cfg, r = _star_run()
    assert verify_trace(w, cfg, r, closures=[dict(road_id='b', minute=500, duration=10)]) == []
    assert any('entered closed road' in b for b in verify_trace(w, cfg, r, closures=[dict(road_id='b', minute=0, duration=1000)]))


def test_verify_trace_recovers_closures_from_the_event_log_without_an_argument():
    w, cfg, r = _star_run()
    f = run_dispatch(w, cfg, [dict(road_id='b', minute=500, duration=10)])       # beyond the horizon: no effect
    assert verify_trace(w, cfg, f) == []
    g = copy.deepcopy(r)
    g['events'] = [dict(minute=0.0, kind='road_closed', text='x', road_id='b')]   # b was closed all along: the route used it
    assert any('entered closed road b' in b for b in verify_trace(w, cfg, g))
    g['events'].append(dict(minute=500.0, kind='road_opened', text='x', road_id='b'))
    assert any('entered closed road b' in b for b in verify_trace(w, cfg, g))


@pytest.mark.skipif(not (RUNS.parent / 'trace_morning_2024-06-10_env2026_sa42_multistop.json').exists(), reason='trace not exported')
def test_exported_sample_trace_carries_geometry_and_replays_against_its_world():
    import gzip
    t = json.loads((RUNS.parent / 'trace_morning_2024-06-10_env2026_sa42_multistop.json').read_text())
    ref = t['reference']
    assert ref['bundle_sha256'] and ref['provenance']['git_revision'] and ref['provenance']['tracked_changes'] == []
    assert all(m['segments'] and m['roads'] for m in t['moves'] if m['distance_km'] > 0)
    bundle = json.load(gzip.open(RUNS.parents[1] / 'dispatch/bundle.json.gz', 'rt'))
    import hashlib
    assert hashlib.sha256((RUNS.parents[1] / 'dispatch/bundle.json.gz').read_bytes()).hexdigest() == ref['bundle_sha256']
    w = make_world(bundle, '2024-06-10', 'task', 'morning', 175, 1, 2026)
    cfg = DispatchConfig(method='sa', iterations=200, seed=42, environment_seed=2026, multistop=True)
    result = dict(metrics=t['metrics'], events=t['events'], route_sheets=t['route_sheets'], moves=t['moves'], frames=t['frames'])
    assert verify_trace(w, cfg, result) == []
