"""QA-06: malformed ids/closure times must be violations, never crashes or clean certificates."""
import copy

import pytest

from backend.dispatch import DispatchConfig, run_dispatch
from backend.dispatch_routes import verify_edges, verify_trace
from tests.test_dispatch_reliability import star


@pytest.fixture
def trace():
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    cfg = DispatchConfig(vehicles=1, method='greedy')
    return w, cfg, run_dispatch(w, cfg)


@pytest.mark.parametrize('collection', ['moves', 'route_sheets'])
@pytest.mark.parametrize('value', [None, [], {}, True, 0.0, '0', -1, 7])
def test_missing_or_invalid_truck_id_is_reported(trace, collection, value):
    w, cfg, result = trace
    result = copy.deepcopy(result)
    if value is None:
        result[collection][0].pop('truck_id')
    else:
        result[collection][0]['truck_id'] = value
    assert verify_trace(w, cfg, result)


@pytest.mark.parametrize('checker', [verify_trace, verify_edges])
@pytest.mark.parametrize('field', ['minute', 'duration'])
@pytest.mark.parametrize('value', [float('nan'), float('inf'), -1, '10', None, True])
def test_invalid_explicit_closure_times_are_reported(trace, checker, field, value):
    w, cfg, result = trace
    closure = dict(road_id='b', minute=0, duration=1000)
    closure[field] = value
    assert checker(w, cfg, result, closures=[closure])


@pytest.mark.parametrize('kind', ['road_closed', 'road_opened'])
@pytest.mark.parametrize('value', [float('nan'), float('inf'), -1, '10', None])
def test_invalid_logged_closure_times_are_reported(trace, kind, value):
    w, cfg, result = trace
    result['events'].append(dict(kind=kind, road_id='b', minute=value))
    assert verify_trace(w, cfg, result)
