from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend import dispatch_api
from backend.api import app

client = TestClient(app)
BUNDLE = Path(dispatch_api.DATA / 'bundle.json.gz')
pytestmark = pytest.mark.skipif(not BUNDLE.exists(), reason='dispatch bundle not prepared')
FAST = dict(date='2024-06-10', iterations=20)


def test_bootstrap_matches_contract():
    r = client.get('/api/dispatch/bootstrap')
    assert r.status_code == 200
    body = r.json()
    assert len(body['zones']) == 87 and len(body['dates']) == 5
    assert len(body['depot_position']) == 2 and 0 <= body['depot'] < 87
    assert body['manifest']['depot_is_real'] is False
    assert {'id', 'path'} <= body['map']['roads'][0].keys()
    assert any(road.get('name') for road in body['map']['roads'])


def test_run_returns_three_policies_on_same_environment():
    r = client.post('/api/dispatch/run', json=FAST)
    assert r.status_code == 200
    body = r.json()
    assert set(body['results']) == {'none', 'greedy', 'sa'}
    assert body['horizon'] == 180 and body['start_hour'] == 7 and body['mode'] == 'task'
    results = body['results']
    assert len({str(v['initial_scooters']) for v in results.values()}) == 1
    for v in results.values():
        assert [f['minute'] for f in v['frames']] == list(range(181))
        m = v['metrics']
        assert m['runtime_ms'] >= 0 and m['constraint_violations'] == 0 and len(v['route_sheets']) == 3
        assert {'minute', 'stock', 'targets', 'low_battery', 'in_transit', 'mean_soc', 'served', 'unserved',
                'depot', 'trucks'} <= v['frames'][0].keys()
        assert {'id', 'position', 'node', 'load', 'status', 'next_road_id'} == v['frames'][0]['trucks'][0].keys()
    moved = next(m for m in results['greedy']['moves'] if m['action'] == 'relocate')
    assert {'id', 'truck_id', 'departure', 'arrival', 'origin', 'destination', 'action', 'quantity',
            'distance_km', 'path', 'roads', 'segments'} <= moved.keys()
    assert results['none']['metrics']['distance_km'] == 0


def test_second_identical_request_is_cached():
    first = client.post('/api/dispatch/run', json=FAST).json()
    assert client.post('/api/dispatch/run', json=FAST).json() == first
    # The cache must retain compact wire bytes, while the public endpoint stays normal JSON.
    key = dispatch_api.DispatchRequest(**FAST).model_dump_json()
    wire = dispatch_api.calculate(key)
    assert isinstance(wire, bytes)
    import json
    assert json.loads(wire) == first
    assert client.post('/api/dispatch/run', json=FAST).headers['content-type'] == 'application/json'


def test_run_cache_bounds_retained_minute_histories():
    assert dispatch_api.RUN_CACHE_SIZE == 4
    assert dispatch_api.calculate.cache_info().maxsize == dispatch_api.RUN_CACHE_SIZE


def test_large_response_negotiates_gzip_without_changing_json():
    compressed = client.post('/api/dispatch/run', json=FAST, headers={'Accept-Encoding': 'gzip'})
    plain = client.post('/api/dispatch/run', json=FAST, headers={'Accept-Encoding': 'identity'})
    assert compressed.headers['content-encoding'] == 'gzip'
    assert 'content-encoding' not in plain.headers
    assert int(compressed.headers['content-length']) < len(plain.content) / 2
    assert compressed.json() == plain.json()


def test_refusal_penalty_is_configurable_and_applies_to_every_unserved_request():
    payload = dict(date='2024-06-10', mode='operations', battery=False, iterations=20)
    for penalty in (0, 100, 300):
        response = client.post('/api/dispatch/run', json={**payload, 'refusal_penalty': penalty})
        assert response.status_code == 200
        run = response.json()
        assert run['config']['energy_penalty'] == run['config']['empty_penalty'] == penalty
        for result in run['results'].values():
            m = result['metrics']
            assert m['service_penalty'] == penalty * m['unserved']
            assert m['objective'] == pytest.approx(m['operating_profit'] - m['service_penalty'] - m['terminal_return_cost'], abs=1e-3)


def test_closure_requires_known_road_and_is_replayed():
    roads = client.get('/api/dispatch/bootstrap').json()['map']['roads']
    base = client.post('/api/dispatch/run', json=FAST).json()
    move = next(m for m in base['results']['greedy']['moves'] if len(m['roads']) > 6)
    closure = dict(road_id=move['roads'][4], minute=move['departure'] + 0.5, duration=60)
    r = client.post('/api/dispatch/run', json={**FAST, 'closures': [closure]})
    assert r.status_code == 200
    got = r.json()['results']['greedy']
    assert any(e['kind'] == 'road_closed' for e in got['events'])
    assert any(road['id'] == closure['road_id'] for road in roads)
    cut = closure['minute']
    assert [f for f in got['frames'] if f['minute'] < cut] == [f for f in base['results']['greedy']['frames'] if f['minute'] < cut]


def test_operations_mode_runs_with_batteries():
    r = client.post('/api/dispatch/run', json=dict(date='2024-06-10', mode='operations', battery=True, iterations=20))
    assert r.status_code == 200
    out = r.json()['results']['greedy']
    assert out['metrics']['requests'] > 50 and out['metrics']['initial_scooters'] == 175
    assert out['metrics']['makespan_minutes'] is None and r.json()['horizon'] == 1440


@pytest.mark.parametrize('patch', [
    dict(unknown=1), dict(capacity=20), dict(fleet_size=100), dict(fleet_size=300), dict(vehicles=1), dict(vehicles=9),
    dict(iterations=5), dict(iterations=5000), dict(date='2024-06-15'),
    dict(refusal_penalty=-1), dict(refusal_penalty=1001),
    dict(date='2024-06-17'), dict(date='2024-13-99'), dict(mode='weekly'), dict(period='dawn'), dict(days=4),
    dict(mode='operations', date='2024-06-14', days=2), dict(mode='operations', date='2024-06-13', days=3),
    dict(days=2), dict(battery=True), dict(seed=-1), dict(charge_minutes=1),
    dict(closures=[dict(road_id='nope', minute=0, duration=30)]),
    dict(closures=[dict(road_id='1', minute=0, duration=1)]),
    dict(closures=[dict(road_id='1', minute=0, duration=30)] * 11),
    dict(closures=[dict(road_id='x', minute=0, duration=30, extra=1)]),
])
def test_invalid_requests_are_rejected(patch):
    assert client.post('/api/dispatch/run', json={**FAST, **patch}).status_code == 422


def test_closure_after_horizon_rejected():
    road = client.get('/api/dispatch/bootstrap').json()['map']['roads'][0]['id']
    r = client.post('/api/dispatch/run', json={**FAST, 'closures': [dict(road_id=road, minute=200, duration=30)]})
    assert r.status_code == 422


def test_busy_server_returns_429():
    assert dispatch_api.RUN_SLOTS.acquire(blocking=False) and dispatch_api.RUN_SLOTS.acquire(blocking=False)
    try:
        assert client.post('/api/dispatch/run', json={**FAST, 'seed': 99}).status_code == 429
    finally:
        dispatch_api.RUN_SLOTS.release()
        dispatch_api.RUN_SLOTS.release()


def test_cached_result_needs_no_calculation_slot():
    first = client.post('/api/dispatch/run', json=FAST)
    assert first.status_code == 200
    assert dispatch_api.RUN_SLOTS.acquire(blocking=False) and dispatch_api.RUN_SLOTS.acquire(blocking=False)
    try:
        again = client.post('/api/dispatch/run', json=FAST)
        assert again.status_code == 200 and again.content == first.content
        # a refused calculation is not cached
        assert client.post('/api/dispatch/run', json={**FAST, 'seed': 98}).status_code == 429
    finally:
        dispatch_api.RUN_SLOTS.release()
        dispatch_api.RUN_SLOTS.release()
    assert client.post('/api/dispatch/run', json={**FAST, 'seed': 98}).status_code == 200


def test_failed_calculation_releases_its_slot(monkeypatch):
    def fail(*args):
        raise ValueError('boom')
    monkeypatch.setattr(dispatch_api, 'run_dispatch', fail)
    for seed in (95, 96, 97):       # more failures than slots
        assert client.post('/api/dispatch/run', json={**FAST, 'seed': seed}).status_code == 422


def test_missing_source_returns_503(monkeypatch):
    def missing():
        raise FileNotFoundError
    monkeypatch.setattr(dispatch_api, 'load_bundle', missing)
    assert client.get('/api/dispatch/bootstrap').status_code == 503
    assert client.post('/api/dispatch/run', json=FAST).status_code == 503


def test_legacy_routes_remain():
    assert client.get('/api/health').status_code == 200
    assert client.get('/legacy').status_code in {200, 503}
    assert client.get('/legacy').status_code == client.get('/').status_code


def test_nan_and_infinity_rejected():
    for bad in ('NaN', 'Infinity'):
        r = client.post('/api/dispatch/run', content='{"date":"2024-06-10","speed_kmh":%s}' % bad,
                        headers={'content-type': 'application/json'})
        assert r.status_code == 422
        r = client.post('/api/dispatch/run', content='{"date":"2024-06-10","refusal_penalty":%s}' % bad,
                        headers={'content-type': 'application/json'})
        assert r.status_code == 422


def test_van_event_texts_start_with_the_van_number():
    """The UI renumbers the first number of a van event (docs/api.md): it must be the van id in any translation."""
    import ast
    import inspect
    from backend import dispatch
    calls = [n for n in ast.walk(ast.parse(inspect.getsource(dispatch))) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute) and n.func.attr == 'log'
             and any(k.arg == 'truck_id' for k in n.keywords)]
    assert calls
    for call in calls:
        prefix, number = call.args[1].values[:2]
        assert not any(ch.isdigit() for ch in prefix.value), ast.unparse(call)
        assert ast.unparse(number.value) == 'van.id', ast.unparse(call)
