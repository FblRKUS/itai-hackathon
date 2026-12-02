# Контракт нового диспетчера

Согласованный контракт параллельной реализации. Старые `/api/bootstrap` и `/api/compare` и `backend/engine.py` сохраняются для воспроизведения старого benchmark. Новый интерфейс по `/`, старый по `/legacy`.

## Вход

`GET /api/dispatch/bootstrap`: `zones` (те же GeoJSON, id 0–86), `dates` (5 будней), `depot` (индекс района), `depot_position` `[lon,lat]`, `manifest`, `map` (`roads`/`water` как в старом API). Реальное депо не заявляется. При необходимости `roads` — массив `{id, path: [lon,lat][]}` для выбора перекрытия.

`POST /api/dispatch/run`:

```json
{"date":"2024-06-10","mode":"task","period":"morning","fleet_size":175,"vehicles":3,"capacity":10,"speed_kmh":20,"days":1,"battery":false,"iterations":200,"seed":42,"environment_seed":2026,"charging_places":20,"charge_minutes":240,"van_cost_multiplier":1.5,"return_weight":1.1,"closures":[]}
```

`mode`: task или operations. `period`: morning/daytime/evening/night. Task — независимая задача фиксированного перераспределения без поездок клиентов, горизонт до следующего слота, батареи отключены. Operations — непрерывные 1–3 суток, начало 07:00, только последовательные будни из среза (никакого перехода через выходные), батареи опциональны. `fleet_size` 150–200, `vehicles` 2–5 (default 3), `capacity` ровно 10 в новом API. `iterations` 20–800. Неизвестные поля и даты запрещены. Все численные параметры ограничены, NaN/inf запрещены.

Дополнительное поле `return_to_depot`: boolean или null. null/отсутствие означает предпочтение возврата в operations и выключенный возврат в task; UI хранит невыбранное значение null и отправляет вычисленный boolean для текущего режима; ручной выбор сохраняется при смене режима. Вес `return_weight` не делает возврат жёстким ограничением. `maintenance_blocked` — подмножество физически пустых отказов, когда вывезенный на зарядку запас района ещё не замещён; энергетический штраф использует `energy_blocked + maintenance_blocked`.

Перекрытие: `{road_id: string, minute: number, duration: number}`. Время относительно начала опыта, без предвидения события планировщиком; до 10 событий, ID из подготовленного графа, продолжительность 5–240 минут. На UI добавление события на текущей минуте вызывает детерминированный пересчёт с тем же seed: прошлое сохраняется, меняется будущее. Ребро, которое машина уже проезжает, разрешается закончить; перепланирование в следующем узле. События трафика меняют будущие времена/пути.

## Выход

Сравнение всех трёх политик на одинаковой среде: `{date, mode, period, start_hour, horizon, config, results: {none,greedy,sa}}`.

Для каждого результата:

- `metrics`: `requests, served, unserved, service_rate` (null без запросов), `empty_blocked, energy_blocked, initial_scooters, relocated, collected, deployed, charged, distance_km, vehicle_minutes, runtime_ms, constraint_violations, remaining_imbalance, completed, makespan_minutes` (null, если задача не завершена; оба completed/makespan null в operations), `replans, revenue, van_cost, charging_cost, operating_profit, energy_penalty, terminal_return_cost, objective`.
- `frames` каждую модельную минуту: `minute, stock[], targets[], low_battery[], in_transit, mean_soc, served, unserved, depot: {ready,charging,queued}, trucks[]`. Truck: `id` (0–2), `position: [lon,lat]`, `node`, `load`, `status`, `next_road_id: string|null`. Позиция интерполируется вдоль фактического проезжаемого ребра. Можно добавить `closed_roads[]` и per-zone served/unserved.
- `moves[]`: `{id, truck_id, departure, arrival: number|null, completed: boolean, origin, destination, action, quantity, distance_km, path: [lon,lat][], roads: string[], segments?: [{departure,arrival,path}]}`. Origin/destination — индексы районов, геометрия лежит прямо в move, разные перепланированные пути одной пары не затираются. Для движений из промежуточного узла допустим null origin, путь всегда задан. Незавершённый рейс имеет arrival=null и completed=false, временные сегменты соответствуют roads по индексам.
- `route_sheets[]`: по фургону `{truck_id, distance_km, vehicle_minutes, delivered, collected, finished_at, stops[]}`; stop `{minute, zone, action, quantity}`. Назначения можно вывести из moves, но route sheets показывают фактически выполненные действия отдельно от запланированных.
- `events[]`: `{minute, kind, text, truck_id?, road_id?}` для закрытий/открытий/перепланирования/недостижимости и зарядки. Если задан `truck_id`, первое число в `text` — этот же номер с нуля (на любом языке): UI заменяет его на номер с единицы.
- `initial_scooters`/`final_scooters`: индивидуальные `{id,soc,health,location,...}` для аудита; `depot_releases[]` с SOC=1. Полный набор единиц сохраняется.

`constraint_violations` — число непройденных проверок, а не отдельных нарушений. Сохранение парка, диапазон SOC 0–1, health не выше 1 и вместимость проверяются при построении кадра и ещё раз в конце горизонта, поэтому длительное нарушение считается в каждом кадре и число зависит от `frame_interval` (веб — 1 мин, по умолчанию в Python — 5 мин). В multistop вместимость дополнительно проверяется при каждой погрузке. Ноль означает, что в этих проверках нарушений не найдено; вне кадров и погрузок multistop состояние не проверяется.

Параметры зарядки/тарифы/износ синтетические и подписываются в UI. Прибыль не заменяет makespan обязательной задачи. В task показывать остаток дисбаланса; в operations — обслуживание/энергию/экономику, не выдавать постоянный текущий дефицит за завершённую статическую задачу.

`refusal_penalty` (0–1000, default 100) задаёт одинаковый штраф за любую необслуженную заявку в operations: обычную пустоту, энергию или maintenance. В конфигурации ответа он также присутствует явно; Python-коэффициенты `energy_penalty`/`empty_penalty` равны выбранному значению. В метриках новые `empty_penalty` и `service_penalty`; общий штраф — сумма энергетической компоненты и обычной пустоты без maintenance-дублирования, то есть `refusal_penalty × unserved`. `objective = operating_profit − service_penalty − terminal_return_cost`. При нуле штрафы отключены. Прежние клиенты без нового поля получают default 100.

Ответы больше 1000 байт поддерживают gzip при `Accept-Encoding: gzip`, с `Vary: Accept-Encoding`. После распаковки JSON тот же; браузер выполняет распаковку автоматически. Без согласования сжатия возвращается обычный JSON. Кеш хранит не более 4 готовых несжатых JSON-ответов, не объектные деревья результатов; сжатие — отдельный транспортный слой. Готовый ответ из кеша не занимает слот расчёта и отдаётся, даже когда оба слота заняты; новый расчёт в этом случае получает 429.

## Данные

`data/processed/dispatch/bundle.json.gz`, рецепт `scripts/prepare_dispatch.py`: graph `{nodes: [lon,lat][], edges: [u,v,km,coords,road_id,sensitivity][]}`, `zone_nodes`, `zones`, `profiles`, `initial` (исторические веса по районам), `distances`, `requests: [id,minute_from_June10_07,duration_minutes,origin,destination,km][]`, `dates`, `depot`, `manifest`. Замкнутый городской сценарий исключает неизвестные/trail-концы явно. Самокаты/заявки масштабируются к 175; исходные агрегаты — не траектории идентифицируемых самокатов.

Модельное депо выбрано среди районов с >=10% промышленного землепользования по минимуму взвешенного обучающим спросом расстояния туда/обратно: North Loop. Одно депо, 20 одновременных зарядок, 240 минут 0→100% по умолчанию; запас депо включается в общий парк. Это рабочие параметры реализации, не реальные сведения об операторе.
