"""MODEL-02: 87 neighborhoods vs a finer nested partition, measured on one common fine-resolution truth.

Experimental only: the production dispatch bundle, API/UI defaults and backend/dispatch.py are not changed.

prepare  builds a compact overlay (data/processed/model02-zones/overlay-p{K}.json.gz) on top of the production
         dispatch bundle: every neighborhood is bisected along the principal axis of its street midpoints
         (weights: training pickups, June 3–9 only) until it has K parts; real StartCenterlineID/EndCenterlineID/
         ClosestCenterlineID street attachments are mapped to the sub-zones, profiles are recomputed.
run      runs none/greedy/SA on identical scenarios at both resolutions and replays every plan
         (van pickups/drops by time) in the same fine-resolution world, so service/imbalance are comparable.

Usage (from the repository root):
  python scripts/model02_zones.py prepare --raw <dir with trips.json, availability.json and manifests> --parts 2
  python scripts/model02_zones.py run --parts 2
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
import gzip
import hashlib
import heapq
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.dispatch import DispatchConfig, World, largest_remainder, make_world, run_dispatch  # noqa: E402

BUNDLE = ROOT / 'data/processed/dispatch/bundle.json.gz'
OUT = ROOT / 'data/processed/model02-zones'
GEO = ROOT / 'data/processed/geography'
TRAIN_START_DAY, TRAIN_DAYS = (2024, 6, 3), 7
SCOOTER_COMPANIES = {'lime', 'spin', 'veo'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_bundle():
    with gzip.open(BUNDLE, 'rt') as f:
        return json.load(f)


def aggregate(values, coarse_of, n0):
    out = [0] * n0
    for f, v in enumerate(values):
        out[coarse_of[f]] += v
    return out


# ---- partition ------------------------------------------------------------------------------
def bisect(items):
    """items: [(key, x, y, w)] -> two lists split at the weighted median of the principal axis."""
    total = sum(i[3] for i in items)
    mx = sum(i[1] * i[3] for i in items) / total
    my = sum(i[2] * i[3] for i in items) / total
    sxx = sum(i[3] * (i[1] - mx) ** 2 for i in items)
    syy = sum(i[3] * (i[2] - my) ** 2 for i in items)
    sxy = sum(i[3] * (i[1] - mx) * (i[2] - my) for i in items)
    lam = (sxx + syy) / 2 + (((sxx - syy) / 2) ** 2 + sxy ** 2) ** .5   # largest eigenvalue
    vx, vy = (sxy, lam - sxx) if abs(sxy) > 1e-12 else ((1.0, 0.0) if sxx >= syy else (0.0, 1.0))
    ordered = sorted(items, key=lambda i: ((i[1] - mx) * vx + (i[2] - my) * vy, i[0]))
    acc, cut = 0.0, len(ordered) - 1
    for k, i in enumerate(ordered):
        acc += i[3]
        if acc >= total / 2:
            cut = k + 1
            break
    cut = min(max(cut, 1), len(ordered) - 1)
    return ordered[:cut], ordered[cut:]


def split(items, parts):
    """parts is a power of two; a singleton is never split, so the result may have fewer groups."""
    groups = [items]
    for _ in range(parts.bit_length() - 1):
        groups = [half for g in groups for half in (bisect(g) if len(g) > 1 else (g,))]
    return groups


# ---- prepare ---------------------------------------------------------------------------------
def prepare(raw, parts):
    import networkx as nx
    from pyproj import Transformer
    from shapely import STRtree
    from shapely.geometry import shape
    from shapely.ops import transform
    sys.path.insert(0, str(ROOT / 'scripts'))
    import prepare_experiment as source

    b = load_bundle()
    raw = Path(raw)
    inputs = {}
    for name in ('trips', 'availability'):
        manifest = json.loads((raw / f'{name}.manifest.json').read_text())
        assert manifest['sha256'] == sha(raw / f'{name}.json'), f'{name}: raw checksum mismatch'
        inputs[name] = manifest['sha256']
    assert inputs['trips'] == b['manifest']['historical_source_sha256'], 'Trips differ from the production source'
    trips = json.loads((raw / 'trips.json').read_text())
    availability = json.loads((raw / 'availability.json').read_text())
    project = Transformer.from_crs(4326, 26915, always_xy=True).transform
    roads = json.loads((GEO / 'streets.geojson').read_text())['features']
    hoods = json.loads((GEO / 'neighborhoods.geojson').read_text())['features']
    hoods.sort(key=lambda f: f['properties']['neighborhood_id'])
    tree = STRtree([transform(project, shape(f['geometry'])) for f in hoods])
    n0 = len(b['zone_nodes'])
    node_index = {}   # graph nodes projected and rounded to 1 m, as in prepare_dispatch.py
    for i, (lon, lat) in enumerate(b['graph']['nodes']):
        node_index.setdefault(tuple(round(v) for v in project(lon, lat)), i)
    street = {}       # GBSID key -> (neighborhood, x, y, endpoint graph nodes); same midpoint rule as production
    for feature in roads:
        g = transform(project, shape(feature['geometry']))
        mid = g.interpolate(.5, normalized=True)
        found = tree.query(mid, predicate='intersects')
        k = source.key(feature['properties']['GBSID'])
        if k is None or not len(found):
            continue
        pieces = list(g.geoms) if g.geom_type == 'MultiLineString' else [g]
        ends = [tuple(round(v) for v in p.coords[e][:2]) for p in pieces for e in (0, -1)]
        street[k] = (int(min(found)), mid.x, mid.y, [node_index[e] for e in ends if e in node_index])

    start = datetime(*TRAIN_START_DAY, tzinfo=source.TZ)
    train_end = start + timedelta(days=TRAIN_DAYS)
    valid = [t for t in trips if str(t.get('vehicleType', '')).lower() == 'scooter'
             and t.get('TripDuration') is not None and 60 < t['TripDuration'] <= 7 * 3600]

    def end_key(t, side):
        return source.key(t.get(f'{side}CenterlineID')) if t.get(f'{side}CenterlineType') == 'street' else None
    activity = Counter()
    for t in valid:
        k = end_key(t, 'Start')
        if source.local_time(t['StartTime']) < train_end and k in street:
            activity[k] += 1

    # sub-zones nested in neighborhoods; split weights use training activity only (+1 keeps quiet streets)
    fine_of, coarse_of, zone_nodes, refused, sp_fine = {}, [], [], [], []
    taken = set(b['zone_nodes'])   # service nodes stay unique across all zones
    for z in range(n0):
        items = sorted((k, s[1], s[2], activity[k] + 1) for k, s in street.items() if s[0] == z)
        k_parts = parts
        while True:   # fewer parts if a sub-zone has no own graph node or loses the production service point
            groups = split(items, k_parts)
            sp = b['zone_nodes'][z]
            # the production service point (and depot node) goes to the first group touching it
            owner = next((i for i, g in enumerate(groups) if any(sp in street[k[0]][3] for k in g)), None)
            reps = []
            for i, g in enumerate(groups):
                if i == owner:
                    reps.append(sp)
                    continue
                nodes = sorted(((activity[k[0]], k[0], node) for k in g for node in street[k[0]][3]
                                if node not in taken), reverse=True)
                reps.append(nodes[0][2] if nodes else None)
            if None not in reps and len(set(reps)) == len(reps) and b['zone_nodes'][z] in reps:
                break
            k_parts //= 2
            if k_parts == 1:
                groups, reps = [items], [b['zone_nodes'][z]]
                break
        if len(groups) < parts:
            refused.append(z)
        for g, rep in zip(groups, reps):
            for i in g:
                fine_of[i[0]] = len(zone_nodes)
            if rep == b['zone_nodes'][z]:
                sp_fine.append(len(zone_nodes))
            coarse_of.append(z)
            zone_nodes.append(rep)
            taken.add(rep)
    n = len(zone_nodes)
    assert len(sp_fine) == n0 and len(set(zone_nodes)) == n

    # weekday training profiles at fine resolution, same rule as prepare_experiment.py
    weekdays = sum(1 for i in range(TRAIN_DAYS) if (start + timedelta(days=i)).weekday() < 5)
    pick = [[0] * n for _ in range(24)]
    ret = [[0] * n for _ in range(24)]
    for t in valid:
        s = source.local_time(t['StartTime'])
        if s >= train_end or s.weekday() >= 5:
            continue
        o, d = fine_of.get(end_key(t, 'Start')), fine_of.get(end_key(t, 'End'))
        if o is not None:
            pick[s.hour][o] += 1
        e = s + timedelta(seconds=t['TripDuration'])
        if d is not None and e < train_end:
            ret[e.hour][d] += 1
    profiles = {'weekday': {k: [[round(v / weekdays, 4) for v in row] for row in rows]
                            for k, rows in (('pickups', pick), ('returns', ret))}}
    for kind in ('pickups', 'returns'):
        for h in range(24):
            agg = aggregate(profiles['weekday'][kind][h], coarse_of, n0)
            assert all(abs(x - y) < 1e-3 for x, y in zip(agg, b['profiles']['weekday'][kind][h])), 'Profile mismatch'

    # evaluation requests: exactly the production pool rows, fine endpoints from the same street IDs
    by_id = {str(t['TripID']): t for t in valid}
    req = []
    for r in b['requests']:
        t = by_id[r[0]]
        o, d = fine_of[end_key(t, 'Start')], fine_of[end_key(t, 'End')]
        assert (coarse_of[o], coarse_of[d]) == (r[3], r[4]), 'Nesting violated'
        req.append([o, d])

    # 10 June 07:00 availability: ClosestCenterlineID if it lies in the neighborhood the production rule chose
    aliases = {f['properties']['name'].lower().replace('-', '').replace(' ', ''): i for i, f in enumerate(hoods)}
    initial = [0] * n
    audit, unplaced = Counter(), Counter()
    for row in availability:
        if str(row.get('CompanyName', '')).strip().lower() not in SCOOTER_COMPANIES:
            continue
        if source.local_time(row['PollTime']).date().isoformat() != '2024-06-10':
            continue
        count = row.get('NumberAvailable')
        if count is None or count < 0:
            continue
        k = source.key(row.get('ClosestCenterlineID')) if row.get('ClosestCenterlineType') == 'street' else None
        z = aliases.get(str(row.get('Neighborhood', '')).lower().replace('-', '').replace(' ', ''))
        if z is None:
            z = street[k][0] if k in street else None
        if z is None:
            continue
        f = fine_of.get(k)
        if f is not None and coarse_of[f] == z:
            audit['street_attached_units'] += int(count)
            initial[f] += int(count)
        else:   # trail/NULL/other-neighborhood street: sub-zone unknown
            unplaced[z] += int(count)
            audit['synthetic_spread_units'] += int(count)
    # SYNTHETIC: units without a usable street go to sub-zones of their neighborhood by training weekday returns
    day_returns = [sum(ret[h][f] for h in range(24)) for f in range(n)]
    for z, count in unplaced.items():
        kids = [f for f in range(n) if coarse_of[f] == z]
        for f, v in zip(kids, largest_remainder([day_returns[f] for f in kids], count)):
            initial[f] += v
    assert aggregate(initial, coarse_of, n0) == b['initial'], 'Snapshot aggregation differs from production'

    graph = nx.DiGraph()
    for a, c, km, *_ in b['graph']['edges']:
        graph.add_edge(a, c, km=km)
    distances = []
    for origin in zone_nodes:
        lengths = nx.single_source_dijkstra_path_length(graph, origin, weight='km')
        distances.append([round(lengths[d], 5) if d in lengths else None for d in zone_nodes])
    coarse_check = max(abs(distances[sp_fine[i]][sp_fine[j]] - b['distances'][i][j])
                       for i in range(n0) for j in range(n0))
    overlay = dict(parts=parts, zones=n, coarse_of=coarse_of, zone_nodes=zone_nodes, depot=sp_fine[b['depot']],
                   distances=distances, profiles=profiles, initial=initial, requests=req)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f'overlay-p{parts}.json.gz'
    path.write_bytes(gzip.compress(json.dumps(overlay, separators=(',', ':')).encode(), mtime=0))
    sizes = Counter(coarse_of)
    manifest = dict(parts_per_neighborhood=parts, fine_zones=n, coarse_zones=n0, refused_splits=refused,
                    neighborhoods_by_subzone_count=dict(Counter(sizes.values())),
                    production_bundle_sha256=sha(BUNDLE), raw_inputs_sha256=inputs,
                    streets_sha256=sha(GEO / 'streets.geojson'), neighborhoods_sha256=sha(GEO / 'neighborhoods.geojson'),
                    overlay_sha256=sha(path), code_sha256=sha(__file__),
                    training=f'{start.date()}..{(train_end - timedelta(days=1)).date()}',
                    snapshot_audit=dict(audit), requests=len(req),
                    max_abs_km_production_vs_recomputed_service_point_distance=round(coarse_check, 6),
                    checks=['fine weekday profiles aggregate to production profiles (|d|<1e-3)',
                            'fine 10 June snapshot aggregates exactly to production initial',
                            'every request endpoint maps to a sub-zone of its production neighborhood'],
                    rule='Recursive bisection of each neighborhood along the principal axis of street midpoints, '
                         'cut at the weighted median of training pickups+1 (June 3-9); evaluation days unused')
    (OUT / f'manifest-p{parts}.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


# ---- worlds on a common fine truth -------------------------------------------------------
def fine_bundle(b, o):
    return {**b, 'zone_nodes': o['zone_nodes'], 'distances': o['distances'], 'depot': o['depot'],
            'profiles': o['profiles'], 'initial': o['initial'],
            'requests': [[r[0], r[1], r[2], f[0], f[1], r[5]] for r, f in zip(b['requests'], o['requests'])]}


def worlds(b, fb, o, mode, date, period, env, fleet=175):
    """(coarse World, fine World). Both start from the same fine stock; the coarse one sees its aggregate."""
    n0, co = len(b['zone_nodes']), o['coarse_of']
    if mode == 'operations':
        fine = make_world(fb, date, 'operations', fleet_size=fleet, environment_seed=env)
        coarse = make_world(b, date, 'operations', fleet_size=fleet, environment_seed=env)
        assert [r[0] for r in fine.requests] == [r[0] for r in coarse.requests]
        coarse.initial = aggregate(fine.initial, co, n0)
        return coarse, fine
    fine = make_world(fb, date, 'task', period, fleet, environment_seed=env)
    sched = [(t, aggregate(v, co, n0)) for t, v in fine.target_schedule]
    coarse = World(graph=b['graph'], zone_nodes=b['zone_nodes'], distances=b['distances'], depot=b['depot'],
                   initial=aggregate(fine.initial, co, n0), target_schedule=sched, horizon=fine.horizon,
                   start_hour=fine.start_hour, requests=[])
    return coarse, fine


def replay(world, result, coarse_of=None, sp_fine=None):
    """Replay logged van pickups/drops and client requests in the fine world `world`.

    With coarse_of/sp_fine the stops refer to neighborhoods: a pickup takes units from the service-point
    sub-zone first, then from the fullest sibling sub-zones (gathering inside the neighborhood is free and
    omniscient, which favours the coarse plan); a drop lands in the service-point sub-zone.
    Returns (served, unserved, remaining imbalance against the targets active at the horizon)."""
    stock, depot = list(world.initial), world.depot_stock
    kids = defaultdict(list)
    for f, z in enumerate(coarse_of or []):
        kids[z].append(f)
    events = [(row[1], 5, 0, 'request', row) for row in world.requests if 0 <= row[1] < world.horizon]
    seq = 1
    for sheet in result['route_sheets']:
        for stop in sheet['stops']:
            if stop['action'] in ('pickup', 'dropoff'):
                seq += 1
                events.append((stop['minute'], 3, seq, stop['action'], (sheet['truck_id'], stop)))
    heapq.heapify(events)
    cargo = Counter()
    served = unserved = 0
    while events:
        t, _, s, kind, payload = heapq.heappop(events)
        if t > world.horizon:
            break
        if kind == 'return':
            stock[payload] += 1
        elif kind == 'request':
            if stock[payload[3]] > 0:
                stock[payload[3]] -= 1
                served += 1
                heapq.heappush(events, (t + payload[2], 2, s, 'return', payload[4]))
            else:
                unserved += 1
        elif kind == 'pickup':
            van, stop = payload
            z, q = stop['zone'], stop['quantity']
            if stop.get('job') == 'deploy':
                took = min(q, depot)
                depot -= took
            else:
                pool = sorted(kids[z], key=lambda f: (f != sp_fine[z], -stock[f], f)) if coarse_of else [z]
                took = 0
                for f in pool:
                    k = min(stock[f], q - took)
                    stock[f] -= k
                    took += k
            cargo[van] += took
        else:
            van, stop = payload
            stock[sp_fine[stop['zone']] if coarse_of else stop['zone']] += cargo[van]
            cargo[van] = 0
    targets = [v for t, v in world.target_schedule if t <= world.horizon][-1]
    return served, unserved, sum(max(0, t - s) for t, s in zip(targets, stock))


# ---- experiment ---------------------------------------------------------------------------
METHODS = ('none', 'greedy', 'sa')
_cache = {}


def context(parts):
    if parts not in _cache:
        b = load_bundle()
        with gzip.open(OUT / f'overlay-p{parts}.json.gz', 'rt') as f:
            o = json.load(f)
        sp = [o['zone_nodes'].index(b['zone_nodes'][z]) for z in range(len(b['zone_nodes']))]
        _cache[parts] = (b, fine_bundle(b, o), o, sp)
    return _cache[parts]


def case(spec):
    parts, mode, date, period, env, iterations = spec
    b, fb, o, sp = context(parts)
    coarse, fine = worlds(b, fb, o, mode, date, period, env)
    rows = []
    for arm, world in (('coarse', coarse), ('fine', fine)):
        for method in METHODS:
            config = DispatchConfig(mode=mode, method=method, iterations=iterations, seed=42, environment_seed=env)
            t0 = perf_counter()
            res = run_dispatch(world, config)
            ms = (perf_counter() - t0) * 1000
            m = res['metrics']
            served, unserved, rem = replay(fine, res, o['coarse_of'], sp) if arm == 'coarse' else replay(fine, res)
            rows.append(dict(parts=parts, mode=mode, date=date, period=period, environment_seed=env, arm=arm,
                             method=method, zones=len(world.initial), runtime_ms=round(ms, 1),
                             own_served=m['served'], own_unserved=m['unserved'],
                             own_remaining=m['remaining_imbalance'], completed=m['completed'],
                             makespan_minutes=m['makespan_minutes'], distance_km=m['distance_km'],
                             vehicle_minutes=m['vehicle_minutes'], relocated=m['relocated'],
                             deployed=m['deployed'], violations=m['constraint_violations'],
                             own_objective=m['objective'], fine_served=served, fine_unserved=unserved,
                             fine_remaining=rem))
    return rows


def summarize(rows):
    keys = ('fine_served', 'fine_unserved', 'fine_remaining', 'own_served', 'own_remaining', 'distance_km',
            'vehicle_minutes', 'makespan_minutes', 'runtime_ms', 'relocated', 'deployed', 'violations')
    out = {}
    for key in sorted({(r['mode'], r['period'], r['arm'], r['method']) for r in rows}):
        part = [r for r in rows if (r['mode'], r['period'], r['arm'], r['method']) == key]
        entry = dict(runs=len(part), completed=sum(bool(r['completed']) for r in part))
        for k in keys:
            vals = [r[k] for r in part if r[k] is not None]
            entry[k] = round(sum(vals) / len(vals), 3) if vals else None
        out['/'.join(map(str, key))] = entry
    return out


def run(parts, dates, periods, envs, iterations, workers):
    specs = [(parts, 'task', d, p, e, iterations) for d in dates for p in periods for e in envs]
    specs += [(parts, 'operations', d, 'day', e, iterations) for d in dates for e in envs]
    with ProcessPoolExecutor(workers) as pool:
        rows = [r for chunk in pool.map(case, specs) for r in chunk]
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    meta = dict(command=' '.join(['python', 'scripts/model02_zones.py'] + sys.argv[1:]), git_head=head,
                code_sha256=sha(__file__), dispatch_sha256=sha(ROOT / 'backend/dispatch.py'),
                production_bundle_sha256=sha(BUNDLE), overlay_sha256=sha(OUT / f'overlay-p{parts}.json.gz'),
                model=f'OPT-03 defaults (empty_penalty=100), battery off, 3 vans x 10, 20 km/h, fleet 175, '
                      f'SA iterations {iterations}, planner seed 42',
                dates=dates, periods=list(periods), environment_seeds=envs, runs=len(rows), summary=summarize(rows))
    (OUT / f'results-p{parts}.json').write_text(json.dumps(dict(meta=meta, rows=rows), ensure_ascii=False) + '\n')
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('command', choices=['prepare', 'run'])
    ap.add_argument('--raw', default=str(ROOT / 'data/raw/experiment'))
    ap.add_argument('--parts', type=int, default=2, choices=[2, 4])
    ap.add_argument('--dates', nargs='+', default=[f'2024-06-{d}' for d in range(10, 15)])
    ap.add_argument('--periods', nargs='+', default=['morning', 'daytime', 'evening', 'night'])
    ap.add_argument('--envs', nargs='+', type=int, default=[2026, 2027, 2028])
    ap.add_argument('--iterations', type=int, default=200)
    ap.add_argument('--workers', type=int, default=4)
    a = ap.parse_args()
    if a.command == 'prepare':
        prepare(a.raw, a.parts)
    else:
        run(a.parts, a.dates, a.periods, a.envs, a.iterations, a.workers)
