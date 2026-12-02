"""Benchmark of none/greedy/sa on identical dispatch scenarios (does not touch the legacy benchmark).

Task: 4 periods x 5 weekdays x environment seeds. Operations: consecutive weekdays with batteries and depot.
Writes data/processed/dispatch-benchmark/{runs.json,summary.json,summary.csv}.
"""
import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from pathlib import Path
from statistics import mean, pstdev
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.dispatch import DispatchConfig, make_world, run_dispatch  # noqa: E402

# Fixed experiment protocol; the optional full_day UI slot is not part of this corpus.
PERIODS = ("morning", "daytime", "evening", "night")

METHODS = ('none', 'greedy', 'sa')
KEYS = ['remaining_imbalance', 'completed', 'makespan_minutes', 'distance_km', 'vehicle_minutes', 'relocated',
        'collected', 'deployed', 'charged', 'served', 'unserved', 'empty_blocked', 'energy_blocked', 'maintenance_blocked',
        'service_rate', 'revenue', 'van_cost', 'charging_cost', 'operating_profit', 'energy_penalty', 'empty_penalty', 'service_penalty',
        'terminal_return_cost', 'objective', 'replans', 'constraint_violations']
_bundle = None


def bundle():
    global _bundle
    if _bundle is None:
        with gzip.open(ROOT / 'data/processed/dispatch/bundle.json.gz', 'rt') as f:
            _bundle = json.load(f)
    return _bundle


def job(spec):
    mode, date, period, env, days, battery, iterations, target_model = spec
    world = make_world(bundle(), date, mode, period, 175, days, env, battery=battery, target_model=target_model)
    rows = []
    for method in METHODS:
        config = DispatchConfig(mode=mode, method=method, battery=battery, iterations=iterations, seed=42,
                                environment_seed=env)
        started = perf_counter()
        result = run_dispatch(world, config)
        runtime = (perf_counter() - started) * 1000
        rows.append(dict(mode=mode, date=date, period=period, environment_seed=env, days=days, battery=battery,
                         target_model=target_model,
                         method=method, runtime_ms=round(runtime, 1),
                         **{k: result['metrics'][k] for k in KEYS}))
    return rows


def summarize(rows):
    out = {}
    for method in METHODS:
        part = [r for r in rows if r['method'] == method]
        entry = dict(runs=len(part))
        for key in KEYS + ['runtime_ms']:
            values = [r[key] for r in part if isinstance(r.get(key), (int, float)) and r[key] is not None]
            if values:
                entry[key] = dict(mean=round(mean(values), 4), std=round(pstdev(values), 4),
                                  min=min(values), max=max(values))
        entry['completed_runs'] = sum(1 for r in part if r['completed'])
        out[method] = entry
    return out


NON_IDENTITY = set(KEYS) | {'method', 'runtime_ms', 'sa_seed'}


def pair_key(row):
    """Scenario identity independent of method: every row field except method, optimizer seed, runtime and metrics.

    A new scenario dimension (battery, target model, speed, ...) therefore joins the key automatically;
    the old fixed 4-field key silently merged battery/target variants."""
    return tuple(sorted((k, v) for k, v in row.items() if k not in NON_IDENTITY))


def paired(rows, a, b, key, lower_better=True):
    pairs = {}
    for r in rows:
        slot = pairs.setdefault(pair_key(r), {})
        if r['method'] in slot:
            raise ValueError(f"Duplicate {r['method']} row for one scenario: {dict(pair_key(r))}")
        slot[r['method']] = r[key]
    diffs = [v[a] - v[b] for v in pairs.values() if v.get(a) is not None and v.get(b) is not None]
    better = sum(1 for d in diffs if (d < 0 if lower_better else d > 0))
    worse = sum(1 for d in diffs if (d > 0 if lower_better else d < 0))
    return dict(pairs=len(diffs), first_better=better, first_worse=worse, ties=len(diffs) - better - worse,
                mean_difference=round(mean(diffs), 4) if diffs else None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seeds', type=int, default=3)
    parser.add_argument('--iterations', type=int, default=200)
    parser.add_argument('--ops-iterations', type=int, default=100)
    parser.add_argument('--ops-days', type=int, default=3)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--out', default=str(ROOT / 'data/processed/dispatch-benchmark'))
    args = parser.parse_args()
    dates = bundle()['dates']
    seeds = [2026 + i for i in range(args.seeds)]
    task = [('task', d, p, e, 1, False, args.iterations, 'forecast') for p in PERIODS for d in dates for e in seeds]
    ops = [('operations', dates[0], 'morning', e, args.ops_days, battery, args.ops_iterations, target)
           for e in seeds for battery in (True, False) for target in ('forecast', 'fleet')]
    started = perf_counter()
    with ProcessPoolExecutor(args.workers) as pool:
        results = list(pool.map(job, task + ops))
    rows = [r for group in results for r in group]
    t_rows = [r for r in rows if r['mode'] == 'task']
    o_rows = [r for r in rows if r['mode'] == 'operations']
    summary = dict(
        description='Synthetic simulation on prepared Minneapolis graph; model units, not operator results.',
        parameters=dict(fleet=175, vehicles=3, capacity=10, speed_kmh=20, seeds=seeds, sa_seed=42,
                        task_iterations=args.iterations, operations_iterations=args.ops_iterations,
                        operations_days=args.ops_days, wall_seconds=round(perf_counter() - started, 1)),
        task=dict(overall=summarize(t_rows),
                  by_period={p: summarize([r for r in t_rows if r['period'] == p]) for p in PERIODS},
                  paired_sa_vs_greedy=dict(
                      remaining_imbalance=paired(t_rows, 'sa', 'greedy', 'remaining_imbalance'),
                      distance_km=paired(t_rows, 'sa', 'greedy', 'distance_km'),
                      objective=paired(t_rows, 'sa', 'greedy', 'objective', lower_better=False))),
        operations={f"{'batteries' if b else 'no_batteries'}_{t}_targets": dict(
            overall=summarize([r for r in o_rows if r['battery'] == b and r['target_model'] == t]),
            paired_sa_vs_greedy_objective=paired([r for r in o_rows if r['battery'] == b and r['target_model'] == t],
                                                 'sa', 'greedy', 'objective', lower_better=False),
            paired_greedy_vs_none_objective=paired([r for r in o_rows if r['battery'] == b and r['target_model'] == t],
                                                   'greedy', 'none', 'objective', lower_better=False))
                    for b in (True, False) for t in ('forecast', 'fleet')},
        limitations=['No claim of optimality; greedy and SA are heuristics in a receding-horizon loop.',
                     'Task makespan exists only for fully completed runs; counts are in completed_runs.',
                     'forecast targets: rounded 2-hour expected pickups of the training profile at fleet scale; fleet targets (legacy) spread all scooters every hour.',
                     'Operations demand is a scaled sample of observed requests; scooter batteries are synthetic.',
                     'Seeds only vary synthetic stock/requests/batteries; weekday traffic sensitivity is synthetic.',
                     'Differences between SA and greedy are small samples (see paired counts); no significance test.'])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'runs.json').write_text(json.dumps(rows, indent=1, ensure_ascii=False) + '\n')
    (out / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n')
    with (out / 'summary.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary['parameters']))
    for method, entry in summary['task']['overall'].items():
        print(method, 'completed', entry['completed_runs'], '/', entry['runs'],
              'remaining', entry['remaining_imbalance']['mean'], 'km', entry['distance_km']['mean'])


if __name__ == '__main__':
    main()
