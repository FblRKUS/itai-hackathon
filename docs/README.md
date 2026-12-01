# Документация проекта

Прототип перераспределения и маршрутизации общих электросамокатов (Миннеаполис, 2024). Команда **secret deepseek api**. Запуск проекта — в [корневом README](../README.md), правила для агентов — в [AGENTS.md](../AGENTS.md).

## Основные документы

| Файл | Содержание |
| --- | --- |
| [requirements.md](requirements.md) | Бриф, сроки, оценивание, источники требований |
| [table.md](table.md) | Задачи, ответственные, статусы и результаты |
| [decisions.md](decisions.md) | Принятые решения и открытые вопросы |
| [model.md](model.md) | Правила симулятора, алгоритмы (none/greedy/SA), батареи, экономика, ограничения |
| [api.md](api.md) | Публичный API диспетчера |
| [benchmarks.md](benchmarks.md) | Общий benchmark v2 (1000 случаев) и ссылки на данные экспериментов |
| [demo.md](demo.md) | Сценарий показа, интерфейс, стенд зарядки, запасные скриншоты |
| [deployment.md](deployment.md) | Замер ресурсов (сервер 1 CPU / 2 GiB) и план Docker |
| [course.md](course.md) | Алгоритмы курса со страницами и связь с проектом |

## Справочные материалы (`references/`)

| Файл | Содержание |
| --- | --- |
| [materials.md](references/materials.md) | Каталог лекций и SHA-256 |
| [datasets.md](references/datasets.md), [dataset-checks.json](references/dataset-checks.json) | Сравнение открытых данных и проверки |
| [geography.md](references/geography.md) | Улицы, районы, землепользование, подготовка карты |
| [experiment.md](references/experiment.md), [benchmark.md](references/benchmark.md) | Прежний replay и его benchmark |
| [battery-economics.md](references/battery-economics.md) | Исходные решения по батареям и экономике |
| [depot-research.md](references/depot-research.md) | Поиск данных о депо (не подтверждено) |
| [charging-demo.md](references/charging-demo.md) | Синтетический стенд зарядки |
| [research.md](references/research.md) | Начальные внешние источники |

## Правила

Внутренние отчёты агентов (аудиты, журналы исправлений, проверки клона) в Git не коммитятся: они хранятся локально в `.work/reports/`. Канонические документы содержат только итоги.
