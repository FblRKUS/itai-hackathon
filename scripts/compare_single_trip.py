"""OPT-01: fixed comparison of default single-trip task mode (none/greedy/sa) on identical worlds.

5 weekdays x environment seeds 2026-2028 x periods; SA seeds 42-44; 175 scooters, 3x10 vans, 20 km/h, 200 iterations.
Usage: python scripts/compare_single_trip.py OUT.json [--periods morning,daytime,evening,night]
Quality metrics and runtime are stored separately; makespan is averaged over completed runs only.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
from statistics import mean
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.dispatch import DispatchConfig, make_world, run_dispatch  # noqa: E402

BUNDLE = ROOT / 'data/processed/dispatch/bundle.json.gz'
ENVS, SA_SEEDS = (2026, 2027, 2028), (42, 43, 44)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--periods', default='morning,daytime,evening,night')
    a = ap.parse_args()
    with gzip.open(BUNDLE, 'rt') as f:
        bundle = json.load(f)
    rows = []
    for period in a.periods.split(','):
        for date in bundle['dates']:
            for env in ENVS:
                world = make_world(bundle, date, 'task', period, 175, 1, env)
                for method, seed in [('none', 42), ('greedy', 42)] + [('sa', s) for s in SA_SEEDS]:
                    cfg = DispatchConfig(mode='task', method=method, seed=seed, environment_seed=env, iterations=200)
                    t = perf_counter()
                    m = run_dispatch(world, cfg)['metrics']
                    rows.append(dict(period=period, date=date, env=env, method=method, seed=seed,
                                     runtime_s=round(perf_counter() - t, 2),
                                     **{k: m[k] for k in ('completed', 'remaining_imbalance', 'distance_km',
                                                          'makespan_minutes', 'constraint_violations')}))
    summary = {}
    for period in a.periods.split(','):
        for method in ('none', 'greedy', 'sa'):
            part = [r for r in rows if r['period'] == period and r['method'] == method]
            done = [r for r in part if r['completed']]
            summary[f'{period}/{method}'] = dict(
                runs=len(part), completed=len(done), mean_remaining=round(mean(r['remaining_imbalance'] for r in part), 3),
                mean_km=round(mean(r['distance_km'] for r in part), 2),
                mean_makespan_completed=round(mean(r['makespan_minutes'] for r in done), 1) if done else None,
                violations=sum(r['constraint_violations'] for r in part),
                mean_runtime_s=round(mean(r['runtime_s'] for r in part), 2))
    rev = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(['git', 'status', '--porcelain', 'backend'], cwd=ROOT, capture_output=True,
                                text=True).stdout.strip())
    meta = dict(git_head=rev, backend_dirty=dirty, bundle_sha256=hashlib.sha256(BUNDLE.read_bytes()).hexdigest(),
                dispatch_py_sha256=hashlib.sha256((ROOT / 'backend/dispatch.py').read_bytes()).hexdigest(),
                fleet=175, vans=3, capacity=10, speed_kmh=20, iterations=200, env_seeds=ENVS, sa_seeds=SA_SEEDS)
    Path(a.out).write_text(json.dumps(dict(meta=meta, summary=summary, runs=rows), indent=1))
    for k, v in summary.items():
        print(k, v)


if __name__ == '__main__':
    main()
