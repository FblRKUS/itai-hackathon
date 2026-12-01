"""Snapshot the city's cross-street attributes for freeway/local junction nodes.

Official MPLS_Centerline FeatureServer, fields F_XSTREET_1..3/T_XSTREET_1..3, queried by GBSID
for segments at A10/A15 + A25/A30/A40 meeting nodes (see prepare_dispatch.mixed_nodes).
Writes data/processed/geography/cross_streets.json (small, no personal data).
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import requests
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from prepare_dispatch import XFIELDS, mixed_nodes

URL = 'https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/MPLS_Centerline/FeatureServer/0/query'
geo = ROOT / 'data/processed/geography'
roads = json.loads((geo / 'streets.geojson').read_text())['features']
ids = sorted({s[0] for segs in mixed_nodes(roads, Transformer.from_crs(4326, 26915, always_xy=True).transform).values() for s in segs})
response = requests.post(URL, data=dict(where=f"GBSID in ({','.join(map(str, ids))})",
                                        outFields=','.join(['GBSID', 'STREETALL', 'F_CLASS'] + XFIELDS),
                                        returnGeometry='false', f='json'), timeout=60)
response.raise_for_status()
rows = sorted((f['attributes'] for f in response.json()['features']), key=lambda r: r['GBSID'])
assert {r['GBSID'] for r in rows} == set(ids), 'service did not return every requested GBSID'
out = dict(source=URL, item='e68d01d782c04d88876bbd51e1c40702', license='CC0 in City of Minneapolis item metadata',
           fetched_at_utc=datetime.now(timezone.utc).isoformat(timespec='seconds'),
           note='Current service values, not a 2024 archive. Empty cross-street = unknown, not a prohibition.',
           response_rows_sha256=hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
           segments={str(r['GBSID']): r for r in rows})
(geo / 'cross_streets.json').write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n')
print(len(rows), 'segments')
