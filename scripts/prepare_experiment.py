"""Acquire a two-week city slice and build a reproducible replay bundle.

Source times follow the API's UTC declaration; local day boundaries use
America/Chicago. See docs/experiment.md for scope and modeling assumptions.
"""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import gzip
import json
import math
from pathlib import Path
import sys
import time
from zoneinfo import ZoneInfo

import networkx as nx
from pyproj import Transformer
import requests
from shapely import transform as transform_geometry
from shapely.geometry import Point, shape, mapping
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RAW = ROOT / "data/raw/experiment"
OUT = ROOT / "data/processed/experiment"
GEO = ROOT / "data/processed/geography"
TZ = ZoneInfo("America/Chicago")
START = datetime(2024, 6, 3, tzinfo=TZ)
END = START + timedelta(days=14)
BASE = "https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/"
URLS = {"trips": BASE + "Motorized_Foot_Scooter_and_eBike_Trips_2024/FeatureServer/0",
        "availability": BASE + "Scooter_and_Bike_Availability_2024/FeatureServer/0"}
SCOOTER_COMPANIES = {"lime", "spin", "veo"}


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def request(url, params):
    for attempt in range(3):
        try:
            response = requests.get(url, params=params, timeout=100)
            response.raise_for_status()
            data = response.json()
            if "error" in data:
                raise ValueError(str(data["error"]))
            return data
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def timestamp_sql(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def acquire(name):
    result_path = RAW / f"{name}.json"
    manifest_path = RAW / f"{name}.manifest.json"
    if result_path.exists() and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        assert manifest["sha256"] == hashlib.sha256(result_path.read_bytes()).hexdigest()
        return json.loads(result_path.read_text()), manifest
    if name == "trips":
        where = f"StartTime >= TIMESTAMP '{timestamp_sql(START)}' AND StartTime < TIMESTAMP '{timestamp_sql(END)}'"
    else:
        moments = [START + timedelta(days=i, hours=7) for i in range(14)]
        where = "(" + " OR ".join(f"PollTime = TIMESTAMP '{timestamp_sql(t)}'" for t in moments) + ")"
    ids_path = RAW / f"{name}.ids.json"
    if not ids_path.exists():
        data = request(URLS[name] + "/query", {"f": "json", "where": where, "returnIdsOnly": "true"})
        dump(ids_path, data)
    ids = sorted(json.loads(ids_path.read_text())["objectIds"])
    assert ids, f"Empty source slice: {name}"
    batch_size = 500 if name == "trips" else 80
    parts = [ids[i:i + batch_size] for i in range(0, len(ids), batch_size)]

    def batch(part):
        cache = RAW / f"{name}.{part[0]}-{part[-1]}.json"
        if cache.exists():
            return json.loads(cache.read_text())
        params = {"f": "json", "outFields": "*", "returnGeometry": "false", "resultRecordCount": 1000}
        if name == "trips":
            params["where"] = f"ObjectId >= {part[0]} AND ObjectId <= {part[-1]}"
        else:
            params["objectIds"] = ",".join(map(str, part))
        data = request(URLS[name] + "/query", params)
        assert not data.get("exceededTransferLimit"), "Incomplete API page"
        expected = set(part)
        rows = [f["attributes"] for f in data["features"] if f["attributes"]["ObjectId"] in expected]
        assert {r["ObjectId"] for r in rows} == expected, "Missing selected object IDs"
        dump(cache, rows)
        return rows

    rows = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        for i, values in enumerate(pool.map(batch, parts)):
            rows.extend(values)
            if i % 20 == 0:
                print(f"{name}: {i + 1}/{len(parts)} pages", flush=True)
    assert len(rows) == len(ids) == len({r["ObjectId"] for r in rows})
    dump(result_path, rows)
    manifest = dict(url=URLS[name], where=where, expected_rows=len(ids), rows=len(rows),
                    sha256=hashlib.sha256(result_path.read_bytes()).hexdigest(),
                    fetched_at_utc=datetime.now(timezone.utc).isoformat(), license="CC0 in city item metadata")
    dump(manifest_path, manifest)
    return rows, manifest


def key(value):
    if value is None or value == "":
        return None
    try:
        return str(int(float(value)))
    except (ValueError, TypeError, OverflowError):
        return None


def local_time(value):
    return datetime.fromtimestamp(value / 1000, timezone.utc).astimezone(TZ)


def prepare():
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    trips, trips_manifest = acquire("trips")
    availability, stock_manifest = acquire("availability")
    neighborhoods = json.loads((GEO / "neighborhoods.geojson").read_text())["features"]
    neighborhoods.sort(key=lambda f: f["properties"]["neighborhood_id"])
    roads = json.loads((GEO / "streets.geojson").read_text())["features"]
    project = Transformer.from_crs(4326, 26915, always_xy=True).transform
    unproject = Transformer.from_crs(26915, 4326, always_xy=True).transform
    projected_zones = [transform_geometry(shape(f["geometry"]), project, interleaved=False) for f in neighborhoods]
    tree = STRtree(projected_zones)
    road_zones, road_geometries = {}, {}
    for feature in roads:
        geometry = transform_geometry(shape(feature["geometry"]), project, interleaved=False)
        midpoint = geometry.interpolate(0.5, normalized=True)
        found = tree.query(midpoint, predicate="intersects")
        identifier = key(feature["properties"]["GBSID"])
        if identifier is not None and len(found):
            road_zones[identifier] = int(min(found))
        road_geometries[identifier] = geometry
    aliases = {f["properties"]["name"].lower().replace("-", "").replace(" ", ""): i for i, f in enumerate(neighborhoods)}
    n = len(neighborhoods)

    def zone(identifier, kind):
        return road_zones.get(key(identifier)) if kind == "street" else None

    audit = Counter()
    records = []
    train_activity = Counter()
    for row in trips:
        if str(row.get("vehicleType", "")).lower() != "scooter":
            audit["excluded_bicycle_or_other"] += 1
            continue
        duration = row.get("TripDuration")
        if duration is None or duration <= 60 or duration > 7 * 3600:
            audit["excluded_invalid_duration"] += 1
            continue
        start = local_time(row["StartTime"])
        if not START <= start < END:
            raise ValueError("API returned a trip outside the requested local interval")
        end = start + timedelta(seconds=duration)
        origin = zone(row.get("StartCenterlineID"), row.get("StartCenterlineType"))
        destination = zone(row.get("EndCenterlineID"), row.get("EndCenterlineType"))
        audit["scooter_trips_after_quality_filter"] += 1
        audit["resolved_origin"] += origin is not None
        audit["resolved_destination"] += destination is not None
        audit["trail_origin"] += row.get("StartCenterlineType") == "trail"
        audit["trail_destination"] += row.get("EndCenterlineType") == "trail"
        if origin is None and destination is None:
            audit["excluded_both_endpoints_unresolved"] += 1
            continue
        records.append((row["TripID"], start, end, origin, destination))
        if start < START + timedelta(days=7) and origin is not None:
            train_activity[key(row["StartCenterlineID"])] += 1
    company_counts = Counter(r["CompanyName"] for r in availability)
    initial = defaultdict(lambda: [0] * n)
    poll_moments = defaultdict(set)
    for row in availability:
        if str(row.get("CompanyName", "")).strip().lower() not in SCOOTER_COMPANIES:
            audit["excluded_stock_bicycle_or_unknown_company"] += 1
            continue
        moment = local_time(row["PollTime"])
        assert moment.hour == 7 and moment.minute == 0
        z = aliases.get(str(row.get("Neighborhood", "")).lower().replace("-", "").replace(" ", ""))
        if z is None:
            z = zone(row.get("ClosestCenterlineID"), row.get("ClosestCenterlineType"))
        if z is None:
            audit["unresolved_stock_rows"] += 1
            continue
        count = row.get("NumberAvailable")
        if count is None or count < 0:
            audit["invalid_stock_rows"] += 1
            continue
        date = moment.date().isoformat()
        initial[date][z] += int(count)
        poll_moments[date].add(moment.isoformat())
    train_records = [r for r in records if r[1] < START + timedelta(days=7)]
    train_dates = [(START + timedelta(days=i)).date().isoformat() for i in range(7)]
    profile_days = Counter("weekend" if (START + timedelta(days=i)).weekday() >= 5 else "weekday" for i in range(7))
    counts = {kind: {"pickups": [[0] * n for _ in range(24)], "returns": [[0] * n for _ in range(24)]} for kind in profile_days}
    for _, start, end, origin, destination in train_records:
        kind = "weekend" if start.weekday() >= 5 else "weekday"
        if origin is not None:
            counts[kind]["pickups"][start.hour][origin] += 1
        if destination is not None and end < START + timedelta(days=7):
            counts[kind]["returns"][end.hour][destination] += 1
    profiles = {kind: {field: [[round(value / profile_days[kind], 4) for value in row] for row in values]
                        for field, values in fields.items()} for kind, fields in counts.items()}
    targets = {}
    for kind, profile in profiles.items():
        targets[kind] = []
        for hour in range(24):
            pickups = [sum(profile["pickups"][(hour + k) % 24][z] for k in range(2)) for z in range(n)]
            returns = [sum(profile["returns"][(hour + k) % 24][z] for k in range(2)) for z in range(n)]
            targets[kind].append([max(0, math.ceil(p - r + 0.5 * p)) for p, r in zip(pickups, returns)])
    dates, scenarios = [], {}
    for i in range(7, 14):
        day = START + timedelta(days=i)
        date = day.date().isoformat()
        if date not in initial or not sum(initial[date]):
            audit["excluded_evaluation_days_missing_snapshot"] += 1
            continue
        begin, finish = day + timedelta(hours=7), day + timedelta(hours=22)
        events = []
        prewindow = 0
        for identifier, start, end, origin, destination in records:
            if end <= begin or start >= finish:
                continue
            if start < begin:
                origin = None
                prewindow += 1
            events.append([str(identifier), round(max(0, (start - begin).total_seconds() / 60), 4),
                           round((end - begin).total_seconds() / 60, 4), origin, destination])
        kind = "weekend" if day.weekday() >= 5 else "weekday"
        scenarios[date] = {"initial": initial[date], "trips": sorted(events, key=lambda e: (e[1], e[0])),
                           "targets": targets[kind], "prewindow_returns": prewindow,
                           "snapshot_time": sorted(poll_moments[date]), "day_type": kind}
        dates.append(date)
    assert len(dates) >= 5, f"Insufficient complete evaluation dates: {dates}"
    network = build_network(roads, road_zones, train_activity, projected_zones, project, unproject)
    zones = []
    for i, feature in enumerate(neighborhoods):
        zones.append({"type": "Feature", "geometry": mapping(shape(feature["geometry"]).simplify(0.00002, preserve_topology=True)),
                      "properties": {**feature["properties"], "id": i, "service_point": network["service_points"][i]}})
    source_manifest = {"trips": trips_manifest, "morning_availability": stock_manifest,
                       "training_dates": train_dates, "evaluation_dates": dates,
                       "timezone": "America/Chicago", "timestamp_interpretation": "API dateFieldsTimeReference declares UTC; converted with zoneinfo",
                       "morning_snapshot_local_hour": 7, "companies_in_source": dict(company_counts),
                       "included_scooter_companies": sorted(SCOOTER_COMPANIES), "quality_audit": dict(audit),
                       "initial_scooters_by_day": {d: sum(scenarios[d]["initial"]) for d in dates},
                       "replay_events_by_day": {d: len(scenarios[d]["trips"]) for d in dates},
                       "local_requests_by_day": {d: sum(t[3] is not None for t in scenarios[d]["trips"]) for d in dates},
                       "network": network["audit"], "scope": "87 neighborhoods; unresolved endpoints modeled as an explicit boundary ledger; both-unresolved trips excluded",
                       "target_rule": "ceil(max(0, next-two-hour mean pickups - returns + 0.5 * pickups)), from June 3–9 only",
                       "limitations": ["One training week", "30-minute rounded trip starts; duration used for returns", "Current street geometry, not 2024 archive", "No turn restrictions or traffic; constant modeled van speed", "Unknown/trail endpoints form exogenous boundary flows", "No battery or charging model"]}
    bundle = {"zones": zones, "dates": dates, "scenarios": scenarios, "profiles": profiles,
              "distances": network["distances"], "paths": network["paths"], "depot": network["depot"],
              "manifest": source_manifest}
    packed = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode()
    (OUT / "bundle.json.gz").write_bytes(gzip.compress(packed, mtime=0))
    background = {"roads": [mapping(shape(f["geometry"]).simplify(0.00002, preserve_topology=True)) for f in roads],
                  "water": [f["geometry"] for f in json.loads((GEO / "landuse2020.geojson").read_text())["features"] if f["properties"]["category"] == "water"]}
    dump(OUT / "map.json", background)
    source_manifest["bundle_file"] = "bundle.json.gz"
    source_manifest["bundle_sha256"] = hashlib.sha256((OUT / "bundle.json.gz").read_bytes()).hexdigest()
    dump(OUT / "manifest.json", source_manifest)
    print(json.dumps(source_manifest, ensure_ascii=False, indent=2), flush=True)


def build_network(roads, road_zones, activity, zone_geometries, project, unproject):
    graph = nx.DiGraph()
    road_nodes = {}
    excluded = Counter()
    for feature in roads:
        p = feature["properties"]
        if p["RuleID"] == 5:
            excluded["trail_cartographic_class"] += 1
            continue
        geometry = transform_geometry(shape(feature["geometry"]), project, interleaved=False)
        parts = list(geometry.geoms) if geometry.geom_type == "MultiLineString" else [geometry]
        for part in parts:
            coords = list(part.coords)
            a, b = tuple(round(v) for v in coords[0][:2]), tuple(round(v) for v in coords[-1][:2])
            if a == b:
                excluded["submeter_or_closed_segment"] += 1
                continue
            kilometers = part.length / 1000
            source_coords = [list(unproject(x, y)) for x, y in coords]
            for start, end, line in [(a, b, source_coords), (b, a, source_coords[::-1])]:
                if (start == a and p["ONEWAY"] == "T") or (start == b and p["ONEWAY"] == "F"):
                    continue
                if p["ONEWAY"] not in {"B", "F", "T"}:
                    excluded["unknown_direction"] += 1
                    continue
                if not graph.has_edge(start, end) or graph[start][end]["weight"] > kilometers:
                    graph.add_edge(start, end, weight=kilometers, coordinates=line)
            road_nodes[key(p["GBSID"])] = (a, b)
    largest = max(nx.strongly_connected_components(graph), key=len)
    graph = graph.subgraph(largest).copy()
    assert len(graph) > 1000
    node_list = list(graph.nodes)
    node_tree = STRtree([Point(*node) for node in node_list])
    representatives = []
    fallback = []
    for z, polygon in enumerate(zone_geometries):
        candidates = [identifier for identifier, assigned in road_zones.items()
                      if assigned == z and identifier in road_nodes and any(node in graph for node in road_nodes[identifier])]
        if candidates:
            identifier = max(candidates, key=lambda k: (activity[k], k))
            representatives.append(next(node for node in road_nodes[identifier] if node in graph))
        else:
            index = node_tree.nearest(polygon.representative_point())
            representatives.append(node_list[index])
            fallback.append(z)
    distances, paths = [], {}
    for i, origin in enumerate(representatives):
        lengths, routes = nx.single_source_dijkstra(graph, origin, weight="weight")
        distances.append([round(lengths[destination], 5) for destination in representatives])
        for j, destination in enumerate(representatives):
            route = routes[destination]
            coords = []
            for a, b in zip(route, route[1:]):
                line = graph[a][b]["coordinates"]
                coords.extend(line if not coords else line[1:])
            paths[f"{i}:{j}"] = coords or [list(unproject(*origin))]
    names = json.loads((GEO / "neighborhoods.geojson").read_text())["features"]
    names.sort(key=lambda f: f["properties"]["neighborhood_id"])
    depot = next(i for i, f in enumerate(names) if f["properties"]["name"] == "Downtown West")
    return {"distances": distances, "paths": paths, "depot": depot,
            "service_points": [list(unproject(*point)) for point in representatives],
            "audit": {"nodes_in_largest_strong_component": len(graph), "directed_edges": graph.number_of_edges(),
                      "excluded_edges": dict(excluded), "fallback_service_points": fallback,
                      "node_snap_meters": 1, "direction_rule": "B bidirectional, F source geometry forward, T reverse; no turn restrictions",
                      "routing_model": "Shortest centerline distance within largest strongly connected component; service points chosen from training activity only"}}


if __name__ == "__main__":
    prepare()
