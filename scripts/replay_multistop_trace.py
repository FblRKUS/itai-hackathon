"""Offline replay of an archived trace, with exact bundle or checked semantic compatibility.

The compatibility manifest is prepared once from BOTH gzip inputs. Runtime needs only
the committed current bundle, manifest and trace; no Git, network or original cache.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MANIFEST = ROOT / 'data/processed/dispatch-multistop/bundle-compatibility.json'
TRACE = MANIFEST.parent / 'trace_morning_2024-06-10_env2026_sa42_multistop.json'
BUNDLE = ROOT / 'data/processed/dispatch/bundle.json.gz'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def semantic_digest(value):
    return digest(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode())


def prepare_manifest(original, current):
    """Fail unless every original field is unchanged and only display labels were added."""
    old_bytes, new_bytes = Path(original).read_bytes(), Path(current).read_bytes()
    old, new = json.loads(gzip.decompress(old_bytes)), json.loads(gzip.decompress(new_bytes))
    if set(new) - set(old) != {'road_names'} or 'road_names' in old:
        raise ValueError('expected only the addition of road_names')
    if set(old) - set(new) or any(old[k] != new[k] for k in old):
        raise ValueError('original bundle fields differ')
    return dict(version=1, original_bundle_sha256=digest(old_bytes), current_bundle_sha256=digest(new_bytes),
                original_semantic_sha256=semantic_digest(old),
                unchanged_fields={k: semantic_digest(old[k]) for k in sorted(old)},
                added_fields=['road_names'],
                rule='All original JSON fields are identical; only road_names display labels were added. '
                     'Replay reconstructs the original field set; no model fields are ignored.')


def load_trace_bundle(reference, bundle_path=BUNDLE, manifest_path=MANIFEST):
    packed = Path(bundle_path).read_bytes()
    actual = digest(packed)
    bundle = json.loads(gzip.decompress(packed))
    if actual == reference['bundle_sha256']:
        return bundle
    manifest = json.loads(Path(manifest_path).read_text())
    if (manifest['version'] != 1 or manifest['added_fields'] != ['road_names']
            or actual != manifest['current_bundle_sha256']
            or reference['bundle_sha256'] != manifest['original_bundle_sha256']):
        raise ValueError('bundle SHA does not match the trace or its compatibility manifest')
    fields = manifest['unchanged_fields']
    if set(bundle) != set(fields) | {'road_names'} or 'road_names' in fields:
        raise ValueError('unexpected bundle field set')
    original = {k: bundle[k] for k in fields}
    if (any(semantic_digest(original[k]) != expected for k, expected in fields.items())
            or semantic_digest(original) != manifest['original_semantic_sha256']):
        raise ValueError('model data differ from the original bundle')
    return original


def replay(trace_path=TRACE, bundle_path=BUNDLE, manifest_path=MANIFEST):
    from backend.dispatch import DispatchConfig, make_world
    from backend.dispatch_routes import verify_trace
    trace = json.loads(Path(trace_path).read_text())
    ref = trace['reference']
    bundle = load_trace_bundle(ref, bundle_path, manifest_path)
    if ref['world']['function'] != 'backend.dispatch.make_world':
        raise ValueError('unsupported world builder')
    world = make_world(bundle, *ref['world']['args'][1:])
    config = dict(ref['config'])
    config['seed'] = config.pop('optimizer_seed')
    return verify_trace(world, DispatchConfig(**config), trace)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-manifest', type=Path, metavar='ORIGINAL_BUNDLE')
    parser.add_argument('--bundle', type=Path, default=BUNDLE)
    args = parser.parse_args()
    if args.prepare_manifest:
        MANIFEST.write_text(json.dumps(prepare_manifest(args.prepare_manifest, args.bundle), indent=2) + '\n')
    else:
        violations = replay(bundle_path=args.bundle)
        print(json.dumps(dict(violations=violations)))
        sys.exit(bool(violations))
