"""Build the compact shared-benchmark pack from Egor's archive (no extractall).

Only an allowlist of members is read with ZipFile.read(); results/, __pycache__ and
anything else is never touched. Vendored files are byte-identical to the archive.

    python scripts/prepare_shared_benchmark.py /tmp/itai-shared-benchmark-v2/14856_benchmarks_v2.zip /tmp/itai-shared-benchmark-v2/14855_uniform_rules_for_everyone.txt
"""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.shared_benchmark import canonical  # noqa: E402

ARCHIVE_SHA256 = '7dd6c9f8ff074483a3a477e8caa593c422783af6204f1bae64c200c528e63d7d'
SOURCE_URL = 'https://t.me/c/2925855228/14282/14856'
RULES_SHA256 = '52026633e62d9f617e93577156daa4ea9b5dd2962076df2305ca862f2dbbe1ef'
RULES_NAME = '14855_uniform_rules_for_everyone.txt'
ACCEPTANCE_URLS = ['https://t.me/c/3930028457/384', 'https://t.me/c/3930028457/385',
                   'https://t.me/c/3930028457/14855', 'https://t.me/c/3930028457/14856']
CASE_RE = re.compile(r'^benchmarks_v2/cases/[A-Za-z0-9_]+\.json$')
REF_RE = re.compile(r'^benchmarks_v2/reference/[A-Za-z0-9_]+\.json$')
VENDORED = ('benchmarks_v2/benchmark.py', 'benchmarks_v2/README.md')
HASH_ONLY = ('benchmarks_v2/generate.py', 'benchmarks_v2/test_benchmark.py', 'benchmarks_v2/manifest.json')
MAX_MEMBER = 2_000_000
EXPECTED_CASES = 1000


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('rules', type=Path, help='14855_uniform_rules_for_everyone.txt')
    parser.add_argument('--vendor', type=Path, default=ROOT / 'vendor' / 'shared_benchmark')
    parser.add_argument('--data', type=Path, default=ROOT / 'data' / 'processed' / 'shared-benchmark')
    args = parser.parse_args()
    raw = args.archive.read_bytes()
    if sha(raw) != ARCHIVE_SHA256:
        raise SystemExit(f'archive SHA-256 mismatch: {sha(raw)}')
    rules = args.rules.read_bytes()
    if sha(rules) != RULES_SHA256:
        raise SystemExit(f'rules SHA-256 mismatch: {sha(rules)}')
    z = zipfile.ZipFile(args.archive)
    members = {i.filename: i for i in z.infolist()}

    def read(name):
        info = members[name]
        if info.file_size > MAX_MEMBER or '..' in name.split('/') or name.startswith('/'):
            raise SystemExit(f'refusing member {name}')
        return z.read(name)

    case_names = sorted(n for n in members if CASE_RE.match(n))
    ref_names = sorted(n for n in members if REF_RE.match(n))
    if len(case_names) != EXPECTED_CASES:
        raise SystemExit(f'expected {EXPECTED_CASES} cases, found {len(case_names)}')
    source_manifest = json.loads(read('benchmarks_v2/manifest.json'))
    declared = {c['id']: c for c in source_manifest['cases']}

    args.vendor.mkdir(parents=True, exist_ok=True)
    args.data.mkdir(parents=True, exist_ok=True)
    source_files = {}
    for name in VENDORED + HASH_ONLY:
        data = read(name)
        base = name.split('/')[-1]
        source_files[base] = {'sha256': sha(data), 'bytes': len(data), 'vendored': name in VENDORED}
        if name in VENDORED:
            (args.vendor / base).write_bytes(data)
    (args.vendor / RULES_NAME).write_bytes(rules)
    source_files[RULES_NAME] = {'sha256': sha(rules), 'bytes': len(rules), 'vendored': True}
    (args.vendor / 'reference').mkdir(exist_ok=True)
    for name in ref_names:
        data = read(name)
        base = name.split('/')[-1]
        source_files['reference/' + base] = {'sha256': sha(data), 'bytes': len(data), 'vendored': True}
        (args.vendor / 'reference' / base).write_bytes(data)

    entries, lines = [], []
    for name in case_names:
        data = read(name)
        case = json.loads(data.decode('utf-8-sig'))
        if f"benchmarks_v2/cases/{case['id']}.json" != name:
            raise SystemExit(f'id/file mismatch {name}')
        if sha(data) != declared[case['id']]['sha256']:
            raise SystemExit(f'source manifest hash mismatch for {case["id"]}')
        line = canonical(case)
        lines.append(line)
        stations = case['stations']
        entries.append({
            'id': case['id'], 'difficulty': case['difficulty'], 'period': case['period'],
            'seed': case.get('seed'), 'source_sha256': sha(data), 'normalized_sha256': sha(line.encode()),
            'nodes': len(case['nodes']), 'edges': len(case['edges']), 'stations': len(stations),
            'trucks': len(case['trucks']), 'truck_capacities': sorted({t['capacity'] for t in case['trucks']}),
            'events': len(case['events']), 'closed_edges': sum(len(e['edge_ids']) for e in case['events']),
            'deadline_minutes': case['deadline_minutes'], 'schema_version': case['version'],
            'distance_model': case['distance_model'], 'synthetic': case['synthetic'],
            'schema_keys': sorted(case),
            'total_available': sum(s['available'] for s in stations),
            'total_target': sum(s['target'] for s in stations),
            'total_deficit': sum(max(0, s['target'] - s['available']) for s in stations),
        })
    with open(args.data / 'cases.jsonl.gz', 'wb') as raw_out:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw_out, mtime=0, compresslevel=9) as gz:
            gz.write(('\n'.join(lines) + '\n').encode('utf-8'))
    manifest = {
        'version': 1, 'synthetic': True,
        'source': {'archive_sha256': ARCHIVE_SHA256, 'publication': SOURCE_URL,
                   'accepted_after': ACCEPTANCE_URLS, 'author': 'Egor (student)', 'rules_sha256': RULES_SHA256,
                   'license': 'none stated in archive; vendored unchanged for course use, attribution kept'},
        'source_files': source_files, 'total_cases': len(entries), 'cases': entries,
    }
    (args.data / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + '\n',
                                             encoding='utf-8')
    print(f'{len(entries)} cases -> {args.data}; vendored {len(ref_names) + len(VENDORED) + 1} files -> {args.vendor}')


if __name__ == '__main__':
    main()
