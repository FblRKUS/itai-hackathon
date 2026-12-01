"""Run none / greedy / SA (and the official greedy baselines) on the shared benchmark v2.

    python scripts/run_shared_benchmark.py run --smoke --out /tmp/shared-smoke
    python scripts/run_shared_benchmark.py run                       # full 1000-case pack
    python scripts/run_shared_benchmark.py solve CASE.json --method sa --output sol.json
    python scripts/run_shared_benchmark.py evaluate CASE.json sol.json

Solutions are exactly {"routes": [...]} with explicit edge_ids on every stop and can be
fed to vendor/shared_benchmark/benchmark.py `evaluate`. Runtime columns are kept apart
from quality columns and are machine dependent.
"""

import argparse
import csv
import gzip
import hashlib
import json
import multiprocessing
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend import shared_benchmark as sb  # noqa: E402

DEFAULT_METHODS = ('none', 'greedy', 'sa', 'official_greedy_adapted', 'official_greedy_auto')
FIELDS = ['case_id', 'difficulty', 'period', 'method', 'routing_mode', 'seed', 'status', 'complete',
          'unmet_target', 'target_coverage', 'distance_km', 'makespan_minutes', 'vehicle_minutes',
          'reroute_count', 'deadline_minutes', 'lb_distance_km', 'selected', 'sa_proposals',
          'sa_accepted', 'sa_best_updates', 'solve_ms', 'eval_ms', 'notes']


def work(task):
    case, methods, seed, iterations, moves = task
    return [sb.run_method(case, method, seed, iterations, moves) for method in methods]


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def smoke_ids(cases):
    chosen = [c['id'] for c in cases if c['difficulty'] == 'edge']
    for level in ('easy', 'medium', 'hard'):
        for period in ('morning', 'daytime', 'evening', 'night'):
            chosen.append(next(c['id'] for c in cases if c['difficulty'] == level and c['period'] == period))
    return chosen


def summarize(rows):
    table = {}
    for method in sorted({r['method'] for r in rows}):
        mine = [r for r in rows if r['method'] == method]
        for level in ['all', 'edge', 'easy', 'medium', 'hard']:
            part = [r for r in mine if level == 'all' or r['difficulty'] == level]
            if not part:
                continue
            done = [r for r in part if r['status'] == 'valid' and r['complete']]
            table[f'{method}/{level}'] = {
                'cases': len(part), 'valid': sum(r['status'] == 'valid' for r in part),
                'invalid': sum(r['status'] != 'valid' for r in part), 'complete': len(done),
                'incomplete_valid': sum(r['status'] == 'valid' and not r['complete'] for r in part),
                'mean_distance_km_complete': statistics.fmean(r['distance_km'] for r in done) if done else None,
                'mean_makespan_min_complete': statistics.fmean(r['makespan_minutes'] for r in done) if done else None,
                'mean_solve_ms': statistics.fmean(r['solve_ms'] for r in part)}
    by = {(r['case_id'], r['method']): r for r in rows}
    ids = sorted({r['case_id'] for r in rows})
    pairs = {}
    for a, b in (('sa', 'greedy'), ('sa', 'official_greedy_adapted'), ('greedy', 'official_greedy_adapted')):
        both = [(by[(c, a)], by[(c, b)]) for c in ids
                if (c, a) in by and (c, b) in by and by[(c, a)].get('complete') and by[(c, b)].get('complete')]
        if both:
            pairs[f'{a}_vs_{b}'] = {'both_complete': len(both)}
            for key in ('distance_km', 'makespan_minutes'):
                name = key.split('_')[0]
                pairs[f'{a}_vs_{b}'].update({
                    f'{name}_better': sum(x[key] < y[key] - 1e-9 for x, y in both),
                    f'{name}_equal': sum(abs(x[key] - y[key]) <= 1e-9 for x, y in both),
                    f'{name}_worse': sum(x[key] > y[key] + 1e-9 for x, y in both)})
    return table, pairs


def load_case(ref):
    """A case file path, or an id from the bundled pack."""
    if Path(ref).exists():
        return sb.load_cases(ref)[0]
    return next(c for c in sb.load_cases() if c['id'] == str(ref))


def run(args):
    cases = sb.load_cases(args.cases)
    all_smoke = set(smoke_ids(cases)) if any(c['difficulty'] == 'edge' for c in cases) else set()
    if args.smoke:
        cases = [c for c in cases if c['id'] in all_smoke]
    if args.only:
        cases = [c for c in cases if c['id'] in set(args.only)]
    dirty = git('status', '--porcelain', '--', 'backend', 'scripts', 'tests', 'vendor')
    if dirty and not (args.allow_dirty or args.smoke):
        raise SystemExit('refusing a full run with uncommitted code (provenance); commit or --allow-dirty:\n' + dirty)
    workers = max(1, min(args.workers, 4))
    tasks = [(c, args.methods, args.seed, args.iterations, args.moves) for c in cases]
    with multiprocessing.Pool(workers) as pool:
        results = pool.map(work, tasks, chunksize=4)
    out = args.out
    (out / 'solutions').mkdir(parents=True, exist_ok=True)
    (out / 'metrics').mkdir(exist_ok=True)
    (out / 'cases').mkdir(exist_ok=True)
    rows = [row for result in results for row, _ in result]
    with open(out / 'results.csv', 'w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    cmap = {c['id']: c for c in cases}
    with open(out / 'solutions.jsonl.gz', 'wb') as raw:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as gz:
            for result in results:
                for row, solution in result:
                    if solution is None:
                        continue
                    line = {'case_id': row['case_id'], 'method': row['method'], 'selected': row['selected'],
                            'solution': solution}
                    gz.write((json.dumps(line, separators=(',', ':')) + '\n').encode())
                    if row['case_id'] in all_smoke and row['method'] in ('greedy', 'sa', 'official_greedy_adapted'):
                        stem = f"{row['case_id']}.{row['method']}"
                        (out / 'cases' / f"{row['case_id']}.json").write_text(
                            json.dumps(cmap[row['case_id']], indent=1) + '\n', encoding='utf-8')
                        (out / 'solutions' / f'{stem}.json').write_text(json.dumps(solution, indent=1) + '\n',
                                                                        encoding='utf-8')
                        metrics = sb.official().evaluate(cmap[row['case_id']], solution)
                        metrics.pop('final_stock', None)
                        (out / 'metrics' / f'{stem}.json').write_text(json.dumps(metrics, indent=1) + '\n',
                                                                      encoding='utf-8')
    table, pairs = summarize(rows)
    manifest = json.loads(sb.MANIFEST.read_text(encoding='utf-8'))
    evaluator = sha_file(sb.VENDOR / 'benchmark.py')
    summary = {
        'config': {'methods': args.methods, 'sa_seed': args.seed, 'sa_iterations': args.iterations,
                   'sa_moves_per_iteration': args.moves, 'workers': workers, 'smoke': args.smoke,
                   'cases_source': str(args.cases or 'default pack'), 'cases': len(cases),
                   'objective': 'lexicographic: complete/unmet, then distance_km, then makespan_minutes'},
        'provenance': {'git_commit': git('rev-parse', 'HEAD'), 'git_dirty_code': bool(dirty),
                       'source_archive_sha256': manifest['source']['archive_sha256'],
                       'rules_sha256': manifest['source']['rules_sha256'],
                       'vendored_evaluator_sha256': evaluator,
                       'source_modified': evaluator != manifest['source_files']['benchmark.py']['sha256'],
                       'pack_sha256': sha_file(sb.PACK),
                       'code_sha256': {p: sha_file(ROOT / p) for p in (
                           'backend/shared_benchmark.py', 'scripts/run_shared_benchmark.py',
                           'scripts/prepare_shared_benchmark.py')}},
        'by_method_level': table, 'paired': pairs,
        'note': 'Quality = official evaluate on explicit edge_ids (official_greedy_auto uses the evaluator router: '
                'separate table). Runtimes are separate and machine dependent. Synthetic data.'}
    (out / 'summary.json').write_text(json.dumps(summary, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    for key, value in table.items():
        if key.endswith('/all'):
            print(key, {k: value[k] for k in ('cases', 'valid', 'invalid', 'complete', 'incomplete_valid')})
    print(json.dumps(pairs, indent=1))
    primary = ('none', 'greedy', 'sa', 'official_greedy_adapted')
    return int(any(r['status'] != 'valid' for r in rows if r['method'] in primary))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    r = sub.add_parser('run')
    r.add_argument('--cases', type=Path, help='case .json, directory, or .jsonl.gz (default: bundled pack)')
    r.add_argument('--out', type=Path, default=ROOT / 'data' / 'processed' / 'shared-benchmark' / 'results')
    r.add_argument('--methods', nargs='+', default=list(DEFAULT_METHODS), choices=list(sb.METHODS + sb.BASELINES))
    r.add_argument('--seed', type=int, default=2026)
    r.add_argument('--iterations', type=int, default=150)
    r.add_argument('--moves', type=int, default=10)
    r.add_argument('--workers', type=int, default=4, help='capped at 4')
    r.add_argument('--smoke', action='store_true', help='9 controls + one case per difficulty x period')
    r.add_argument('--only', nargs='+', help='case ids')
    r.add_argument('--allow-dirty', action='store_true')
    s = sub.add_parser('solve')
    s.add_argument('case', help='case .json path or id from the pack')
    s.add_argument('--method', default='sa', choices=list(sb.METHODS))
    s.add_argument('--seed', type=int, default=2026)
    s.add_argument('--iterations', type=int, default=150)
    s.add_argument('--moves', type=int, default=10)
    s.add_argument('--output', type=Path, required=True)
    e = sub.add_parser('evaluate')
    e.add_argument('case', help='case .json path or id from the pack')
    e.add_argument('solution', type=Path)
    e.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.command == 'run':
        return run(args)
    case = load_case(args.case)
    if args.command == 'solve':
        row, solution = sb.run_method(case, args.method, args.seed, args.iterations, args.moves)
        if row['status'] != 'valid':
            raise SystemExit(f"invalid: {row['notes']}")
        args.output.write_text(json.dumps(solution, indent=1) + '\n', encoding='utf-8')
        print(json.dumps({k: row[k] for k in ('complete', 'unmet_target', 'distance_km', 'makespan_minutes', 'selected')}))
        return 0
    metrics, error = sb.evaluate_safe(case, sb.official().read_json(args.solution))
    if error:
        raise SystemExit(f'invalid: {error}')
    text = json.dumps(metrics, indent=1)
    if args.output:
        args.output.write_text(text + '\n', encoding='utf-8')
    print(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
