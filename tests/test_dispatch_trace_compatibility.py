"""QA-09: compatibility is narrow, reproducible, and rejects model/input tampering."""
import copy
import gzip
import json

import pytest

from scripts.replay_multistop_trace import (
    BUNDLE, MANIFEST, TRACE, digest, load_trace_bundle, prepare_manifest, replay,
)


def test_manifest_compares_every_original_field_and_replays_offline(tmp_path):
    current = json.loads(gzip.decompress(BUNDLE.read_bytes()))
    original = {k: v for k, v in current.items() if k != 'road_names'}
    # Original JSON order and encoding also reproduce the original decompressed bytes.
    packed = gzip.compress(json.dumps(original, ensure_ascii=False, separators=(',', ':')).encode(), mtime=0)
    old = tmp_path / 'original.json.gz'
    old.write_bytes(packed)
    manifest = json.loads(MANIFEST.read_text())
    # Compare semantics independently of platform-specific gzip output.
    regenerated = prepare_manifest(old, BUNDLE)
    for key in ('original_semantic_sha256', 'unchanged_fields', 'added_fields', 'current_bundle_sha256'):
        assert regenerated[key] == manifest[key]
    assert set(manifest['unchanged_fields']) == set(original)
    assert replay() == []


@pytest.mark.parametrize('field', list(json.loads(MANIFEST.read_text())['unchanged_fields']) + ['road_names', 'extra'])
def test_runtime_rejects_changed_bundle_bytes_even_for_labels(field, tmp_path):
    bundle = json.loads(gzip.decompress(BUNDLE.read_bytes()))
    bundle[field] = 'tampered'
    changed = tmp_path / 'bundle.json.gz'
    changed.write_bytes(gzip.compress(json.dumps(bundle).encode(), mtime=0))
    ref = json.loads(TRACE.read_text())['reference']
    with pytest.raises(ValueError, match='SHA'):
        load_trace_bundle(ref, changed)


def test_even_a_new_byte_hash_cannot_certify_changed_model_data(tmp_path):
    bundle = json.loads(gzip.decompress(BUNDLE.read_bytes()))
    bundle['graph']['edges'][0][2] += 0.001
    changed = tmp_path / 'bundle.json.gz'
    changed.write_bytes(gzip.compress(json.dumps(bundle).encode(), mtime=0))
    manifest = json.loads(MANIFEST.read_text())
    manifest['current_bundle_sha256'] = digest(changed.read_bytes())
    path = tmp_path / 'manifest.json'
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='model data'):
        load_trace_bundle(json.loads(TRACE.read_text())['reference'], changed, path)


def test_manifest_generation_rejects_model_changes_and_wrong_provenance(tmp_path):
    current = json.loads(gzip.decompress(BUNDLE.read_bytes()))
    original = {k: v for k, v in current.items() if k != 'road_names'}
    original['depot'] += 1
    path = tmp_path / 'old.json.gz'
    path.write_bytes(gzip.compress(json.dumps(original).encode(), mtime=0))
    with pytest.raises(ValueError, match='fields differ'):
        prepare_manifest(path, BUNDLE)
    ref = copy.deepcopy(json.loads(TRACE.read_text())['reference'])
    ref['bundle_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='SHA'):
        load_trace_bundle(ref)
