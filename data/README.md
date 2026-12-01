# Географические данные Миннеаполиса

Подготовленные файлы находятся в `processed/geography/`:

- [Обзорная карта](processed/geography/minneapolis_map.png).
- [Районы и их признаки, CSV](processed/geography/neighborhood_profiles.csv).
- [Границы районов, GeoJSON](processed/geography/neighborhoods.geojson).
- [Улицы с GBSID, GeoJSON](processed/geography/streets.geojson).
- [Фактическое землепользование 2020, GeoJSON](processed/geography/landuse2020.geojson).
- [Источники, версии, checksum и проверки](processed/geography/manifest.json).

Выходные GeoJSON используют EPSG:4326, расчёт площадей — EPSG:26915. City of Minneapolis публикует использованные улицы и районы как CC0; Metropolitan Council указывает для своего землепользования public domain. Ссылки на карточки каждого источника находятся в [описании обработки](../docs/geography.md) и manifest.

Тип района — описательный признак по площади землепользования, а не измеренный спрос. Землепользование относится к 2020 году; улицы и границы — к текущей выгрузке. Улицы ещё не проверены как граф маршрутизации. Полные raw-выгрузки сохраняются в игнорируемом `raw/geography/`; восстановить их и выходы можно командой из [инструкции](../docs/geography.md).
