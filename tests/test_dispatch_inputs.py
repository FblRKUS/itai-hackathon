import gzip
import hashlib
import json
from datetime import datetime
from pathlib import Path

import networkx as nx
import pytest
from pyproj import Transformer

from backend.routing import RoadNetwork

DISPATCH_DIR = Path(__file__).resolve().parents[1] / "data/processed/dispatch"
BUNDLE_PATH = DISPATCH_DIR / "bundle.json.gz"
MANIFEST_PATH = DISPATCH_DIR / "manifest.json"


@pytest.fixture(scope="module")
def bundle_bytes():
    return BUNDLE_PATH.read_bytes()


@pytest.fixture(scope="module")
def bundle(bundle_bytes):
    return json.loads(gzip.decompress(bundle_bytes).decode("utf-8"))


@pytest.fixture(scope="module")
def manifest():
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def test_manifest_hash_and_counts(bundle_bytes, bundle, manifest):
    assert hashlib.sha256(bundle_bytes).hexdigest() == manifest["bundle_sha256"]
    assert bundle["manifest"]["historical_source_sha256"] == manifest["historical_source_sha256"]
    assert len(bundle["graph"]["nodes"]) == manifest["graph_nodes"]
    assert len(bundle["graph"]["edges"]) == manifest["graph_edges"]
    assert len(bundle["requests"]) == manifest["request_pool_rows"]
    assert manifest["closed_city"] is True
    assert manifest["depot_is_real"] is False


def test_graph_unique_edges_positive_lengths_and_connectivity(bundle):
    nodes = bundle["graph"]["nodes"]
    edges = bundle["graph"]["edges"]
    n_nodes = len(nodes)
    assert n_nodes > 0
    assert len(edges) > 0

    graph = nx.DiGraph()
    graph.add_nodes_from(range(n_nodes))
    seen_uv = set()
    proj = Transformer.from_crs(4326, 26915, always_xy=True).transform

    for u, v, km, coords, road_id, sensitivity in edges:
        assert 0 <= u < n_nodes
        assert 0 <= v < n_nodes
        assert u != v
        assert (u, v) not in seen_uv
        seen_uv.add((u, v))
        assert km > 0
        assert isinstance(road_id, str) and len(road_id) > 0
        assert 0.0 <= sensitivity <= 1.0
        assert len(coords) >= 2
        # Nodes are rounded to 1m in EPSG:26915 while coords are unrounded.
        nu, nv = proj(*nodes[u]), proj(*nodes[v])
        c0, c1 = proj(*coords[0]), proj(*coords[-1])
        assert ((nu[0] - c0[0]) ** 2 + (nu[1] - c0[1]) ** 2) ** 0.5 <= 1.0
        assert ((nv[0] - c1[0]) ** 2 + (nv[1] - c1[1]) ** 2) ** 0.5 <= 1.0
        graph.add_edge(u, v, km=km)

    assert nx.is_strongly_connected(graph)


def test_zone_nodes_match_service_points(bundle):
    nodes = bundle["graph"]["nodes"]
    zones = bundle["zones"]
    zone_nodes = bundle["zone_nodes"]
    assert len(zone_nodes) == len(zones) == 87
    assert len(set(zone_nodes)) == len(zones)
    for idx, zone in zip(zone_nodes, zones):
        assert 0 <= idx < len(nodes)
        sp = zone["properties"]["service_point"]
        assert nodes[idx] == pytest.approx(sp, abs=1e-6)


def test_road_network_routes_and_closes_on_dispatch_graph(bundle):
    rn = RoadNetwork(bundle["graph"])
    depot_node = bundle["zone_nodes"][bundle["depot"]]
    target_node = bundle["zone_nodes"][0]

    offpeak = rn.route(depot_node, target_node, 300, 20)
    rush = rn.route(depot_node, target_node, 0, 20)
    assert offpeak is not None and rush is not None
    assert offpeak["distance_km"] == pytest.approx(bundle["distances"][bundle["depot"]][0], abs=1e-4)
    assert rush["minutes"] > offpeak["minutes"]
    assert offpeak["nodes"][0] == depot_node and offpeak["nodes"][-1] == target_node

    closed_road = offpeak["roads"][0]
    rn.close({closed_road})
    rerouted = rn.route(depot_node, target_node, 300, 20)
    assert rerouted is None or closed_road not in rerouted["roads"]


def test_demand_pool_timestamps_ids_closed_city_and_distance_range(bundle):
    requests = bundle["requests"]
    n_zones = len(bundle["zones"])
    assert len(requests) > 0

    seen_ids = set()
    prev_key = None
    day_buckets = set()
    for trip_id, minute, duration_min, origin, destination, km in requests:
        assert isinstance(trip_id, str) and trip_id not in seen_ids
        seen_ids.add(trip_id)
        assert 0.0 <= minute < 5 * 1440
        day_buckets.add(int(minute // 1440))
        sort_key = (minute, trip_id)
        if prev_key is not None:
            assert prev_key <= sort_key
        prev_key = sort_key
        assert 1.0 < duration_min <= 420.0
        assert isinstance(origin, int) and 0 <= origin < n_zones
        assert isinstance(destination, int) and 0 <= destination < n_zones
        # City metadata states >24 miles (~38.624 km) and <=0 miles are excluded.
        assert 0.0 < km <= 38.625

    assert day_buckets == {0, 1, 2, 3, 4}


def test_train_test_disjoint_weekdays_and_depot_selection_rule(bundle, manifest):
    train_dates = manifest["training_dates"]
    eval_dates = bundle["dates"]
    assert len(eval_dates) == 5
    assert set(train_dates).isdisjoint(eval_dates)
    assert max(train_dates) < min(eval_dates)
    for d in eval_dates:
        assert datetime.fromisoformat(d).weekday() < 5

    assert manifest["depot_is_real"] is False
    depot = bundle["depot"]
    zones = bundle["zones"]
    assert zones[depot]["properties"]["industrial_share"] >= 0.1

    weights = [sum(row[z] for row in bundle["profiles"]["weekday"]["pickups"]) for z in range(len(zones))]
    candidates = [z for z, zobj in enumerate(zones) if zobj["properties"]["industrial_share"] >= 0.1]
    expected_depot = min(
        candidates,
        key=lambda z: sum(w * (bundle["distances"][z][i] + bundle["distances"][i][z]) for i, w in enumerate(weights)),
    )
    assert depot == expected_depot


def _node_roads(bundle):
    """{rounded EPSG:26915 xy: set of GBSID strings} for every node of the bundle graph."""
    proj = Transformer.from_crs(4326, 26915, always_xy=True).transform
    keys = [tuple(round(v) for v in proj(*n)) for n in bundle["graph"]["nodes"]]
    at = {}
    for u, v, _, _, road_id, _ in bundle["graph"]["edges"]:
        at.setdefault(keys[u], set()).add(road_id)
        at.setdefault(keys[v], set()).add(road_id)
    return at


def test_freeway_local_junction_rule(bundle, manifest):
    # GEO-06: coordinates/road ids, not node numbers. Hi = A10/A15, local = A30/A40 (+A25).
    rule = manifest["junction_rule"]
    assert (rule["mixed_nodes"], rule["kept_confirmed"], rule["split_unconfirmed"]) == (7, 5, 2)
    assert rule["split_node_xy_epsg26915"] == [[476718, 4980005], [476734, 4980017]]
    at = _node_roads(bundle)
    # Unconfirmed DUNWOODY TO 394 HOV <-> VAN WHITE: no node shares both sides.
    hov, van_white = {"26129", "22275"}, {"26124", "26128", "26130", "26152"}
    for roads in at.values():
        assert not (roads & hov and roads & van_white)
    # Confirmed by the city's own cross streets: I-394/Washington/3rd, I-94/Butler Pl stay connected.
    assert {"25862", "17869"} <= at[(478520, 4981265)]
    assert {"19419", "17077"} <= at[(481930, 4979069)]


def test_split_keeps_service_points_and_strong_connectivity(bundle):
    graph = nx.DiGraph()
    graph.add_edges_from((u, v) for u, v, *_ in bundle["graph"]["edges"])
    assert nx.is_strongly_connected(graph)
    assert len(set(bundle["zone_nodes"])) == len(bundle["zone_nodes"]) == 87
