# Minneapolis geographic data

Prepared files are in `processed/geography/`:

- [Overview map](processed/geography/minneapolis_map.png).
- [Neighborhoods and their features, CSV](processed/geography/neighborhood_profiles.csv).
- [Neighborhood boundaries, GeoJSON](processed/geography/neighborhoods.geojson).
- [Streets with GBSID, GeoJSON](processed/geography/streets.geojson).
- [Actual land use in 2020, GeoJSON](processed/geography/landuse2020.geojson).
- [Sources, versions, checksums, and checks](processed/geography/manifest.json).

Output GeoJSON uses EPSG:4326; areas are calculated in EPSG:26915. The City of Minneapolis publishes the streets and neighborhoods used here under CC0; the Metropolitan Council identifies its land use data as public domain. Links to each source's metadata page are in the [processing description](../docs/references/geography.md) and manifest.

Neighborhood type is a descriptive feature based on land use area, not measured demand. Land use dates from 2020; streets and boundaries come from the current download. These layers were used to prepare a simplified directed MVP graph; its limitations are described in the model. Full raw downloads are stored in the ignored `raw/geography/` directory; the command in the [instructions](../docs/references/geography.md) restores them and the outputs.

## Experiment slice and results

The new dispatcher uses [dispatch/bundle.json.gz](processed/dispatch/bundle.json.gz), its [manifest](processed/dispatch/manifest.json), and a separate [benchmark](processed/dispatch-benchmark/summary.json). It contains a real directed graph, profiles, and a weekday request pool; the 175 virtual scooters, batteries, depot, and economic parameters are modeled. Preparation: `make dispatch-data`; description: [docs/model.md](../docs/model.md). The files below belong to the previous replay, retained at `/legacy`.

- [bundle.json.gz](processed/experiment/bundle.json.gz): events, initial inventories, targets, distances, and paths; training June 3–9, testing June 10–16, 2024.
- [map.json](processed/experiment/map.json): simplified UI map layer.
- [manifest.json](processed/experiment/manifest.json): queries, SHA-256, row counts, and filter/join audit.
- [runs.csv](processed/benchmark/runs.csv) and [summary.json](processed/benchmark/summary.json): 189 local runs.

`make data` resumes downloading from `raw/experiment/` and restores derived files. The entire selected slice has already been downloaded; raw data is excluded from Git. This is neither the full season nor availability snapshots for every hour. Model rules, boundary flows, and limitations are in [experiment.md](../docs/references/experiment.md); results are in [benchmark.md](../docs/references/benchmark.md).
