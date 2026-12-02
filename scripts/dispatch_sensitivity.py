"""Bounded, reproducible sensitivity runs of none/greedy/sa on the current Minneapolis dispatch (BENCH-03, ECON-01).

Two separate blocks, never mixed with the 216-run corpus of scripts/benchmark_dispatch.py:
  task        one-factor-at-a-time around the brief default (3 vans x 10, 20 km/h): optimizer seeds, SA budget,
              speed (brief scope) and capacity/vehicles (INFRASTRUCTURE scope: capacity != 10 is NOT brief-compliant).
  operations  economic rates (van cost multiplier, energy-refusal penalty multiplier) with re-planning, plus a
              decision-fixed re-pricing grid of the base runs.
The grid is fixed a priori (see DESIGN); no weight is fitted to any result. Quality metrics and runtime are kept
in separate summary blocks. Everything is synthetic model units, not operator data.
Writes data/processed/dispatch-sensitivity/{runs.json,summary.json,summary.csv}.
"""
import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
from statistics import mean, median, pstdev
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
import benchmark_dispatch as bd  # noqa: E402
from backend.dispatch import DispatchConfig, make_world, run_dispatch  # noqa: E402

# Fixed experiment protocol; the optional full_day UI slot is not part of this corpus.
PERIODS = ("morning", "daytime", "evening", "night")

FLEET = 175
SA_SEEDS = (42, 43, 44)
# task: name -> overrides of the brief default; brief allows 2-5 vans of capacity 10 (Week 14 p.22); our default is 3; capacity != 10 is outside the brief
TASK_BASE = dict(capacity=10, vehicles=3, speed_kmh=20, iterations=200, van_cost_multiplier=1.5, penalty_per_refusal=100)
TASK_CONDITIONS = {
    'base': {}, 'iter50': dict(iterations=50), 'iter800': dict(iterations=800),
    'speed15': dict(speed_kmh=15), 'speed25': dict(speed_kmh=25),
    'cap15': dict(capacity=15), 'cap20': dict(capacity=20),
    'veh4': dict(vehicles=4), 'veh5': dict(vehicles=5)}
# operations: economic rates; penalty 100 and van multiplier 1.5 are the documented model defaults
OPS_BASE = dict(capacity=10, vehicles=3, speed_kmh=20, iterations=100, van_cost_multiplier=1.5, penalty_per_refusal=100)
OPS_CONDITIONS = {
    'base': {}, 'van0.5': dict(van_cost_multiplier=0.5), 'van3': dict(van_cost_multiplier=3.0),
    'penalty50': dict(penalty_per_refusal=50), 'penalty300': dict(penalty_per_refusal=300),
    'penalty1000': dict(penalty_per_refusal=1000)}
REPRICE_VAN = (0.5, 1.5, 3.0)
REPRICE_PENALTY = (0, 50, 100, 300, 1000)
QUALITY = ['remaining_imbalance', 'distance_km', 'makespan_minutes', 'served', 'energy_blocked', 'operating_profit',
           'energy_penalty', 'service_penalty', 'objective']
HIGHER_BETTER = ('served', 'operating_profit', 'objective')
DESIGN = dict(
    rationale='Stratified subset to bound cost: every period (4) x two weekdays (first and third of the evaluation '
              'week) x two environment seeds for task; 3-day operations from the first weekday x five environment '
              'seeds x two target models. One-factor-at-a-time around the default, fixed before running; nothing was '
              'tuned on results. Greedy and none have no randomness; SA seeds change only the optimizer RNG, so each '
              'SA row is paired with the single greedy/none row of the same scenario and condition.',
    task_conditions=TASK_CONDITIONS, task_base=TASK_BASE, sa_seeds=list(SA_SEEDS),
    ops_conditions=OPS_CONDITIONS, ops_base=OPS_BASE, reprice_van=REPRICE_VAN, reprice_penalty=REPRICE_PENALTY,
    scope_note='scope=brief_default: 3 vans x capacity 10 (our default); brief_alternative: 2-5 vans x capacity 10, '
               'allowed by the brief (Week 14 p.22), fleet 150-200; outside_brief: capacity != 10 (or vans outside 2-5) '
               '- answers "what would bigger vans buy", never presented as compliant.')


def world_sha(world):
    payload = [world.initial, world.target_schedule, world.requests, world.depot_stock, world.horizon,
               world.start_hour, world.forecast_schedule]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]


def scope_of(p):
    if p['capacity'] != 10 or not 2 <= p['vehicles'] <= 5 or not 150 <= FLEET <= 200:
        return 'outside_brief'
    return 'brief_default' if p['vehicles'] == 3 else 'brief_alternative'


def job(spec):
    """One scenario x one condition: none, greedy and SA over all SA seeds on ONE shared World."""
    mode, date, period, env, days, battery, target, name, p, seeds = spec
    world = make_world(bd.bundle(), date, mode, period, FLEET, days, env, battery=battery, target_model=target)
    sha = world_sha(world)
    rows = []
    for method, seed in [('none', None), ('greedy', None)] + [('sa', s) for s in seeds]:
        config = DispatchConfig(mode=mode, method=method, battery=battery, iterations=p['iterations'],
                                seed=seed if seed is not None else 42, environment_seed=env, capacity=p['capacity'],
                                vehicles=p['vehicles'], speed_kmh=p['speed_kmh'],
                                van_cost_multiplier=p['van_cost_multiplier'],
                                energy_penalty=p['penalty_per_refusal'], empty_penalty=p['penalty_per_refusal'])
        started = perf_counter()
        result = run_dispatch(world, config)
        runtime = (perf_counter() - started) * 1000
        if world_sha(world) != sha:
            raise RuntimeError('run_dispatch mutated the shared World')
        rows.append(dict(mode=mode, date=date, period=period, environment_seed=env, days=days, battery=battery,
                         target_model=target, condition=name, scope=scope_of(p), fleet=FLEET, world_sha=sha,
                         **{k: p[k] for k in sorted(p)}, method=method, sa_seed=seed, runtime_ms=round(runtime, 1),
                         **{k: result['metrics'][k] for k in bd.KEYS}))
    return rows


def build_jobs(dates, task_seeds, ops_seeds, ops_days, task_conditions=None, ops_conditions=None):
    task_conditions = TASK_CONDITIONS if task_conditions is None else task_conditions
    ops_conditions = OPS_CONDITIONS if ops_conditions is None else ops_conditions
    jobs = [('task', d, per, e, 1, False, 'forecast', name, {**TASK_BASE, **o}, SA_SEEDS)
            for name, o in task_conditions.items() for per in PERIODS for d in dates for e in task_seeds]
    jobs += [('operations', bd.bundle()['dates'][0], 'morning', e, ops_days, True, t, name, {**OPS_BASE, **o}, (42,))
             for name, o in ops_conditions.items() for t in ('forecast', 'fleet') for e in ops_seeds]
    return jobs


# ---- analysis ------------------------------------------------------------------------------------
def stats(values):
    values = [v for v in values if v is not None]
    if not values:
        return dict(n=0)
    return dict(n=len(values), mean=round(mean(values), 4), std=round(pstdev(values), 4), min=min(values),
                max=max(values))


def paired_vs(rows, a, b, key, lower_better=True):
    """Pair every `a` row with the single `b` row of the same scenario+condition (identity from bd.pair_key).

    SA has one row per optimizer seed; none/greedy have exactly one, which is broadcast. Rows whose value is
    null (e.g. makespan of an unfinished task) are excluded from that metric only."""
    groups = {}
    for r in rows:
        groups.setdefault(bd.pair_key(r), {}).setdefault(r['method'], []).append(r)
    diffs = []
    for g in groups.values():
        if a not in g or b not in g:
            continue
        if len(g[b]) != 1:
            raise ValueError(f'reference method {b} must be unique per scenario, got {len(g[b])}')
        ref = g[b][0][key]
        diffs += [r[key] - ref for r in g[a] if r[key] is not None and ref is not None]
    better = sum(1 for d in diffs if (d < 0 if lower_better else d > 0))
    worse = sum(1 for d in diffs if (d > 0 if lower_better else d < 0))
    return dict(pairs=len(diffs), first_better=better, first_worse=worse, ties=len(diffs) - better - worse,
                mean_difference=round(mean(diffs), 4) if diffs else None)


def method_block(rows):
    out = {}
    for m in bd.METHODS:
        part = [r for r in rows if r['method'] == m]
        out[m] = dict(runs=len(part), completed_runs=sum(1 for r in part if r['completed']),
                      quality={k: stats([r.get(k) for r in part]) for k in QUALITY})
    return out


def runtime_block(rows):
    out = {}
    for m in bd.METHODS:
        v = sorted(r['runtime_ms'] for r in rows if r['method'] == m)
        out[m] = dict(n=len(v), mean_ms=round(mean(v), 1), median_ms=round(median(v), 1), max_ms=v[-1]) if v else dict(n=0)
    return out


def seed_spread(rows):
    """Per scenario, how much SA outcomes differ across optimizer seeds (same World, same everything else)."""
    groups = {}
    for r in rows:
        if r['method'] == 'sa':
            groups.setdefault(bd.pair_key(r), []).append(r)
    spread = [max(r['remaining_imbalance'] for r in g) - min(r['remaining_imbalance'] for r in g)
              for g in groups.values()]
    disagree = sum(1 for g in groups.values() if len({bool(r['completed']) for r in g}) > 1)
    return dict(scenarios=len(groups), remaining_range_mean=round(mean(spread), 4) if spread else None,
                remaining_range_max=max(spread) if spread else None, completed_flag_disagrees=disagree)


def reprice(row, van, penalty, base_van=OPS_BASE['van_cost_multiplier']):
    """Objective of a FIXED trajectory under other rates: van cost and terminal return scale with the multiplier."""
    scale = van / base_van
    # New rows use the uniform refusal objective; old archives retain their original energy-only protocol.
    blocked = row['unserved'] if 'service_penalty' in row else row['energy_blocked'] + row['maintenance_blocked']
    return (row['revenue'] - row['van_cost'] * scale - row['charging_cost'] - penalty * blocked
            - row['terminal_return_cost'] * scale)


def reprice_grid(rows):
    out = {}
    for target in ('forecast', 'fleet'):
        part = [r for r in rows if r['condition'] == 'base' and r['target_model'] == target]
        for van in REPRICE_VAN:
            for pen in REPRICE_PENALTY:
                cell = {m: round(mean(reprice(r, van, pen) for r in part if r['method'] == m), 2) for m in bd.METHODS}
                cell['greedy_minus_none'] = round(cell['greedy'] - cell['none'], 2)
                cell['sa_minus_none'] = round(cell['sa'] - cell['none'], 2)
                out[f'{target}|van{van}|pen{pen}'] = cell
    return out


def analyze(rows):
    task = [r for r in rows if r['mode'] == 'task']
    ops = [r for r in rows if r['mode'] == 'operations']
    out = dict(task={}, operations={})
    for name in dict.fromkeys(r['condition'] for r in task):
        part = [r for r in task if r['condition'] == name]
        out['task'][name] = dict(
            scope=part[0]['scope'], parameters={k: part[0][k] for k in TASK_BASE},
            scenarios=len({bd.pair_key(r) for r in part}), quality=method_block(part), runtime=runtime_block(part),
            sa_seed_spread=seed_spread(part),
            sa_vs_greedy={k: paired_vs(part, 'sa', 'greedy', k, k not in HIGHER_BETTER)
                          for k in ('remaining_imbalance', 'distance_km', 'makespan_minutes')},
            greedy_vs_none={k: paired_vs(part, 'greedy', 'none', k) for k in ('remaining_imbalance', 'distance_km')})
        if name == 'base':
            out['task'][name]['by_period'] = {
                p: dict(quality=method_block([r for r in part if r['period'] == p]),
                        sa_vs_greedy_remaining=paired_vs([r for r in part if r['period'] == p], 'sa', 'greedy',
                                                         'remaining_imbalance'))
                for p in PERIODS}
    for target in ('forecast', 'fleet'):
        for name in dict.fromkeys(r['condition'] for r in ops):
            part = [r for r in ops if r['condition'] == name and r['target_model'] == target]
            out['operations'][f'{target}|{name}'] = dict(
                parameters={k: part[0][k] for k in OPS_BASE}, scenarios=len({bd.pair_key(r) for r in part}),
                quality=method_block(part), runtime=runtime_block(part),
                greedy_vs_none_objective=paired_vs(part, 'greedy', 'none', 'objective', False),
                sa_vs_none_objective=paired_vs(part, 'sa', 'none', 'objective', False),
                sa_vs_greedy_objective=paired_vs(part, 'sa', 'greedy', 'objective', False))
    out['reprice_fixed_trajectories'] = reprice_grid(ops) if ops else {}
    out['violations_total'] = sum(r['constraint_violations'] for r in rows)
    return out


def check_shared_worlds(rows):
    """Same scenario => same World for every method and condition; raises if a scenario saw two worlds."""
    seen = {}
    for r in rows:
        key = (r['mode'], r['date'], r['period'], r['environment_seed'], r['days'], r['battery'], r['target_model'])
        if seen.setdefault(key, r['world_sha']) != r['world_sha']:
            raise RuntimeError(f'scenario {key} was run on different Worlds')
    return len(seen)


def git_state():
    def run(*a):
        return subprocess.run(['git', *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return dict(revision=run('rev-parse', 'HEAD'), dirty=bool(run('status', '--porcelain', '--', 'backend', 'scripts')),
                engine_sha256=hashlib.sha256((ROOT / 'backend/dispatch.py').read_bytes()).hexdigest()[:16])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--task-seeds', type=int, default=2)
    parser.add_argument('--ops-seeds', type=int, default=5)
    parser.add_argument('--ops-days', type=int, default=3)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--out', default=str(ROOT / 'data/processed/dispatch-sensitivity'))
    args = parser.parse_args()
    dates = bd.bundle()['dates']
    dates = [dates[0], dates[2]]
    started = perf_counter()
    jobs = build_jobs(dates, [2026 + i for i in range(args.task_seeds)], [2026 + i for i in range(args.ops_seeds)],
                      args.ops_days)
    with ProcessPoolExecutor(args.workers) as pool:
        rows = [r for group in pool.map(job, jobs) for r in group]
    scenarios = check_shared_worlds(rows)
    summary = dict(
        description='SYNTHETIC sensitivity runs on the prepared Minneapolis graph; model units, not operator results.',
        engine=git_state(), command='python scripts/dispatch_sensitivity.py ' + ' '.join(sys.argv[1:]),
        parameters=dict(fleet=FLEET, dates=dates, task_seeds=args.task_seeds, ops_seeds=args.ops_seeds,
                        ops_days=args.ops_days, workers=args.workers, rows=len(rows), distinct_worlds=scenarios,
                        wall_seconds=round(perf_counter() - started, 1),
                        runtime_note='runtime_ms measured inside a parallel pool: relative, not benchmark-grade'),
        design=DESIGN, **analyze(rows))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'runs.json').write_text(json.dumps(rows, indent=1, ensure_ascii=False) + '\n')
    (out / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n')
    with (out / 'summary.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary['parameters']))


if __name__ == '__main__':
    main()
