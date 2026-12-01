"""Single-trip baseline vs multi-stop outings on identical task scenarios (does not touch other benchmarks).

4 periods x 5 weekdays (2024-06-10..14) x environment seeds 2026-2028; none, greedy, SA seeds 42/43/44, each with
multistop off and on. Every multi-stop result is replayed by backend.dispatch_routes.verify_trace.
Writes data/processed/dispatch-multistop/{config.json,runs.json,summary.json,summary.csv,serial_timing.json,trace_*.json}.
"""
import csv
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import platform
import subprocess
from statistics import mean
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.dispatch import DispatchConfig, make_world, run_dispatch  # noqa: E402
from backend.dispatch_routes import verify_trace  # noqa: E402

OUT = ROOT / 'data/processed/dispatch-multistop'
PERIODS = ['morning', 'daytime', 'evening', 'night']
DATES = ['2024-06-10', '2024-06-11', '2024-06-12', '2024-06-13', '2024-06-14']
ENVS = [2026, 2027, 2028]
SA_SEEDS = [42, 43, 44]
ITERATIONS = 200
KEYS = ['remaining_imbalance', 'completed', 'makespan_minutes', 'distance_km', 'vehicle_minutes', 'relocated',
        'replans', 'constraint_violations', 'objective']
_bundle = None


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def provenance():
    """Exact code state of the run. `tracked_changes` must be empty for a clean, reproducible artifact."""
    files = ['backend/dispatch.py', 'backend/dispatch_routes.py', 'backend/routing.py', 'scripts/benchmark_multistop.py',
             'data/processed/dispatch/bundle.json.gz']
    return dict(git_revision=git('rev-parse', 'HEAD'), git_branch=git('rev-parse', '--abbrev-ref', 'HEAD'),
                tracked_changes=[l for l in git('status', '--porcelain', '--untracked-files=no').splitlines()
                                 if 'data/processed/dispatch-multistop' not in l],
                sha256={f: sha256(ROOT / f) for f in files}, python=platform.python_version())


def bundle():
    global _bundle
    if _bundle is None:
        with gzip.open(ROOT / 'data/processed/dispatch/bundle.json.gz', 'rt') as f:
            _bundle = json.load(f)
    return _bundle


def variants():
    yield 'none', 42, False
    for ms in (False, True):
        yield 'greedy', 42, ms
        for seed in SA_SEEDS:
            yield 'sa', seed, ms


def one(spec):
    period, date, env, method, seed, ms = spec
    world = make_world(bundle(), date, 'task', period, 175, 1, env)
    config = DispatchConfig(mode='task', method=method, iterations=ITERATIONS, seed=seed, environment_seed=env,
                            multistop=ms)
    started = perf_counter()
    result = run_dispatch(world, config)
    runtime = (perf_counter() - started) * 1000
    bad = verify_trace(world, config, result) if method != 'none' else []
    row = dict(period=period, date=date, environment_seed=env, method=method, optimizer_seed=seed, multistop=ms,
               runtime_ms=round(runtime, 1), trace_violations=len(bad),
               **{k: result['metrics'][k] for k in KEYS})
    return row, result if (period, date, env, method, seed, ms) == ('morning', '2024-06-10', 2026, 'sa', 42, True) else None


def summarize(rows):
    out = []
    for period in PERIODS:
        for method, ms in sorted({(r['method'], r['multistop']) for r in rows}):
            part = [r for r in rows if r['period'] == period and r['method'] == method and r['multistop'] == ms]
            done = [r for r in part if r['completed']]
            out.append(dict(period=period, method=method, multistop=ms, runs=len(part), completed=len(done),
                            remaining_mean=round(mean(r['remaining_imbalance'] for r in part), 3),
                            distance_km_mean=round(mean(r['distance_km'] for r in part), 2),
                            vehicle_minutes_mean=round(mean(r['vehicle_minutes'] for r in part), 1),
                            makespan_completed_mean=round(mean(r['makespan_minutes'] for r in done), 1) if done else None,
                            runtime_ms_mean=round(mean(r['runtime_ms'] for r in part), 1),
                            violations=sum(r['constraint_violations'] + r['trace_violations'] for r in part)))
    return out


def write_trace(trace):
    """Full replayable trace of the sample run: geometry (path/roads/segments) and a reference to the exact World."""
    moves = [{k: m[k] for k in ('id', 'truck_id', 'departure', 'arrival', 'origin', 'destination', 'action', 'quantity',
                                'distance_km', 'completed', 'path', 'roads', 'segments')} for m in trace['moves']]
    ref = dict(bundle='data/processed/dispatch/bundle.json.gz', bundle_sha256=sha256(ROOT / 'data/processed/dispatch/bundle.json.gz'),
               world=dict(function='backend.dispatch.make_world', args=['<bundle>', '2024-06-10', 'task', 'morning', 175, 1, 2026]),
               config=dict(method='sa', optimizer_seed=42, iterations=ITERATIONS, multistop=True, environment_seed=2026),
               provenance=provenance(),
               verify='backend.dispatch_routes.verify_trace(world, config, trace) (edge-level replay uses the world graph '
                      'and the events below)')
    (OUT / 'trace_morning_2024-06-10_env2026_sa42_multistop.json').write_text(json.dumps(dict(
        reference=ref, metrics=trace['metrics'], events=trace['events'], route_sheets=trace['route_sheets'], moves=moves,
        frames=[trace['frames'][0], trace['frames'][-1]]), indent=1))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    specs = [(p, d, e, m, s, ms) for p in PERIODS for d in DATES for e in ENVS for m, s, ms in variants()]
    with ProcessPoolExecutor(4) as pool:
        pairs = list(pool.map(one, specs, chunksize=6))
    rows = [r for r, _ in pairs]
    trace = next(t for _, t in pairs if t)
    summary = summarize(rows)
    flags = dict(single_trip=dict(multistop=False), multistop=dict(multistop=True, tour_pairs=DispatchConfig().tour_pairs))
    defaults = DispatchConfig()
    (OUT / 'config.json').write_text(json.dumps(dict(
        provenance=provenance(), periods=PERIODS, dates=DATES, environment_seeds=ENVS, sa_seeds=SA_SEEDS,
        iterations=ITERATIONS, fleet=175, vehicles=defaults.vehicles, capacity=defaults.capacity,
        speed_kmh=defaults.speed_kmh, mode='task', processes=4, variants=flags,
        original_baseline_reference=dict(commits='53bcbcc/6b105e4', note='single-trip rows of the original benchmark; '
        'kept separately, never overwritten by this run; this run re-measures single-trip on the current engine')), indent=1))
    (OUT / 'runs.json').write_text(json.dumps(rows, indent=1))
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=1))
    with open(OUT / 'summary.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]))
        w.writeheader()
        w.writerows(summary)
    write_trace(trace)
    serial = []   # one scenario, run one after another in this process (no pool contention)
    for m, s, ms in variants():
        world = make_world(bundle(), '2024-06-10', 'task', 'morning', 175, 1, 2026)
        t = perf_counter()
        run_dispatch(world, DispatchConfig(mode='task', method=m, iterations=ITERATIONS, seed=s, environment_seed=2026, multistop=ms))
        serial.append(dict(method=m, optimizer_seed=s, multistop=ms, runtime_ms=round((perf_counter() - t) * 1000, 1)))
    (OUT / 'serial_timing.json').write_text(json.dumps(serial, indent=1))
    for row in summary:
        print(row)


if __name__ == '__main__':
    if '--trace-only' in sys.argv:   # regenerate only the sample trace (does not touch runs/summary)
        OUT.mkdir(parents=True, exist_ok=True)
        write_trace(one(('morning', '2024-06-10', 2026, 'sa', 42, True))[1])
    else:
        main()
