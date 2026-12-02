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


@pytest.mark.parametrize('schedule, final', [
    ([(0, [4, 0, 0]), (60, [2, 2, 0])], [2, 2, 0]),                        # the goal changes during the run
    ([(0, [4, 0, 0]), (60, [2, 2, 0]), (500, [0, 0, 4])], [2, 2, 0]),      # an entry after the horizon never applies
])
def test_imbalance_is_replayed_against_the_targets_in_force_at_the_horizon(schedule, final):
    w = star(initial=(0, 2, 2), targets=(4, 0, 0))
    w.target_schedule = schedule
    cfg = DispatchConfig(vehicles=1, method='greedy')
    result = run_dispatch(w, cfg)
    stock = result['frames'][-1]['stock']
    expected = sum(max(0, t - s) for t, s in zip(final, stock))
    assert result['metrics']['remaining_imbalance'] == expected
    assert expected != sum(max(0, t - s) for t, s in zip(schedule[0][1], stock))   # the first targets give another answer
    assert verify_trace(w, cfg, result) == []
    result['metrics']['remaining_imbalance'] += 1                                  # a false claim is still caught
    assert any('remaining_imbalance' in e for e in verify_trace(w, cfg, result))


def test_late_first_target_is_handled_like_the_engine_does(trace):
    w, cfg, result = trace
    w.target_schedule = [(w.horizon + 60, w.target_schedule[0][1])]     # unvalidated world: never a crash
    assert verify_edges(w, cfg, result) == []
