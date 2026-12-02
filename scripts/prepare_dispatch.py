"""Derive a graph and closed-city demand pool for the full hackathon brief.

No real depot or battery telemetry is claimed. Inputs and historical versions are
those documented by prepare_experiment.py. Raw trip distance is declared meters
by the city's dataset documentation; see docs/dispatch.md.
"""
from collections import Counter
from datetime import datetime, timedelta
import gzip
import hashlib
import json
from pathlib import Path
import sys

import networkx as nx
from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import transform

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import prepare_experiment as source


HIGH, LOCAL = {'A10', 'A15'}, {'A25', 'A30', 'A40'}
XFIELDS = ['F_XSTREET_1', 'F_XSTREET_2', 'F_XSTREET_3', 'T_XSTREET_1', 'T_XSTREET_2', 'T_XSTREET_3']


def road_parts(roads, project):
    """Yield (properties, part, start, end) with ends rounded to 1 m, as in the graph."""
    for feature in roads:
        p = feature['properties']
        if p['RuleID'] == 5 or p['ONEWAY'] not in {'B', 'F', 'T'}:
            continue
        geometry = transform(project, shape(feature['geometry']))
        for part in (list(geometry.geoms) if geometry.geom_type == 'MultiLineString' else [geometry]):
            points = list(part.coords)
            a, b = tuple(round(v) for v in points[0][:2]), tuple(round(v) for v in points[-1][:2])
            if a != b:
                yield p, part, a, b


def mixed_nodes(roads, project):
    """Nodes where a freeway/ramp class (A10/A15) meets A25/A30/A40; flat 2D data has no Z_LEVEL.

    Returns {node: [(GBSID, STREETALL, F_CLASS, 'F'|'T' end prefix)]}.
    """
    at = {}
    for p, _, a, b in road_parts(roads, project):
        at.setdefault(a, []).append((p['GBSID'], p['STREETALL'], p['F_CLASS'], 'F'))
        at.setdefault(b, []).append((p['GBSID'], p['STREETALL'], p['F_CLASS'], 'T'))
    return {n: l for n, l in at.items()
            if {x[2] for x in l} & HIGH and {x[2] for x in l} & LOCAL}


def corroborated(segments, cross):
    """True if some HIGH segment and some LOCAL segment at this node name each other at this end.

    segments: [(GBSID, STREETALL, F_CLASS, 'F'|'T')]; empty cross-street = unknown, no confirmation.
    """
    def names(gid, end):
        row = cross[str(gid)]
        return {row[f'{end}_XSTREET_{i}'] for i in (1, 2, 3)} - {None}
    for hg, hn, hc, he in segments:
        for lg, ln, lc, le in segments:
            if hc in HIGH and lc in LOCAL and ln in names(hg, he) and hn in names(lg, le):
                return True
    return False


def build_graph(roads, project, unproject, split):
    """Directed graph before SCC cut. Nodes in `split` get a separate LOCAL-side node (x, y, 1)."""
    graph = nx.DiGraph()
    for p, part, a, b in road_parts(roads, project):
        points = list(part.coords)
        # Unconfirmed freeway/local junction: local side gets its own node (no turn between them).
        if p['F_CLASS'] in LOCAL:
            a, b = (a + (1,) if a in split else a), (b + (1,) if b in split else b)
        road_id = str(p['GBSID'])
        coordinates = [list(unproject(*point[:2])) for point in points]
        # Spatially varying, deterministic synthetic traffic sensitivity.
        sensitivity = 0.3 + (int(hashlib.sha256(road_id.encode()).hexdigest()[:4], 16) % 71) / 100
        for start, end, line in [(a, b, coordinates), (b, a, coordinates[::-1])]:
            if (start == a and p['ONEWAY'] == 'T') or (start == b and p['ONEWAY'] == 'F'):
                continue
            km = part.length / 1000
            if not graph.has_edge(start, end) or graph[start][end]['km'] > km:
                graph.add_edge(start, end, km=km, coords=line, road_id=road_id, sensitivity=sensitivity)
    return graph


def prepare():
    output = ROOT / 'data/processed/dispatch'
    output.mkdir(parents=True, exist_ok=True)
    with gzip.open(ROOT / 'data/processed/experiment/bundle.json.gz', 'rt') as f:
        old = json.load(f)
    project = Transformer.from_crs(4326, 26915, always_xy=True).transform
    unproject = Transformer.from_crs(26915, 4326, always_xy=True).transform
    geo = ROOT / 'data/processed/geography'
    roads = json.loads((geo / 'streets.geojson').read_text())['features']
    cross_path = geo / 'cross_streets.json'
    cross_file = json.loads(cross_path.read_text())
    cross = cross_file['segments']
    mixed = mixed_nodes(roads, project)
    split = {n for n, segs in mixed.items() if not corroborated(segs, cross)}
    graph = build_graph(roads, project, unproject, split)
    component = max(nx.strongly_connected_components(graph), key=len)
    graph = graph.subgraph(component).copy()
    nodes = sorted(graph.nodes)
    indexes = {node: i for i, node in enumerate(nodes)}
    zone_nodes = []
    for zone in old['zones']:
        point = project(*zone['properties']['service_point'])
        node = tuple(round(v) for v in point)
        assert node in indexes, 'Service point no longer matches source graph'
        zone_nodes.append(indexes[node])
    edges = [[indexes[a], indexes[b], round(d['km'], 7), d['coords'], d['road_id'], d['sensitivity']]
             for a, b, d in sorted(graph.edges(data=True))]
    weights = [sum(row[z] for row in old['profiles']['weekday']['pickups']) for z in range(len(zone_nodes))]
    candidates = [z for z, zone in enumerate(old['zones']) if zone['properties']['industrial_share'] >= .1]
    assert candidates
    depot = min(candidates, key=lambda z: sum(w * (old['distances'][z][i] + old['distances'][i][z])
                                             for i, w in enumerate(weights)))
    # Existing observed source slice is complete and verified by source.acquire.
    trips, provenance = source.acquire('trips')
    old_zones = json.loads((geo / 'neighborhoods.geojson').read_text())['features']
    old_zones.sort(key=lambda f: f['properties']['neighborhood_id'])
    from shapely import STRtree
    polygons = [transform(project, shape(f['geometry'])) for f in old_zones]
    tree = STRtree(polygons)
    assignments = {}
    for feature in roads:
        geometry = transform(project, shape(feature['geometry']))
        matches = tree.query(geometry.interpolate(.5, normalized=True), predicate='intersects')
        if len(matches):
            assignments[source.key(feature['properties']['GBSID'])] = int(min(matches))
    beginning = datetime(2024, 6, 10, 7, tzinfo=source.TZ)
    end = beginning + timedelta(days=5)
    audit = Counter()
    requests = []
    for trip in trips:
        if str(trip.get('vehicleType', '')).lower() != 'scooter':
            continue
        moment = source.local_time(trip['StartTime'])
        if not beginning <= moment < end:
            continue
        duration = trip.get('TripDuration')
        meters = trip.get('TripDistance')
        if not isinstance(duration, (int, float)) or not 60 < duration <= 7 * 3600:
            audit['excluded_duration'] += 1
            continue
        if not isinstance(meters, (int, float)) or not 0 < meters <= 50000:
            audit['excluded_distance'] += 1
            continue
        a = assignments.get(source.key(trip.get('StartCenterlineID'))) if trip.get('StartCenterlineType') == 'street' else None
        b = assignments.get(source.key(trip.get('EndCenterlineID'))) if trip.get('EndCenterlineType') == 'street' else None
        if a is None or b is None:
            audit['excluded_open_boundary'] += 1
            continue
        requests.append([str(trip['TripID']), (moment - beginning).total_seconds() / 60,
                         duration / 60, a, b, meters / 1000])
    requests.sort(key=lambda row: (row[1], row[0]))
    manifest = dict(version=1, historical_source_sha256=provenance['sha256'],
                    source_initial_date='2024-06-10', source_initial=sum(old['scenarios']['2024-06-10']['initial']),
                    demand_pool_start=beginning.isoformat(), demand_pool_end=end.isoformat(),
                    request_pool_rows=len(requests), demand_audit=dict(audit),
                    graph_nodes=len(nodes), graph_edges=len(edges),
                    junction_rule=dict(mixed_nodes=len(mixed), kept_confirmed=len(mixed) - len(split), split_unconfirmed=len(split),
                                       split_node_xy_epsg26915=sorted(list(n) for n in split), cross_streets_sha256=hashlib.sha256(cross_path.read_bytes()).hexdigest(),
                                       rule='A10/A15 meets A25/A30/A40: keep if some A10/A15 segment and some A25/A30/A40 segment at that node name each other in city F_/T_XSTREET at that end (mutual); empty = unknown, local side split (conservative model assumption, not proof of grade separation)'),
                    synthetic=['initial individual battery state', 'battery degradation', 'depot location and capacity',
                               'traffic and closures', 'fares and operating costs', 'scaled demand'],
                    depot_selection='Minimum training-demand-weighted round-trip centerline distance among zones with >=10% industrial land use',
                    depot_is_real=False, distance_units='TripDistance in meters, converted to km',
                    closed_city=True, training_dates=old['manifest']['training_dates'])
    road_names = {str(feature['properties']['GBSID']): feature['properties'].get('STREETALL', '').strip()
                  for feature in roads if feature['properties'].get('STREETALL')}
    data = dict(graph=dict(nodes=[list(unproject(*node[:2])) for node in nodes], edges=edges),
                road_names=road_names,
                zone_nodes=zone_nodes, zones=old['zones'], profiles=old['profiles'],
                initial=old['scenarios']['2024-06-10']['initial'], distances=old['distances'],
                requests=requests, dates=[f'2024-06-{day:02d}' for day in range(10, 15)],
                depot=depot, manifest=manifest)
    packed = gzip.compress(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode(), mtime=0)
    (output / 'bundle.json.gz').write_bytes(packed)
    manifest = {**manifest, 'bundle_sha256': hashlib.sha256(packed).hexdigest()}
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({**manifest, 'depot_zone': old['zones'][depot]['properties']['name']}, indent=2))


if __name__ == '__main__':
    prepare()
