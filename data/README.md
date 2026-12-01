# Географические данные Миннеаполиса

Подготовленные файлы находятся в `processed/geography/`:

- [Обзорная карта](processed/geography/minneapolis_map.png).
- [Районы и их признаки, CSV](processed/geography/neighborhood_profiles.csv).
- [Границы районов, GeoJSON](processed/geography/neighborhoods.geojson).
- [Улицы с GBSID, GeoJSON](processed/geography/streets.geojson).
- [Фактическое землепользование 2020, GeoJSON](processed/geography/landuse2020.geojson).
- [Источники, версии, checksum и проверки](processed/geography/manifest.json).

Выходные GeoJSON используют EPSG:4326, расчёт площадей — EPSG:26915. City of Minneapolis публикует использованные улицы и районы как CC0; Metropolitan Council указывает для своего землепользования public domain. Ссылки на карточки каждого источника находятся в [описании обработки](../docs/references/geography.md) и manifest.

Тип района — описательный признак по площади землепользования, а не измеренный спрос. Землепользование относится к 2020 году; улицы и границы — к текущей выгрузке. На их основе подготовлен упрощённый направленный граф MVP; ограничения описаны в модели. Полные raw-выгрузки сохраняются в игнорируемом `raw/geography/`; восстановить их и выходы можно командой из [инструкции](../docs/references/geography.md).

## Срез эксперимента и результаты

Новый диспетчер использует [dispatch/bundle.json.gz](processed/dispatch/bundle.json.gz), [manifest](processed/dispatch/manifest.json) и отдельный [benchmark](processed/dispatch-benchmark/summary.json). Внутри реальный направленный граф, профили и пул заявок будних дней; 175 виртуальных самокатов, батареи, депо и экономические параметры моделируются. Подготовка — `make dispatch-data`, описание — [docs/model.md](../docs/model.md). Ниже перечислены файлы прежнего replay, сохранённого по `/legacy`.

- [bundle.json.gz](processed/experiment/bundle.json.gz): события, исходные запасы, цели, расстояния и пути; train 3–9 июня, test 10–16 июня 2024.
- [map.json](processed/experiment/map.json): упрощённая подложка интерфейса.
- [manifest.json](processed/experiment/manifest.json): запросы, SHA-256, число строк и аудит фильтров/join.
- [runs.csv](processed/benchmark/runs.csv) и [summary.json](processed/benchmark/summary.json): 189 локальных прогонов.

`make data` возобновляет загрузку из `raw/experiment/` и восстанавливает производные файлы. Полный выбранный срез уже скачан, raw исключён из Git; это не весь сезон и не все часы запасов. Правила модели, граничные потоки и ограничения — в [experiment.md](../docs/references/experiment.md), результаты — в [benchmark.md](../docs/references/benchmark.md).
