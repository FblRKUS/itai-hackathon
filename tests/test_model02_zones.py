"""MODEL-02 experiment: partition rule, overlay nesting and the fine-truth replay."""
import gzip
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import model02_zones as m  # noqa: E402

OVERLAY = m.OUT / 'overlay-p2.json.gz'


def test_bisect_cuts_long_axis_at_weighted_median():
    items = [(f'k{i}', float(i), 0.0, 1) for i in range(10)] + [('heavy', 9.5, 0.1, 10)]
    left, right = m.bisect(items)
    assert max(i[1] for i in left) <= min(i[1] for i in right)   # split along x, the long axis
    assert abs(sum(i[3] for i in left) - sum(i[3] for i in right)) <= 10
    assert 'heavy' in {i[0] for i in right} and len(left) > len(right)   # weight, not count, sets the cut
    assert len(m.split(items, 4)) == 3   # the singleton side is not split again
    assert len(m.split(items[:10], 4)) == 4


@pytest.mark.skipif(not OVERLAY.exists(), reason='overlay not prepared')
def test_overlay_nests_in_production_neighborhoods():
    b = m.load_bundle()
    with gzip.open(OVERLAY, 'rt') as f:
        o = json.load(f)
    n0, co = len(b['zone_nodes']), o['coarse_of']
    assert m.aggregate(o['initial'], co, n0) == b['initial']
    assert len(o['requests']) == len(b['requests'])
    assert all((co[f[0]], co[f[1]]) == (r[3], r[4]) for f, r in zip(o['requests'], b['requests']))
    assert o['zone_nodes'][o['depot']] == b['zone_nodes'][b['depot']]
    assert len(set(o['zone_nodes'])) == len(o['zone_nodes'])


@pytest.mark.skipif(not OVERLAY.exists(), reason='overlay not prepared')
def test_replay_reproduces_simulator_and_coarse_plan_maps_to_fine_truth():
    b, fb, o, sp = m.context(2)
    coarse, fine = m.worlds(b, fb, o, 'operations', '2024-06-10', 'day', 2026)
    assert sum(coarse.initial) == sum(fine.initial)
    config = m.DispatchConfig(mode='operations', method='greedy', seed=42, environment_seed=2026)
    for world in (fine, coarse):   # identity replay at the plan's own resolution
        res = m.run_dispatch(world, config)
        assert m.replay(world, res)[:2] == (res['metrics']['served'], res['metrics']['unserved'])
    served, unserved, _ = m.replay(fine, res, o['coarse_of'], sp)
    assert served + unserved == res['metrics']['requests']
    assert served <= res['metrics']['served']    # neighborhood-wide access is the optimistic side
