"""Shared benchmark v2 adapter: checks lean on the UNMODIFIED official evaluator."""

import copy
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys

import pytest

from backend import shared_benchmark as sb

ROOT = Path(__file__).resolve().parent.parent
FAST = dict(iterations=12, moves=5)


@pytest.fixture(scope='module')
def cases():
    return {c['id']: c for c in sb.load_cases()}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def quality(row):
    return {k: v for k, v in row.items() if not k.endswith('_ms')}


# ---------------------------------------------------------------- provenance
def test_vendored_files_match_manifest_and_pack_is_complete(cases):
    manifest = json.loads(sb.MANIFEST.read_text(encoding='utf-8'))
    assert manifest['source']['archive_sha256'] == '7dd6c9f8ff074483a3a477e8caa593c422783af6204f1bae64c200c528e63d7d'
    for name, info in manifest['source_files'].items():
        if info['vendored']:
            assert sha(sb.VENDOR / name) == info['sha256'], name
    assert len(cases) == manifest['total_cases'] == 1000
    for entry in manifest['cases']:
        case = cases[entry['id']]
        assert hashlib.sha256(sb.canonical(case).encode()).hexdigest() == entry['normalized_sha256']
        assert (entry['nodes'], entry['edges'], entry['trucks'], entry['events']) == (
            len(case['nodes']), len(case['edges']), len(case['trucks']), len(case['events']))
        assert case['version'] == 2 and case['synthetic'] is True
    assert {c['difficulty'] for c in cases.values()} == {'easy', 'medium', 'hard', 'edge'}


def test_pack_gzip_is_deterministic():
    assert sb.PACK.read_bytes()[4:8] == b'\0\0\0\0'  # mtime 0


def test_official_evaluator_loaded_unmodified(monkeypatch, tmp_path):
    assert sb.official().WINDOWS['night'] == 540
    bad = tmp_path / 'vendor'
    bad.mkdir()
    (bad / 'benchmark.py').write_text((sb.VENDOR / 'benchmark.py').read_text() + '\n# tampered\n')
    monkeypatch.setattr(sb, 'VENDOR', bad)
    monkeypatch.setattr(sb, '_OFFICIAL', None)
    with pytest.raises(RuntimeError, match='modified'):
        sb.official()


# ----------------------------------------------------- official reference data
def test_official_reference_answers_still_reproduce(cases):
    refs = sorted((sb.VENDOR / 'reference').glob('*.json'))
    assert len(refs) == 9
    for path in refs:
        ref = json.loads(path.read_text())
        result = sb.official().evaluate(cases[path.stem], ref['solution'])
        for key, value in ref['expected'].items():
            assert result[key] == pytest.approx(value), (path.stem, key)


def test_closure_detour_matches_published_numbers(cases):
    """makespan 8, distance 4.9, unmet 0 (without the closure: 4 min / 3.5 km)."""
    row, _ = sb.run_method(cases['edge_closure_detour'], 'sa', **FAST)
    assert (row['makespan_minutes'], row['unmet_target'], row['reroute_count']) == (8, 0, 0)
    assert row['distance_km'] == pytest.approx(4.9)
    free = copy.deepcopy(cases['edge_closure_detour'])
    free['events'] = []
    row, _ = sb.run_method(free, 'greedy')
    assert row['makespan_minutes'] == 4 and row['distance_km'] == pytest.approx(3.5)


# ------------------------------------------------------------- our primary gate
def test_missing_edge_ids_fail_our_gate_though_official_accepts(cases):
    case = cases['edge_closure_detour']
    ref = json.loads((sb.VENDOR / 'reference' / 'edge_closure_detour.json').read_text())
    sb.official().evaluate(case, ref['solution'])  # official: permissive auto routing
    metrics, error = sb.evaluate_safe(case, ref['solution'])
    assert metrics is None and 'edge_ids' in error


def test_every_stop_has_edge_ids_including_zero_length_legs(cases):
    case = cases['medium_morning_s100']
    _, solution = sb.run_method(case, 'greedy')
    stops = [s for r in solution['routes'] for s in r['stops']]
    assert stops and all(isinstance(s['edge_ids'], list) for s in stops)
    assert set(solution) == {'routes'} and len(solution['routes']) == len(case['trucks'])
    _, solution = sb.run_method(cases['edge_single_transfer'], 'greedy')
    assert any(s['edge_ids'] == [] for r in solution['routes'] for s in r['stops'])  # pickup at start node


def test_forged_and_closed_edge_paths_are_rejected(cases):
    case = cases['edge_closure_detour']

    def route(edge_ids):
        return {'routes': [{'truck_id': 'v0', 'stops': [
            {'station_id': 'a', 'pickup': 6, 'edge_ids': []},
            {'station_id': 'd', 'drop': 6, 'edge_ids': edge_ids}]}, {'truck_id': 'v1', 'stops': []}]}
    for forged in (['A_X', 'X_D'],  # X->D closed at minute 1, entry at minute 2
                   ['X_D'],  # does not start at the current node
                   ['no_such_edge'], ['A_X']):  # does not reach the station
        assert sb.evaluate_safe(case, route(forged))[0] is None, forged
    with pytest.raises(ValueError):
        sb.official().evaluate(case, route(['A_X', 'X_D']))
    assert sb.evaluate_safe(case, route(['A_X', 'X_C', 'C_D']))[0] is not None


def test_closure_applies_before_entry_but_not_to_edge_in_progress(cases):
    case = cases['edge_closure_during_traversal']
    graph = sb.Graph(case)
    at = case['events'][0]['at_minute']
    assert not graph.closed_at(at - 0.5) and graph.closed_at(at) == frozenset(case['events'][0]['edge_ids'])
    row, solution = sb.run_method(case, 'greedy')
    assert row['status'] == 'valid' and row['complete'] and row['reroute_count'] == 0
    entered = [t for r in sb.official().evaluate(case, solution)['routes'] for t in r['traversals']
               if t['edge_id'] in case['events'][0]['edge_ids'] and t['depart_minute'] < at]
    assert entered  # the evaluator accepts an edge entered before it closed


def test_future_closures_are_not_anticipated(cases):
    case = cases['edge_closure_detour']
    ids, node, minute, km = sb.Graph(case).leg('A', 0.0, 0.0, 'D')
    assert ids == ['A_X', 'X_C', 'C_D'] and minute == 8  # X->D looked fine at minute 0; replanned at X
    free = copy.deepcopy(case)
    free['events'] = []
    assert sb.Graph(free).leg('A', 0.0, 0.0, 'D')[0] == ['A_X', 'X_D']


# ------------------------------------------------------- semantics on real cases
@pytest.mark.parametrize('case_id', ['easy_daytime_s100', 'medium_evening_s100', 'hard_night_s100'])
def test_parallel_trucks_capacity_starts_and_conservation(cases, case_id):
    case = cases[case_id]
    row, solution = sb.run_method(case, 'sa', **FAST)
    assert row['status'] == 'valid' and row['complete'] and row['reroute_count'] == 0
    result = sb.official().evaluate(case, solution)
    start = {t['id']: t['start_node_id'] for t in case['trucks']}
    edges = {e['id']: e for e in case['edges']}
    for route in result['routes']:
        assert route['load'] == 0
        assert all(v['load_after'] <= 10 for v in route['visits'])
        if route['traversals']:
            assert edges[route['traversals'][0]['edge_id']]['from'] == start[route['truck_id']]
        for t in route['traversals']:  # exact per-period times, within the deadline
            assert t['arrive_minute'] - t['depart_minute'] == pytest.approx(
                edges[t['edge_id']]['travel_minutes'][case['period']])
            assert t['arrive_minute'] <= case['deadline_minutes']
    assert sum(1 for r in result['routes'] if r['traversals']) > 1  # several trucks work in parallel
    visits = [v for r in result['routes'] for v in r['visits']]
    assert sum(v['pickup'] for v in visits) == sum(v['drop'] for v in visits)  # conservation
    assert sum(result['final_stock'].values()) == sum(s['available'] for s in case['stations'])


def test_deadline_gives_honest_incomplete_not_invalid(cases):
    case = copy.deepcopy(cases['medium_morning_s100'])
    case['deadline_minutes'] = 6
    row, _ = sb.run_method(case, 'greedy')
    assert row['status'] == 'valid' and row['complete'] is False and row['unmet_target'] > 0
    late = copy.deepcopy(cases['easy_morning_s100'])
    _, done = sb.run_method(late, 'greedy')
    late['deadline_minutes'] = 5
    assert sb.evaluate_safe(late, done)[0] is None  # a too-slow plan is invalid, never scored


def test_empty_plan_is_not_a_win_and_balanced_case_is_complete(cases):
    none, _ = sb.run_method(cases['hard_morning_s100'], 'none')
    greedy, _ = sb.run_method(cases['hard_morning_s100'], 'greedy')
    assert none['status'] == 'valid' and none['complete'] is False and none['distance_km'] == 0
    assert greedy['complete'] and greedy['distance_km'] > 0  # zero km of a do-nothing plan is no improvement
    balanced, _ = sb.run_method(cases['edge_balanced'], 'sa', **FAST)
    assert balanced['complete'] and balanced['distance_km'] == 0


def test_invalid_candidates_are_reported_never_compared(cases):
    case = cases['edge_closure_detour']
    bad = {'routes': [{'truck_id': 'v0', 'stops': [{'station_id': 'a', 'pickup': 6}]}]}  # no edge_ids
    good = sb.solve(case, 'greedy')['candidates'][0][1]
    label, _, _, notes, _ = sb.choose(case, [('bad', bad), ('good', good)])
    assert label == 'good' and any('bad: invalid' in n for n in notes)
    label, _, metrics, notes, _ = sb.choose(case, [('bad', bad)])
    assert label is None and metrics is None and notes


# ------------------------------------------------------ reproducibility & purity
def test_sa_is_deterministic_independent_of_global_rng_and_never_mutates(cases):
    case = cases['medium_daytime_s100']
    before = copy.deepcopy(case)
    random.seed(1)
    a, sol_a = sb.run_method(case, 'sa', seed=7, **FAST)
    random.seed(999)
    random.random()
    b, sol_b = sb.run_method(case, 'sa', seed=7, **FAST)
    assert quality(a) == quality(b) and sol_a == sol_b
    assert case == before
    assert sb.run_method(case, 'sa', seed=8, **FAST)[0]['status'] == 'valid'


def test_sa_never_loses_to_greedy_and_lower_bound_is_a_bound(cases):
    for cid in ('easy_night_s100', 'medium_night_s100', 'edge_capacity_multiple_trips'):
        g, _ = sb.run_method(cases[cid], 'greedy')
        s, _ = sb.run_method(cases[cid], 'sa', **FAST)
        assert (not s['complete'], s['unmet_target'], s['distance_km']) <= (
            not g['complete'], g['unmet_target'], g['distance_km'] + 1e-9)
        assert s['lb_distance_km'] <= min(s['distance_km'], g['distance_km']) + 1e-9


def test_official_baselines_are_labelled(cases):
    case = cases['easy_morning_s100']
    adapted, solution = sb.run_method(case, 'official_greedy_adapted')
    auto, auto_solution = sb.run_method(case, 'official_greedy_auto')
    assert adapted['routing_mode'] == 'explicit_edge_ids' and auto['routing_mode'] == 'auto_official_router'
    assert all('edge_ids' in s for r in solution['routes'] for s in r['stops'])
    assert not any('edge_ids' in s for r in auto_solution['routes'] for s in r['stops'])
    assert adapted['complete'] and auto['complete']


def test_cli_solution_is_accepted_by_the_standalone_official_cli(cases, tmp_path):
    case_file, sol_file = tmp_path / 'case.json', tmp_path / 'sol.json'
    case_file.write_text(json.dumps(cases['edge_closure_detour']))
    run = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts' / 'run_shared_benchmark.py'), 'solve',
                          str(case_file), '--method', 'sa', '--iterations', '5', '--moves', '3',
                          '--output', str(sol_file)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    check = subprocess.run([sys.executable, '-I', '-B', str(sb.VENDOR / 'benchmark.py'), 'evaluate',
                            str(case_file), str(sol_file)], capture_output=True, text=True)
    assert check.returncode == 0 and json.loads(check.stdout)['distance_km'] == pytest.approx(4.9)
