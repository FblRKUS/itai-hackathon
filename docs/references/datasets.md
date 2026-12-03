> December 1 update: the entire selected Minneapolis slice has been retrieved — 50 300 trips for June 3–16 and 18 004 rows of 07:00 snapshots. ObjectId and SHA-256 were checked. Final filters, joins, and train/test split are in [experiment.md](experiment.md); provenance is in the [manifest](../../data/processed/experiment/manifest.json). The initial research history is retained below; its timeouts concern early queries, not the completed slice.

# Datasets and city selection

Checked December 1, 2026. The aim is to use real movements and, if possible, observed scooter inventories. **Minneapolis was selected** — the user confirmed the choice on December 1, 2026 (D-04). The specific period had not yet been approved. The search independently covered city portals and research repositories; a lead from the neighboring JET project was also checked. [Check results and query parameters](dataset-checks.json).

## Selected city

**First rebalancing candidate — Minneapolis, 2024 season:** trips and separate availability observations use the same street/park segment identifiers. This reduces the need to invent the initial distribution. Before finalizing the choice, check geometry joins, matching date coverage, and separate handling of bicycles/scooters.

**Fallback for a quick start — Austin:** a simple Socrata API, real trips, and origin/destination zones. Initial inventory and service vehicle operations would need to be simulation parameters.

The city is confirmed; the model and algorithms have not yet been selected. The first demo may cover part of the city, but flows across the selected area's boundary must be accounted for.

## Comparison

| City | What is actually available | Geography / time | Access and suitability |
| --- | --- | --- | --- |
| **Minneapolis** | Trips for 2018–2025 in separate datasets; availability history for several seasons; 2024 trip and inventory APIs checked | Trip endpoints linked to street/trail centerline IDs; trip times rounded to half an hour | Public ArcGIS API. Metadata for the checked 2024 trip and inventory datasets states CC0. Best candidate for combining trips and inventories; requires a GIS join |
| **Austin** | Trip archive for 2018–2022: API returned **15 048 635 rows across all vehicle types** | Origin/destination census tracts from 2010; UTC and local time; sample times are multiples of 15 minutes | Public Socrata API, metadata: Public Domain. Convenient for a zonal demand model. Dataset is no longer updated as an individual trip history |
| **Chicago** | E-Scooter Trips for the ongoing program, plus separate 2019/2020 pilots | Ongoing dataset has community areas and their centroids; time rounded to the hour | API and sample rows checked. Easy to start, but coarser geography; metadata refers to Terms of Use |
| **Portland** | Trips in CSV; census block group geometry separately | Public CSV describes year, month, weekday/weekend, hour, and OD groups; no calendar day | City provides direct CSV (~100 MB) and GeoJSON links. Suitable for a typical-day profile; less suitable for replaying a specific date |
| **Munich** | TIER/VOI: idling periods, derived trips, vehicle information, and service boundaries, 2023–2025 | WGS84 coordinates and Unix timestamps; original observations every 3 minutes | Zenodo, ODbL 1.0. Good detail, but trips are inferred from availability; not a direct customer request log |

### Minneapolis: sources and checks

- [City Scooter Data page](https://www.ci.minneapolis.mn.us/getting-around/scooters/scooter-data/).
- [Trips 2024: source metadata page](https://www.arcgis.com/home/item.html?id=0607e3e32633409ca16f801ac240a524), [table schema](https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/Motorized_Foot_Scooter_and_eBike_Trips_2024/FeatureServer/0).
- [Availability 2024](https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/Scooter_and_Bike_Availability_2024/FeatureServer/0).
- [Availability 2019 description](https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/Scooter_Availability/FeatureServer): collected every four hours; issues on July 4–22, 2019 are noted separately. These conditions cannot automatically be extended to 2024.

Schemas and three rows from each 2024 API table were read. Trips contain `vehicleType`, `TripDuration`, `TripDistance`, `StartTime`, `EndTime`, `StartCenterlineID`, `EndCenterlineID`, and segment types. Inventories contain `PollTime`, `CompanyName`, `NumberAvailable`, `ClosestCenterlineID`, segment type, and `Neighborhood`. The inventory sample includes `Lime Bikes` and `Lime`: separate vehicle types using a checked company lookup rather than summing everything.

The trip source describes segment IDs as street GBSID or trail Feature Unique ID. Both corresponding geometries are needed, not just nearest OSM points. Geography: [MPLS Centerline](https://opendata.minneapolismn.gov/datasets/mpls-centerline), [trails](https://gisdata.mn.gov/dataset/us-mn-state-metrogis-trans-metro-colabtiv-trails-bike). The `GBSID` field was confirmed in the MPLS Centerline schema; join coverage had not yet been measured. Availability 2024 metadata also contains CC0. Full count and date-range queries for both 2024 tables timed out; those quantities were not confirmed. Check snapshot frequency, timestamp time zone, date coverage, and terms of the individual inventory dataset against its metadata before calculating scenarios.

### Austin: sources and checks

- [Shared Micromobility Vehicle Trips (2018–2022)](https://data.austintexas.gov/Transportation-and-Mobility/Shared-Micromobility-Vehicle-Trips-2018-2022-/7d8e-dm7r).
- [API](https://data.austintexas.gov/resource/7d8e-dm7r.json), [metadata and field definitions](https://data.austintexas.gov/api/views/7d8e-dm7r.json).
- [Transportation department explanation of exact-coordinate removal](https://atd-dts.gitbook.io/open-data/datasets/shared-micromobility-vehicle-trips).

A direct `count/min/max(start_time)` query returned 15 048 635 rows and the UTC range **2018-04-03 23:30 — 2022-04-04 15:45**. This is the range of the actual response, not a guarantee of continuity; the portal description and metadata date are not the last trip date. Filter `vehicle_type='scooter'`: the total includes other vehicle types.

An additional limited sample of 1 000 scooter rows was retrieved using UTC filter `[2019-09-01, 2019-09-08)`. Both census GEOIDs are populated in all these rows; in every row, `hour` differs from the hour in `start_time_us_central`, although metadata describes `hour` as local. The sample is not random and does not establish the quality of the entire archive. For daily profiles, derive hour and date from verified local time; do not trust auxiliary `hour/day_of_week/month` without checking. When selecting a period for a local day, account for UTC offset and DST (`America/Chicago`).

The published schema has no latitude/longitude, battery, or service-movement log. Zones are **2010** census tracts, requiring that version's geometry rather than a silent join to 2020. Duration in seconds and distance in meters are separate fields; rounded start/end times may coincide despite nonzero duration. Do not derive duration by simply subtracting rounded timestamps.

The user's lead was confirmed: `/Users/fblrkus/orca/jet-prd/research.md`, section 8, analyzes the same API; section 14 contains aggregation queries. That work studied trip lengths for a different task. Those estimates are not validation of OD flows or a rebalancing benchmark; no ready dataset was found in the inspected files. The neighboring project was not changed, and its business requirements are not transferred here.

### Chicago

[Metadata page](https://data.cityofchicago.org/Transportation/E-Scooter-Trips/2i5w-ykuw/about_data), [metadata](https://data.cityofchicago.org/api/views/2i5w-ykuw.json), [API](https://data.cityofchicago.org/resource/2i5w-ykuw.json).

Metadata and five API rows confirm OD community areas, their names and centroids, operator, length in meters, and duration in seconds. Coordinates are area centers, not parking locations. When working across years, check `vendor` values and exclude unsuitable categories; do not transfer filters between pilots and the ongoing dataset without verification. The full count/range query timed out; volume and latest data date are not claimed here as verified. Availability of a small sample does not guarantee a fast full download.

### Portland

[Official description and downloads](https://www.portland.gov/transportation/regulatory/escooterpdx/trips-dashboard), [CSV](https://pudlstorage1.blob.core.windows.net/public/transportation/mobility/escooter_trips_open_data.csv), [zone GeoJSON](https://pudlstorage1.blob.core.windows.net/public/transportation/mobility/census_block_groups.geojson).

The source describes recorded trips, anomaly filtering, and suppression of some geography using a privacy threshold. The published schema has no exact trip date; weekday/weekend does not distinguish Monday from Friday. An empirical profile can be built, but a specific day's sequence would have to be modeled. Links were found on the official page; the full CSV was not downloaded in this session, and its actual contents and license were not checked. Do not automatically treat a detailed city dashboard as a complete chronological dataset.

### Munich

[Zenodo v2, DOI 10.5281/zenodo.16947276](https://zenodo.org/records/16947276), [authors' paper on the method and limitations](https://pmc.ncbi.nlm.nih.gov/articles/PMC12553027/).

Zenodo metadata and the file list are available without registration; the dataset license is ODbL 1.0 (the paper has a different license). For TIER, `trips_tier.parquet.gz` and `idling_tier.parquet.gz` are approximately 90.8 and 46.5 MB; there is no need to download every vehicle type. Full Parquet files were not downloaded or read here.

According to the paper, trips are inferred from changes in idling locations using a 100 m threshold and a maximum duration of 6 hours. There are gaps, and round trips cannot be reconstructed; TIER coverage ends on November 6, 2024. Service movements cannot reliably be separated from customer trips; the reported MVG Rad validation is not validation of scooter trips. The data is therefore interesting for observed distribution but requires caution as a source of pure customer demand. Published schemas do not specify battery data.

## Other directions checked

- [Louisville: method and sample](https://github.com/louisvillemetro-innovation/Dockless-Open-Data). Provides a sample CSV and anonymization description: 15 minutes, coordinate rounding, and additional displacement of rare OD pairs. A current full city download was not confirmed; retained as a fallback.
- [MODAP, McGill](https://prod-platial.geog.mcgill.ca/modap/): European cities, but the accessible page text marks downloads as not yet ready. Not selected as the main source.
- [GBFS FAQ](https://gbfs.org/documentation/faq/): a live feed describes current state, not trip history. Historical collections such as Minneapolis are useful; starting weeks of live-feed collection one day before the hackathon is impractical.

## What will still be modeled

These are our conclusions about the experiment design, not fields in the data found:

- **Completed trips are not total demand.** People who wanted to ride but found no scooter are invisible. The correct description is a replay of observed trips as requests in a simulation, with this evaluation limitation.
- An availability snapshot provides observed inventory but does not explain every change: rentals, charging, repairs, operator movements, and observation gaps must be distinguished.
- Counterfactual improvement from our algorithm will be a simulation result. Historical trips already occurred under someone else's rebalancing policy; they cannot be attributed to our algorithm.
- Depots, van count/capacity, loading time, and charging parameters must be explicitly specified if absent from the chosen source. Austin also requires an initial inventory assumption.
- A zonal centroid is a service point in a simplified model. Customer trip length is not service van travel time. Realistic routing requires a road network and a separate time/distance matrix.
- Forecast target inventories using an earlier period; reserve future trips for evaluation. Check the brief's morning/evening patterns against the selected city rather than imposing them on the data.

## Next check before finalizing the city

1. For Minneapolis, download a short shared period of trips, snapshots, and the required geometry; measure street/trail ID join coverage, missing values, and time consistency. Check terms for both tables and geometries.
2. Continue with the selected Minneapolis data. If the GIS join or coverage proves problematic, record the issue and agree on a data/period change; Austin with 2010 census tracts remains the fallback.
3. After selection, download a limited reproducible slice outside Git; record URL, filters, date, checksum, row counts, units, and license. Add a retrieval recipe and a small permitted sample/aggregate to the repository.
4. Use real OD flows to define zone size, decision interval, and metrics, then close PLAN-01. No full benchmark or algorithm evaluation was created in this session.

## Check after selecting Minneapolis

Following the user's confirmation, a limited compatibility check was completed:

- Both 2024 table schemas specify `dateFieldsTimeReference: UTC / Etc/UTC`. Daily profiles require `America/Chicago`; separately verify that source values were not loaded as local time with an incorrect UTC label. The API declaration alone does not prove this.
- A scooter trip query with API filter `StartTime >= TIMESTAMP '2024-06-03 00:00:00' AND StartTime < TIMESTAMP '2024-06-04 00:00:00'` returned 1000 rows and `exceededTransferLimit=true`. This is a limited sample, not a complete day download or the full local day.
- All **8 of 8** street IDs in the initial small trip/inventory samples were found by `GBSID` in `MPLS_Centerline`; geometries were returned in EPSG:4326. This confirms the join method; full-dataset and trail ID join quality had not yet been checked. Carefully convert string IDs such as `19113.00` to numeric keys and count missing values separately.
- The snapshot query for the same day and first/last date queries timed out after 15 seconds. Completeness of the shared period was not yet confirmed. The next task is a paginated/ObjectId download and coverage check. When `exceededTransferLimit=true`, the first 1000 rows cannot be treated as the complete dataset.

Parameters and results are saved in [dataset-checks.json](dataset-checks.json). Application implementation and the benchmark had not yet started.
