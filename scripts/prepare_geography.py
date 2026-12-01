"""Download official Minneapolis geometry and derive land-use shares, not demand.

Run from the repository root. Raw downloads are cached outside version control.
"""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import csv
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import time

import requests
from pyproj import Transformer
from shapely import make_valid, transform as shapely_transform
from shapely.geometry import shape, mapping
from shapely.ops import clip_by_rect, unary_union
from shapely.strtree import STRtree


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/geography"
OUT = ROOT / "data/processed/geography"
BASE = "https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/"
SOURCES = {
    "neighborhoods": {
        "url": BASE + "Minneapolis_Neighborhoods/FeatureServer/0",
        "fields": "OBJECTID,BDNAME,BDNUM",
        "item": "ea0561bb00a94ba8b286a736464ee326",
        "license": "CC0 in City of Minneapolis item metadata",
    },
    "streets": {
        "url": BASE + "MPLS_Centerline/FeatureServer/0",
        "fields": "OBJECTID,GBSID,STREETALL,F_CLASS,ONEWAY,SPEED_LIM,RuleID",
        "item": "e68d01d782c04d88876bbd51e1c40702",
        "license": "CC0 in City of Minneapolis item metadata",
    },
    "landuse2020": {
        "url": "https://arcgis.metc.state.mn.us/data1/rest/services/planning/Land_Use/FeatureServer/0",
        "fields": "OBJECTID,LUSE2020,DESC2020",
        "item": "02083b659b744f3e8f0867cf06c8fdb4",
        "license": "Public domain, as stated in Metropolitan Council item metadata",
    },
}
CATEGORIES = ["residential", "office", "commercial", "industrial", "institutional",
              "recreation", "mixed_use", "transport", "water", "undeveloped", "other"]
CODE_GROUPS = {
    "111": "residential", "112": "residential", "113": "residential",
    "114": "residential", "115": "residential", "116": "residential",
    "120": "commercial", "130": "office", "141": "mixed_use",
    "142": "mixed_use", "143": "mixed_use", "151": "industrial",
    "153": "industrial", "160": "institutional", "170": "recreation",
    "173": "recreation", "201": "transport", "202": "transport",
    "203": "transport", "210": "undeveloped", "220": "water",
}


def transform(function, geometry):
    return shapely_transform(geometry, function, interleaved=False)


def get_json(url, params=None):
    for attempt in range(3):
        try:
            response = requests.get(url, params=params, timeout=45)
            response.raise_for_status()
            data = response.json()
            if "error" in data:
                raise ValueError(f"{url}: {data['error']}")
            return data
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def acquire(name, source):
    cache = RAW / f"{name}.geojson"
    provenance = RAW / f"{name}.provenance.json"
    precision = 9 if name == "streets" else 6
    if cache.exists() and provenance.exists():
        record = json.loads(provenance.read_text())
        if record.get("geometry_precision_degrees") == precision:
            assert hashlib.sha256(cache.read_bytes()).hexdigest() == record["sha256"], "Cache checksum mismatch"
            return json.loads(cache.read_text()), record
    metadata = get_json(source["url"], {"f": "json"})
    item = get_json("https://www.arcgis.com/sharing/rest/content/items/" + source["item"], {"f": "json"})
    write_json(RAW / f"{name}.metadata.json", metadata)
    write_json(RAW / f"{name}.item.json", item)
    selection = {"where": "1=1"}
    if name == "landuse2020":
        selection.update(geometry="-93.34,44.88,-93.18,45.08", geometryType="esriGeometryEnvelope",
                         inSR=4326, spatialRel="esriSpatialRelIntersects")
    ids = get_json(source["url"] + "/query", {"f": "json", "returnIdsOnly": "true", **selection})
    ids = sorted(ids["objectIds"])
    assert ids, f"No features for {name}"
    batch_size = 1 if name == "landuse2020" else 500
    batches = [ids[i:i + batch_size] for i in range(0, len(ids), batch_size)]

    def batch(part):
        prefix = f"{name}.p{precision}" if name == "streets" else name
        part_cache = RAW / f"{prefix}.batch-{part[0]}-{part[-1]}.json"
        if part_cache.exists():
            features = json.loads(part_cache.read_text())
            assert len(features) == len(part)
            return features
        params = {"f": "geojson", "objectIds": ",".join(map(str, part)),
                  "outFields": source["fields"], "outSR": 4326,
                  "returnGeometry": "true", "geometryPrecision": precision}
        if name == "streets":
            # Avoid IIS query-string limits for long lists of IDs. Streets use
            # the complete layer, so ID ranges select exactly the queried IDs.
            del params["objectIds"]
            params["where"] = f"{metadata['objectIdField']} >= {part[0]} AND {metadata['objectIdField']} <= {part[-1]}"
        if name == "landuse2020":
            # Approx. 8–11m display simplification; shares are approximate.
            params["maxAllowableOffset"] = "0.0001"
        data = get_json(source["url"] + "/query", params)
        assert not data.get("exceededTransferLimit"), f"Truncated batch: {name}"
        features = data["features"]
        assert len(features) == len(part), f"Incomplete batch: {name}"
        write_json(part_cache, features)
        return features

    features = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows in pool.map(batch, batches):
            features.extend(rows)
    oid = metadata["objectIdField"]
    returned = [f["properties"][oid] for f in features]
    assert len(returned) == len(set(returned)) and set(returned) == set(ids)
    result = {"type": "FeatureCollection", "features": features}
    write_json(cache, result)
    record = {**source, "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
              "selection": selection, "features": len(features),
              "sha256": hashlib.sha256(cache.read_bytes()).hexdigest(),
              "geometry_precision_degrees": precision,
              "max_allowable_offset_degrees": 0.0001 if name == "landuse2020" else None,
              "source_data_year": 2020 if name == "landuse2020" else "current download, not a 2024 archive"}
    write_json(provenance, record)
    print(f"Downloaded {name}: {len(features)} features", flush=True)
    return result, record


def polygons(geometry):
    if geometry.geom_type == "Polygon":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from polygons(part)


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    layers, provenance = {}, {}
    for name, source in SOURCES.items():
        layers[name], provenance[name] = acquire(name, source)
    assert all(f["geometry"] and shape(f["geometry"]).is_valid
               and not shape(f["geometry"]).is_empty
               for f in layers["streets"]["features"]), "Invalid street geometry"
    project = Transformer.from_crs(4326, 26915, always_xy=True).transform
    unproject = Transformer.from_crs(26915, 4326, always_xy=True).transform
    neighborhoods = [(f["properties"], make_valid(transform(project, shape(f["geometry"]))))
                     for f in layers["neighborhoods"]["features"]]
    city = unary_union([g for _, g in neighborhoods])
    land = []
    for feature in layers["landuse2020"]["features"]:
        projected = transform(project, shape(feature["geometry"]))
        geom = make_valid(clip_by_rect(projected, *city.bounds)).intersection(city)
        if not geom.is_empty and geom.area > 0:
            code = str(feature["properties"]["LUSE2020"])
            # Index individual polygons, not a city-wide MultiPolygon, to keep
            # neighborhood intersections local and avoid repeated global scans.
            for polygon in polygons(geom):
                land.append((feature["properties"], CODE_GROUPS.get(code, "other"), polygon))
    tree = STRtree([g for _, _, g in land])
    rows, features = [], []
    for properties, neighborhood in neighborhoods:
        areas = defaultdict(float)
        intersections = []
        for index in tree.query(neighborhood, predicate="intersects"):
            _, category, geometry = land[index]
            intersection = geometry.intersection(neighborhood)
            areas[category] += intersection.area
            if intersection.area > 0:
                intersections.append(intersection)
        covered = sum(areas.values())
        union_area = unary_union(intersections).area
        # Area-based interpretation only, not residents/jobs or demand density.
        activity = {k: areas[k] for k in CATEGORIES[:7]}
        activity_area = sum(activity.values())
        dominant = max(activity, key=activity.get) if activity_area else "unknown"
        confidence = activity.get(dominant, 0) / activity_area if activity_area else 0
        label = dominant if confidence >= 0.55 else "mixed"
        shares = {k + "_share": round(areas[k] / neighborhood.area, 6) for k in CATEGORIES}
        row = {"neighborhood_id": properties["BDNUM"], "name": properties["BDNAME"],
               "area_km2": round(neighborhood.area / 1e6, 6),
               "landuse_coverage": round(union_area / neighborhood.area, 6),
               "landuse_area_sum_ratio": round(covered / neighborhood.area, 6),
               "landuse_overlap_share": round(max(0, covered - union_area) / neighborhood.area, 6),
               "activity_dominant": dominant, "activity_dominant_share": round(confidence, 6),
               "area_based_label": label, **shares}
        assert neighborhood.is_valid and neighborhood.area > 0
        assert 0 <= row["landuse_coverage"] <= 1.000001, (row["name"], row["landuse_coverage"])
        rows.append(row)
        features.append({"type": "Feature", "properties": row, "geometry": mapping(transform(unproject, neighborhood))})
    rows.sort(key=lambda r: r["name"])
    with (OUT / "neighborhood_profiles.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    write_json(OUT / "neighborhoods.geojson", {"type": "FeatureCollection", "features": features})
    write_json(OUT / "landuse2020.geojson", {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {**p, "category": c}, "geometry": mapping(transform(unproject, g))}
        for p, c, g in land]})
    # Keep original street IDs; source geometry is not yet a validated routing graph.
    write_json(OUT / "streets.geojson", layers["streets"])
    audit = {"sources": provenance, "processing_crs": "EPSG:26915", "output_crs": "EPSG:4326",
             "package_versions": {name: version(name) for name in ["requests", "shapely", "pyproj", "matplotlib"]},
             "neighborhood_count": len(rows), "street_count": len(layers["streets"]["features"]),
             "labels": dict(Counter(r["area_based_label"] for r in rows)),
             "minimum_landuse_coverage": min(r["landuse_coverage"] for r in rows),
             "maximum_landuse_coverage": max(r["landuse_coverage"] for r in rows),
             "maximum_landuse_overlap_share": max(r["landuse_overlap_share"] for r in rows),
             "street_invalid_geometry_count": 0,
             "label_rule": "Largest activity land-use category >=55% of activity area; otherwise mixed. Heuristic, not demand classification.",
             "activity_categories": CATEGORIES[:7],
             "geometry_repair": "shapely.make_valid before intersections",
             "limitations": ["2020 land use vs 2024 trips", "Current streets and neighborhood boundaries, not historical 2024", "Land area does not measure jobs, residents, floor area or demand", "Institutional includes more than education", "Road topology, turns, speed units and directions not validated"]}
    draw_map(neighborhoods, land, layers["streets"], project)
    audit["output_sha256"] = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                              for path in sorted(OUT.iterdir()) if path.name != "manifest.json"}
    write_json(OUT / "manifest.json", audit)
    print(json.dumps({k: audit[k] for k in ["neighborhood_count", "street_count", "labels", "minimum_landuse_coverage", "maximum_landuse_coverage"]}), flush=True)


def draw_map(neighborhoods, land, streets, project):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Patch
    colors = {"residential": "#e6bd77", "office": "#6e85c1", "commercial": "#ce6f67",
              "industrial": "#8a7d91", "institutional": "#ac8ac8", "recreation": "#8fb79b",
              "mixed_use": "#dba585", "transport": "#b9babc", "water": "#91b9d0",
              "undeveloped": "#e1dfd3", "other": "#eeeeea"}
    fig, ax = plt.subplots(figsize=(11, 14), facecolor="#f8f7f3")
    ax.set_facecolor("#f8f7f3")
    for _, category, geom in land:
        # Matplotlib compound paths preserve polygon holes.
        from matplotlib.path import Path as MplPath
        from matplotlib.patches import PathPatch
        from shapely.geometry.polygon import orient
        for polygon in polygons(geom):
            polygon = orient(polygon)
            paths = [MplPath(list(ring.coords)) for ring in [polygon.exterior, *polygon.interiors]]
            ax.add_patch(PathPatch(MplPath.make_compound_path(*paths), facecolor=colors[category], edgecolor="none", lw=0))
    lines = []
    for feature in streets["features"]:
        if not feature["geometry"]:
            continue
        g = transform(project, shape(feature["geometry"]))
        for part in (g.geoms if g.geom_type == "MultiLineString" else [g]):
            lines.append(list(part.coords))
    ax.add_collection(LineCollection(lines, colors="#ffffff", linewidths=0.24, alpha=0.65))
    for props, geom in neighborhoods:
        for polygon in polygons(geom):
            ax.plot(*polygon.exterior.xy, color="#454b50", linewidth=0.35, alpha=0.7)
        if props["BDNAME"] in ["Downtown West", "Downtown East", "University of Minnesota", "North Loop", "Linden Hills", "Longfellow", "Camden Industrial"]:
            pt = geom.representative_point()
            ax.text(pt.x, pt.y, props["BDNAME"].replace(" ", "\n"), fontsize=6, ha="center", va="center", color="#202b33", bbox={"facecolor":"white", "alpha":0.7,"edgecolor":"none","pad":1})
    ax.autoscale_view()
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("MINNEAPOLIS\nStreets, neighborhoods & observed land use (2020)", loc="left", fontsize=17, pad=15, color="#24313a")
    fig.legend(handles=[Patch(facecolor=c, label=k.replace("_", " ")) for k, c in colors.items()], loc="lower left", bbox_to_anchor=(0.025, 0.1), frameon=True, fontsize=8, title="Land-use categories")
    fig.text(0.1, 0.025, "Sources: City of Minneapolis (CC0); Metropolitan Council (public domain).\nLand use: 2020; streets/boundaries: current download. Institutional includes education, healthcare and other uses.\nStreet geometry is not yet a validated routing graph. Neighborhood profiles: neighborhood_profiles.csv.", fontsize=8, color="#4b555e")
    fig.subplots_adjust(bottom=0.09, top=0.92)
    fig.savefig(OUT / "minneapolis_map.png", dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    main()
