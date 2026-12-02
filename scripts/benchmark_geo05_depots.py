"""Reproducible GEO-05 benchmark: 1 depot (North Loop) vs 2 depots (North Loop + East Phillips).

Separates:
1. Static transport evaluation (training-weighted round-trip distance + task mode).
2. Full operations cycle (3 consecutive weekdays, batteries, 100% SOC-only deploy, separate queues/chargers).
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import gzip
import hashlib
import json
from pathlib import Path
from statistics import mean, pstdev
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.dispatch import DispatchConfig, make_world  # noqa: E402
from scripts.geo05_depots import run_multi_depot, select_model_depots  # noqa: E402

PERIODS = ('morning', 'daytime', 'evening', 'night')
METHODS = ('none', 'greedy', 'sa')
TASK_KEYS = ['remaining_imbalance', 'completed', 'makespan_minutes', 'distance_km',
             'vehicle_minutes', 'relocated', 'constraint_violations']
OPS_KEYS = ['requests', 'served', 'unserved', 'service_rate', 'empty_blocked', 'energy_blocked',
            'maintenance_blocked', 'relocated', 'collected', 'deployed', 'charged', 'distance_km',
            'vehicle_minutes', 'revenue', 'van_cost', 'charging_cost', 'operating_profit',
            'energy_penalty', 'empty_penalty', 'service_penalty', 'terminal_return_cost',
            'objective', 'constraint_violations']

CONFIGS = {
    'one_depot': dict(
        depots=(79,),
        charging=(20,),
        reserves=(15,),
        van_starts=(79, 79, 79),
    ),
    'two_depots': dict(
        depots=(79, 86),
        charging=(10, 10),
        reserves=(8, 7),
        van_starts=(79, 79, 86),
    ),
    'two_depots_van_at_79': dict(
        depots=(79, 86),
        charging=(10, 10),
        reserves=(8, 7),
        van_starts=(79, 79, 79),
    ),
}

_BUNDLE = None


def load_bundle():
    global _BUNDLE
    if _BUNDLE is None:
        with gzip.open(ROOT / 'data/processed/dispatch/bundle.json.gz', 'rt') as f:
            _BUNDLE = json.load(f)
    return _BUNDLE


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_task_job(spec):
    date, period, env, cfg_name, method, iterations = spec
    b = load_bundle()
    dep_cfg = CONFIGS[cfg_name]
    world = make_world(b, date, 'task', period, 175, 1, env, battery=False, target_model='forecast')
    config = DispatchConfig(mode='task', method=method, battery=False, iterations=iterations,
                            seed=42, environment_seed=env)
    started = perf_counter()
    res = run_multi_depot(
        world, config,
        depots=dep_cfg['depots'],
        charging_places_per_depot=dep_cfg['charging'],
        reserves_per_depot=(0,) * len(dep_cfg['depots']),
        van_start_depots=dep_cfg['van_starts'],
    )
    runtime_ms = round((perf_counter() - started) * 1000, 1)
    m = res['metrics']
    return dict(
        config=cfg_name, mode='task', date=date, period=period, environment_seed=env,
        method=method, runtime_ms=runtime_ms, **{k: m[k] for k in TASK_KEYS},
    )


def run_ops_job(spec):
    if len(spec) == 6:
        date, days, env, cfg_name, method, iterations = spec
        stress = False
    else:
        date, days, env, cfg_name, method, iterations, stress = spec
    b = load_bundle()
    dep_cfg = CONFIGS[cfg_name]
    world = make_world(b, date, 'operations', 'morning', 175, days, env, battery=True, target_model='forecast')
    extra = dict(nominal_range_km=20.0, soc_min=0.05, soc_max=0.35) if stress else {}
    config = DispatchConfig(mode='operations', method=method, battery=True, iterations=iterations,
                            seed=42, environment_seed=env, **extra)
    started = perf_counter()
    res = run_multi_depot(
        world, config,
        depots=dep_cfg['depots'],
        charging_places_per_depot=dep_cfg['charging'],
        reserves_per_depot=dep_cfg['reserves'],
        van_start_depots=dep_cfg['van_starts'],
    )
    runtime_ms = round((perf_counter() - started) * 1000, 1)
    m = res['metrics']
    dm = res['depot_metrics']
    total_queue_entries = sum(v['queue_entries'] for v in dm.values())
    total_wait_min = sum(v['total_wait_minutes'] for v in dm.values())
    max_queue = max(v['max_queue'] for v in dm.values())
    max_wait = max(v['max_wait_minutes'] for v in dm.values())
    mean_charger_util = sum(v['charger_utilization'] * v['charging_places'] for v in dm.values()) / 20.0
    non_full = sum(v['non_full_releases'] for v in dm.values())
    return dict(
        config=cfg_name, mode='operations', date=date, days=days, environment_seed=env,
        method=method, runtime_ms=runtime_ms,
        total_queue_entries=total_queue_entries,
        mean_wait_minutes=round(total_wait_min / total_queue_entries, 2) if total_queue_entries else 0.0,
        max_wait_minutes=max_wait,
        max_queue=max_queue,
        charger_utilization=round(mean_charger_util, 4),
        non_full_releases=non_full,
        depot_metrics=dm,
        **{k: m[k] for k in OPS_KEYS},
    )


def agg_stats(rows, keys):
    out = dict(runs=len(rows))
    for k in keys:
        vals = [r[k] for r in rows if isinstance(r.get(k), (int, float)) and r[k] is not None]
        if vals:
            out[k] = dict(mean=round(mean(vals), 4), std=round(pstdev(vals), 4),
                          min=min(vals), max=max(vals))
    return out


def paired_diff(rows, cfg_a, cfg_b, key_fields, metric, lower_better=True):
    by_key = {}
    for r in rows:
        if r['config'] in (cfg_a, cfg_b):
            k = tuple(r[f] for f in key_fields)
            by_key.setdefault(k, {})[r['config']] = r[metric]
    diffs = [v[cfg_a] - v[cfg_b] for v in by_key.values()
             if cfg_a in v and cfg_b in v and v[cfg_a] is not None and v[cfg_b] is not None]
    if not diffs:
        return dict(pairs=0)
    better = sum(1 for d in diffs if (d < 0 if lower_better else d > 0))
    worse = sum(1 for d in diffs if (d > 0 if lower_better else d < 0))
    return dict(
        pairs=len(diffs),
        first_better=better,
        first_worse=worse,
        ties=len(diffs) - better - worse,
        mean_diff=round(mean(diffs), 4),
        std_diff=round(pstdev(diffs), 4),
        min_diff=round(min(diffs), 4),
        max_diff=round(max(diffs), 4),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--task-seeds', type=int, default=3)
    parser.add_argument('--ops-seeds', type=int, default=5)
    parser.add_argument('--ops-days', type=int, default=3)
    parser.add_argument('--task-iterations', type=int, default=200)
    parser.add_argument('--ops-iterations', type=int, default=100)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--out', default=str(ROOT / 'data/processed/geo05-depots'))
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    b = load_bundle()
    dates = b['dates']
    task_seeds = [2026 + i for i in range(args.task_seeds)]
    ops_seeds = [2026 + i for i in range(args.ops_seeds)]

    started = perf_counter()
    selection = select_model_depots(b)

    task_specs = [
        (d, p, e, cfg, 'sa', args.task_iterations)
        for p in PERIODS for d in dates for e in task_seeds
        for cfg in ('one_depot', 'two_depots')
    ]
    ops_specs = [
        (dates[0], args.ops_days, e, cfg, m, args.ops_iterations)
        for e in ops_seeds
        for cfg in ('one_depot', 'two_depots', 'two_depots_van_at_79')
        for m in METHODS
    ]

    stress_specs = [
        (dates[0], args.ops_days, e, cfg, 'sa', args.ops_iterations, True)
        for e in ops_seeds
        for cfg in ('one_depot', 'two_depots')
    ]

    with ProcessPoolExecutor(args.workers) as pool:
        task_rows = list(pool.map(run_task_job, task_specs))
        ops_rows = list(pool.map(run_ops_job, ops_specs))
        stress_rows = list(pool.map(run_ops_job, stress_specs))

    # Summarize task mode
    task_summary = {}
    for cfg in ('one_depot', 'two_depots'):
        part = [r for r in task_rows if r['config'] == cfg]
        entry = agg_stats(part, TASK_KEYS + ['runtime_ms'])
        entry['completed_runs'] = sum(1 for r in part if r['completed'])
        task_summary[cfg] = entry
    task_paired = {
        m: paired_diff(task_rows, 'two_depots', 'one_depot', ('date', 'period', 'environment_seed'), m, lower_better=(m != 'completed'))
        for m in ('distance_km', 'makespan_minutes', 'remaining_imbalance', 'vehicle_minutes')
    }

    # Summarize operations mode
    ops_summary = {}
    for cfg in ('one_depot', 'two_depots', 'two_depots_van_at_79'):
        ops_summary[cfg] = {}
        for m in METHODS:
            part = [r for r in ops_rows if r['config'] == cfg and r['method'] == m]
            ops_summary[cfg][m] = agg_stats(
                part,
                OPS_KEYS + ['total_queue_entries', 'mean_wait_minutes', 'max_wait_minutes',
                            'max_queue', 'charger_utilization', 'runtime_ms'],
            )
    ops_paired = {}
    for m in ('greedy', 'sa'):
        part = [r for r in ops_rows if r['method'] == m]
        ops_paired[m] = {
            k: paired_diff(part, 'two_depots', 'one_depot', ('date', 'days', 'environment_seed'), k,
                           lower_better=(k in ('distance_km', 'vehicle_minutes', 'unserved', 'energy_blocked',
                                               'empty_blocked', 'van_cost', 'service_penalty', 'terminal_return_cost')))
            for k in ('objective', 'operating_profit', 'served', 'unserved', 'energy_blocked', 'empty_blocked',
                      'distance_km', 'vehicle_minutes', 'collected', 'deployed', 'charged', 'charger_utilization')
        }

    # Conditional infrastructure sensitivity (implied max daily budget for 2nd depot if objective improves)
    sa_obj_diff = ops_paired['sa']['objective']['mean_diff']
    infra_sensitivity = dict(
        note='Model units only; real depot lease/CAPEX/OPEX rates are unknown.',
        ops_days=args.ops_days,
        sa_mean_objective_diff_two_minus_one=sa_obj_diff,
        implied_breakeven_model_units_per_day=round(sa_obj_diff / args.ops_days, 4) if sa_obj_diff is not None else None,
        sa_mean_profit_diff_two_minus_one=ops_paired['sa']['operating_profit']['mean_diff'],
    )

    manifest = dict(
        experiment='GEO-05',
        description='1 model depot (North Loop) vs 2 model depots (North Loop + East Phillips) under equal resources after OPT-03.',
        bundle_sha256=file_sha256(ROOT / 'data/processed/dispatch/bundle.json.gz'),
        sim_module_sha256=file_sha256(ROOT / 'scripts/geo05_depots.py'),
        benchmark_script_sha256=file_sha256(ROOT / 'scripts/benchmark_geo05_depots.py'),
        equal_resources=dict(
            fleet_size=175,
            zone_initial=160,
            total_depot_reserve=15,
            total_charging_places=20,
            vehicles=3,
            van_capacity=10,
            initial_van_cargo=0,
            refusal_penalty=100,
            speed_kmh=20,
            charge_minutes=240,
            return_weight=1.1,
        ),
        configs={k: {kk: list(vv) for kk, vv in v.items()} for k, v in CONFIGS.items()},
        task_seeds=task_seeds,
        ops_seeds=ops_seeds,
        ops_days=args.ops_days,
        task_iterations=args.task_iterations,
        ops_iterations=args.ops_iterations,
        sa_seed=42,
        wall_seconds=round(perf_counter() - started, 1),
    )

    stress_summary = {
        cfg: agg_stats(
            [r for r in stress_rows if r['config'] == cfg],
            OPS_KEYS + ['total_queue_entries', 'mean_wait_minutes', 'max_wait_minutes',
                        'max_queue', 'charger_utilization', 'runtime_ms'],
        )
        for cfg in ('one_depot', 'two_depots')
    }
    stress_paired = {
        k: paired_diff(stress_rows, 'two_depots', 'one_depot', ('date', 'days', 'environment_seed'), k,
                       lower_better=(k in ('distance_km', 'vehicle_minutes', 'unserved', 'energy_blocked',
                                           'empty_blocked', 'mean_wait_minutes', 'max_wait_minutes', 'max_queue')))
        for k in ('objective', 'served', 'unserved', 'distance_km', 'collected', 'deployed',
                  'charged', 'charger_utilization', 'total_queue_entries', 'mean_wait_minutes', 'max_queue')
    }

    summary = dict(
        manifest=manifest,
        static_selection=selection,
        task_mode=dict(summary=task_summary, paired_two_minus_one=task_paired),
        operations_mode=dict(summary=ops_summary, paired_two_minus_one=ops_paired,
                             infrastructure_sensitivity=infra_sensitivity),
        charging_stress_sensitivity=dict(
            description='Synthetic low-battery stress test (nominal_range_km=20, soc_min=0.05, soc_max=0.35) to exercise charging queues and 10+10 vs 20 charger split.',
            summary=stress_summary,
            paired_two_minus_one=stress_paired,
        ),
    )

    (out_dir / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    (out_dir / 'runs.json').write_text(json.dumps(dict(task=task_rows, operations=ops_rows, stress=stress_rows), ensure_ascii=False, indent=2) + '\n')

    # Compact CSV for operations runs
    csv_fields = ['config', 'method', 'environment_seed', 'days', 'served', 'unserved', 'energy_blocked',
                  'empty_blocked', 'maintenance_blocked', 'relocated', 'collected', 'deployed', 'charged',
                  'distance_km', 'vehicle_minutes', 'operating_profit', 'service_penalty',
                  'terminal_return_cost', 'objective', 'charger_utilization', 'total_queue_entries',
                  'mean_wait_minutes', 'max_queue', 'constraint_violations', 'runtime_ms']
    with (out_dir / 'operations_runs.csv').open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=csv_fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(ops_rows)

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
