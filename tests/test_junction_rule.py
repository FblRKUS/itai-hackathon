import hashlib
import json
import sys
from pathlib import Path

import networkx as nx
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_dispatch as pd  # noqa: E402


def cross(**rows):
    empty = {f'{e}_XSTREET_{i}': None for e in 'FT' for i in (1, 2, 3)}
    return {str(g): {**empty, **rows.get(str(g), {})} for g in (1, 2, 3)}


HW, LO = (1, 'I 1', 'A10', 'T'), (2, 'MAIN ST', 'A40', 'T')


def test_mutual_confirms():
    assert pd.corroborated([HW, LO], cross(**{'1': {'T_XSTREET_1': 'MAIN ST'}, '2': {'T_XSTREET_2': 'I 1'}}))


def test_one_sided_does_not():
    assert not pd.corroborated([HW, LO], cross(**{'1': {'T_XSTREET_1': 'MAIN ST'}}))
    assert not pd.corroborated([HW, LO], cross(**{'2': {'T_XSTREET_1': 'I 1'}}))


def test_empty_does_not():
    assert not pd.corroborated([HW, LO], cross(**{'1': {}, '2': {}}))


def test_foreign_street_does_not():
    assert not pd.corroborated([HW, LO], cross(**{'1': {'T_XSTREET_1': 'ELM ST'}, '2': {'T_XSTREET_1': 'ELM ST'}}))


def test_wrong_end_or_foreign_class_does_not():
    mutual = cross(**{'1': {'F_XSTREET_1': 'MAIN ST'}, '2': {'T_XSTREET_1': 'I 1'}})  # HW names it at the other end
    assert not pd.corroborated([HW, LO], mutual)
    ramp = (3, 'RAMP', 'A63', 'T')  # neither HIGH nor LOCAL: mutual mention with it is irrelevant
    both = cross(**{'1': {'T_XSTREET_1': 'RAMP'}, '3': {'T_XSTREET_1': 'I 1'}})
    assert not pd.corroborated([HW, ramp], both)


def _roads():
    """Two strongly connected triangles (freeway, local) meeting only at one xy point P."""
    to_ll = Transformer.from_crs(26915, 4326, always_xy=True).transform
    P, pts = (478000, 4980000), {}
    pts['X'], pts['Y'], pts['A'], pts['B'] = (478500, 4980000), (478250, 4980400), (477500, 4980000), (477750, 4980400)
    pts['P'] = P

    def seg(gid, name, cls, s, e):
        line = {'type': 'LineString', 'coordinates': [list(to_ll(*pts[s])), list(to_ll(*pts[e]))]}
        return {'geometry': line, 'properties': dict(GBSID=gid, STREETALL=name, F_CLASS=cls, ONEWAY='B', RuleID=2)}
    return [seg(1, 'I 1', 'A10', 'P', 'X'), seg(2, 'I 1', 'A10', 'X', 'Y'), seg(3, 'I 1', 'A10', 'Y', 'P'),
            seg(4, 'MAIN ST', 'A40', 'P', 'A'), seg(5, 'MAIN ST', 'A40', 'A', 'B'), seg(6, 'MAIN ST', 'A40', 'B', 'P')], P


def test_split_gives_separate_graph_nodes_in_same_xy():
    project = Transformer.from_crs(4326, 26915, always_xy=True).transform
    unproject = Transformer.from_crs(26915, 4326, always_xy=True).transform
    roads, P = _roads()
    mixed = pd.mixed_nodes(roads, project)
    assert list(mixed) == [P]
    joined = pd.build_graph(roads, project, unproject, set())
    assert P in joined and not any(len(n) == 3 for n in joined)
    assert nx.is_strongly_connected(joined)  # unsplit: a transition between sides exists
    split = pd.build_graph(roads, project, unproject, {P})
    assert {P, P + (1,)} <= set(split)  # two distinct graph nodes at one xy
    comps = list(nx.strongly_connected_components(split))
    assert len(comps) == 2  # both sides keep their own SCC: not removed by the component cut
    ids = lambda n: {d['road_id'] for _, _, d in split.edges(n, data=True)} | {d['road_id'] for _, _, d in split.in_edges(n, data=True)}
    assert ids(P) == {'1', '3'} and ids(P + (1,)) == {'4', '6'}
    assert not nx.has_path(split, P, P + (1,)) and not nx.has_path(split, P + (1,), P)


def test_snapshot_hash_and_manifest():
    path = ROOT / 'data/processed/geography/cross_streets.json'
    snap = json.loads(path.read_text())
    rows = sorted(snap['segments'].values(), key=lambda r: r['GBSID'])
    assert hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest() == snap['response_rows_sha256']
    man = json.loads((ROOT / 'data/processed/dispatch/manifest.json').read_text())
    assert man['junction_rule']['cross_streets_sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
