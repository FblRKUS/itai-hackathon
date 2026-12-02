import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowDownToLine,
  Bike,
  Check,
  ChevronDown,
  CircleHelp,
  Clock3,
  Layers3,
  LoaderCircle,
  Maximize2,
  Minus,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Route,
  SlidersHorizontal,
  Truck,
  X,
} from "lucide-react";
import type {
  Bootstrap,
  Comparison,
  Frame,
  Geometry,
  Method,
  Parameters,
  Position,
  Result,
  Zone,
} from "./types";

const METHODS: Method[] = ["none", "greedy", "sa"];
const NAMES: Record<Method, string> = {
  none: "Без перераспределения",
  greedy: "Greedy",
  sa: "Simulated annealing",
};
const LABELS: Record<string, string> = {
  residential: "Жилая территория",
  mixed: "Смешанный район",
  institutional: "Учреждения и образование",
  industrial: "Промышленная территория",
  recreation: "Парки и рекреация",
  commercial: "Коммерческая территория",
  office: "Офисы",
};
const DEFAULTS = {
  capacity: 20,
  speed_kmh: 20,
  fleet_fraction: 1,
  iterations: 300,
  seed: 42,
};
const number = (n: number) =>
  new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(n);
const clock = (minute: number) =>
  `${String(7 + Math.floor(minute / 60)).padStart(2, "0")}:${String(Math.floor(minute % 60)).padStart(2, "0")}`;
const dateLabel = (value: string) =>
  new Date(`${value}T12:00:00`).toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "long",
    weekday: "short",
  });
const project = ([lon, lat]: Position): Position => [
  (lon + 93.34) * 79000,
  (45.08 - lat) * 111000,
];

function linePath(points: Position[], close = false) {
  return (
    points
      .map(
        (point, i) =>
          `${i ? "L" : "M"}${project(point)
            .map((n) => n.toFixed(1))
            .join(",")}`,
      )
      .join("") + (close ? "Z" : "")
  );
}

function geometryPath(geometry: Geometry): string {
  if (geometry.type === "Polygon")
    return (geometry.coordinates as Position[][])
      .map((r) => linePath(r, true))
      .join("");
  if (geometry.type === "MultiPolygon")
    return (geometry.coordinates as Position[][][])
      .flatMap((p) => p.map((r) => linePath(r, true)))
      .join("");
  if (geometry.type === "LineString")
    return linePath(geometry.coordinates as Position[]);
  if (geometry.type === "MultiLineString")
    return (geometry.coordinates as Position[][])
      .map((r) => linePath(r))
      .join("");
  return "";
}

async function json<T>(url: string, body?: unknown): Promise<T> {
  const response = await fetch(
    url,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : undefined,
  );
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Не удалось выполнить запрос. Проверьте параметры и повторите.",
    );
  return data;
}

function MapView({
  bootstrap,
  result,
  frame,
  minute,
  selected,
  onSelect,
  showLanduse,
}: {
  bootstrap: Bootstrap;
  result?: Result;
  frame?: Frame;
  minute: number;
  selected: number | null;
  onSelect: (id: number) => void;
  showLanduse: boolean;
}) {
  const [view, setView] = useState([2600, 6900, 7800, 6900]);
  const drag = useRef<{
    x: number;
    y: number;
    start: number[];
    moved: boolean;
  } | null>(null);
  const dragged = useRef(false);
  const roads = useMemo(
    () => bootstrap.map.roads.map(geometryPath).join(""),
    [bootstrap],
  );
  const water = useMemo(
    () => bootstrap.map.water.map(geometryPath).join(""),
    [bootstrap],
  );
  const zones = useMemo(
    () =>
      bootstrap.zones.map((z) => ({ zone: z, path: geometryPath(z.geometry) })),
    [bootstrap],
  );
  const completed =
    result?.moves.filter((move) => move.arrival <= minute) || [];
  const current = result?.moves.find(
    (move) =>
      move.departure <= minute && minute < (move.service_end ?? move.arrival),
  );
  const pathFor = (origin: number, destination: number) =>
    result?.paths[`${origin}:${destination}`] || [];
  let truckPoint = frame
    ? bootstrap.zones[frame.truck_position]?.properties.service_point
    : bootstrap.zones[bootstrap.depot]?.properties.service_point;
  if (current && minute < current.arrival) {
    const route = pathFor(current.origin, current.destination);
    const progress =
      (minute - current.departure) /
      Math.max(0.001, current.arrival - current.departure);
    truckPoint =
      route[Math.min(route.length - 1, Math.floor(progress * route.length))] ||
      truckPoint;
  } else if (current)
    truckPoint = bootstrap.zones[current.destination].properties.service_point;
  const zoom = (factor: number) =>
    setView(([x, y, w, h]) => [
      x + (w * (1 - factor)) / 2,
      y + (h * (1 - factor)) / 2,
      w * factor,
      h * factor,
    ]);
  return (
    <div className="map-canvas" data-testid="map">
      <svg
        className="city-map"
        viewBox={view.join(" ")}
        role="group"
        aria-label="Карта районов Миннеаполиса и запасы самокатов"
        onPointerDown={(event) => {
          drag.current = {
            x: event.clientX,
            y: event.clientY,
            start: view,
            moved: false,
          };
          dragged.current = false;
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          const start = drag.current;
          if (!start) return;
          const dx = event.clientX - start.x,
            dy = event.clientY - start.y;
          if (Math.abs(dx) + Math.abs(dy) > 4) {
            start.moved = true;
            dragged.current = true;
          }
          if (start.moved) {
            const bounds = event.currentTarget.getBoundingClientRect();
            const scale = Math.max(
              start.start[2] / bounds.width,
              start.start[3] / bounds.height,
            );
            setView([
              start.start[0] - dx * scale,
              start.start[1] - dy * scale,
              start.start[2],
              start.start[3],
            ]);
          }
        }}
        onPointerUp={() => {
          drag.current = null;
        }}
        onPointerCancel={() => {
          drag.current = null;
        }}
      >
        <defs>
          <pattern
            id="map-grid"
            width="500"
            height="500"
            patternUnits="userSpaceOnUse"
          >
            <path
              d="M500 0H0V500"
              fill="none"
              stroke="rgb(var(--map-zone-line) / 0.4)"
              strokeWidth="1"
            />
          </pattern>
        </defs>
        <rect
          x="-30000"
          y="-30000"
          width="80000"
          height="80000"
          fill="rgb(var(--map-bg))"
        />
        <rect
          x="-30000"
          y="-30000"
          width="80000"
          height="80000"
          fill="url(#map-grid)"
        />
        {zones.map(({ zone, path }) => (
          <path
            key={zone.properties.id}
            d={path}
            fillRule="evenodd"
            className={`zone-shape ${selected === zone.properties.id ? "selected" : ""}`}
            fill={
              showLanduse
                ? {
                    residential: "var(--lu-residential)",
                    industrial: "var(--lu-industrial)",
                    institutional: "var(--lu-institutional)",
                    recreation: "var(--lu-recreation)",
                    mixed: "var(--lu-mixed)",
                  }[zone.properties.area_based_label] || "rgb(var(--map-zone))"
                : "rgb(var(--map-zone))"
            }
            onClick={() => {
              if (!dragged.current) onSelect(zone.properties.id);
            }}
          >
            <title>{zone.properties.name}</title>
          </path>
        ))}
        <path
          d={water}
          fill="rgb(var(--map-water))"
          stroke="none"
          fillRule="evenodd"
          pointerEvents="none"
        />
        <path
          d={roads}
          fill="none"
          stroke="rgb(var(--map-road))"
          strokeWidth="10"
          opacity="0.1"
          pointerEvents="none"
        />
        {completed.map((move, i) => (
          <path
            key={i}
            d={linePath(pathFor(move.origin, move.destination))}
            className="route-line past"
          />
        ))}
        {current && (
          <path
            d={linePath(pathFor(current.origin, current.destination))}
            className="route-line active"
          />
        )}
        {frame &&
          bootstrap.zones.map((zone) => {
            const id = zone.properties.id,
              stock = frame.stock[id],
              deficit = Math.max(0, frame.targets[id] - stock);
            const [x, y] = project(zone.properties.service_point);
            const radius = Math.min(190, 55 + Math.sqrt(stock) * 12);
            return (
              <g
                key={id}
                className="inventory-marker"
                tabIndex={0}
                role="button"
                aria-label={`${zone.properties.name}: ${stock} самокатов`}
                onClick={() => {
                  if (!dragged.current) onSelect(id);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") onSelect(id);
                }}
              >
                <title>
                  {zone.properties.name}: {stock} самокатов; целевой запас{" "}
                  {frame.targets[id]}
                </title>
                <circle
                  cx={x}
                  cy={y}
                  r={radius}
                  fill={
                    stock === 0 && deficit
                      ? "rgb(var(--c-danger))"
                      : deficit
                        ? "rgb(var(--c-warn))"
                        : stock
                          ? "rgb(var(--c-accent))"
                          : "rgb(var(--c-fg-3))"
                  }
                  stroke={selected === id ? "rgb(var(--c-strong))" : "rgb(var(--map-bg))"}
                  strokeWidth={selected === id ? 26 : 12}
                />
                {stock > 0 && (
                  <text
                    x={x}
                    y={y}
                    textAnchor="middle"
                    dominantBaseline="central"
                    fill="rgb(var(--c-on-accent))"
                    fontSize={Math.max(84, radius * 0.8)}
                    fontWeight="600"
                  >
                    {stock}
                  </text>
                )}
              </g>
            );
          })}
        {truckPoint && result?.method !== "none" && (
          <g
            transform={`translate(${project(truckPoint).join(",")})`}
            className="truck-marker"
          >
            <circle r="160" fill="rgb(var(--c-accent))" stroke="rgb(var(--map-bg))" strokeWidth="20" />
            <path
              d="M-80-50H20V30H-80ZM20-20H60L85 10V30H20M-45 50h1M55 50h1"
              fill="none"
              stroke="rgb(var(--c-on-accent))"
              strokeWidth="20"
              strokeLinecap="round"
            />
          </g>
        )}
      </svg>
      <div className="map-caption">
        <span className="eyebrow">Minneapolis · MN</span>
        <span>Уличная сеть и 87 районов</span>
      </div>
      <div className="map-controls">
        <button aria-label="Приблизить карту" onClick={() => zoom(0.75)}>
          <Plus size={18} />
        </button>
        <button aria-label="Отдалить карту" onClick={() => zoom(1.33)}>
          <Minus size={18} />
        </button>
        <button
          aria-label="Показать весь город"
          onClick={() => setView([0, 1400, 14000, 22000])}
        >
          <Maximize2 size={17} />
        </button>
        <button
          aria-label="Вернуться к центру"
          onClick={() => setView([2600, 6900, 7800, 6900])}
        >
          <RotateCcw size={17} />
        </button>
      </div>
      <div className="map-legend">
        <span>
          <i className="navy" />
          Запас достаточен
        </span>
        <span>
          <i className="gold" />
          Ниже цели
        </span>
        <span>
          <i className="rust" />
          Нет самокатов
        </span>
        <span>
          <i className="orange" />
          Фургон
        </span>
      </div>
      <div className="map-attribution">
        City of Minneapolis · CC0 · Геометрия улиц — текущая версия
      </div>
    </div>
  );
}

function ZoneDetails({
  zone,
  result,
  frame,
}: {
  zone: Zone;
  result?: Result;
  frame?: Frame;
}) {
  const id = zone.properties.id;
  const points = result?.frames || [];
  const high = Math.max(
    1,
    ...points.map((f) => Math.max(f.stock[id], f.targets[id])),
  );
  const chart = (field: "stock" | "targets") =>
    points
      .map(
        (f, i) =>
          `${i ? "L" : "M"}${((f.minute / 900) * 280).toFixed(1)},${(80 - (f[field][id] / high) * 70).toFixed(1)}`,
      )
      .join("");
  const shares = [
    ["Жильё", zone.properties.residential_share],
    ["Офисы", zone.properties.office_share],
    ["Торговля", zone.properties.commercial_share],
    ["Учреждения", zone.properties.institutional_share],
    ["Промышленность", zone.properties.industrial_share],
    ["Парки", zone.properties.recreation_share],
    ["Смешанная застройка", zone.properties.mixed_use_share],
  ] as [string, number][];
  return (
    <section className="zone-detail" aria-label="Детали района">
      <span className="eyebrow">Выбранный район</span>
      <h3>{zone.properties.name}</h3>
      <p className="muted">
        {LABELS[zone.properties.area_based_label] || "Смешанный район"}
      </p>
      <div className="zone-numbers">
        <div>
          <strong>{frame?.stock[id] ?? "—"}</strong>
          <span>доступно сейчас</span>
        </div>
        <div>
          <strong>{frame?.targets[id] ?? "—"}</strong>
          <span>целевой запас</span>
        </div>
      </div>
      <div className="small-heading">
        <span>Запас в течение дня</span>
        <span>07–22</span>
      </div>
      <svg
        viewBox="0 0 280 90"
        className="stock-chart"
        aria-label="График запаса выбранного района"
      >
        <path d="M0 80H280M0 45H280M0 10H280" stroke="rgb(var(--c-ov) / 0.1)" />
        <path
          d={chart("targets")}
          fill="none"
          stroke="rgb(var(--c-warn))"
          strokeWidth="1.5"
          strokeDasharray="4 3"
        />
        <path d={chart("stock")} fill="none" stroke="rgb(var(--c-accent))" strokeWidth="2" />
      </svg>
      <div className="chart-key">
        <span>
          <i className="navy" />
          Запас
        </span>
        <span>
          <i className="gold" />
          Цель по прошлой неделе
        </span>
      </div>
      <div className="small-heading">
        <span>Типы территории</span>
        <span>2020</span>
      </div>
      <div className="share-bars">
        {shares
          .filter(([, value]) => value > 0.005)
          .sort((a, b) => b[1] - a[1])
          .map(([label, value]) => (
            <div key={label}>
              <span>{label}</span>
              <div>
                <i style={{ width: `${Math.min(100, value * 100)}%` }} />
              </div>
              <b>{Math.round(value * 100)}%</b>
            </div>
          ))}
      </div>
    </section>
  );
}

function App() {
  const [bootstrap, setBootstrap] = useState<Bootstrap>();
  const [comparison, setComparison] = useState<Comparison>();
  const [parameters, setParameters] = useState<Parameters>({
    date: "",
    ...DEFAULTS,
  });
  const [applied, setApplied] = useState<Parameters>();
  const [method, setMethod] = useState<Method>("sa");
  const [minute, setMinute] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState(false);
  const [showLanduse, setShowLanduse] = useState(false);
  const [tab, setTab] = useState<"settings" | "zone">("settings");
  const initialized = useRef(false);

  async function run(values: Parameters) {
    setBusy(true);
    setError("");
    setPlaying(false);
    try {
      const data = await json<Comparison>("/api/compare", values);
      setComparison(data);
      setApplied({ ...values });
      setMinute(0);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка расчёта");
    } finally {
      setBusy(false);
    }
  }
  async function initialize() {
    setError("");
    try {
      const data = await json<Bootstrap>("/api/bootstrap");
      setBootstrap(data);
      const values = { date: data.dates[0], ...DEFAULTS };
      setParameters(values);
      await run(values);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось загрузить данные");
    }
  }
  useEffect(() => {
    if (!initialized.current) {
      initialized.current = true;
      void initialize();
    }
  }, []);
  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(
      () =>
        setMinute((t) => {
          if (t >= 900) {
            setPlaying(false);
            return 900;
          }
          return Math.min(900, t + 5);
        }),
      160,
    );
    return () => window.clearInterval(id);
  }, [playing]);
  useEffect(() => {
    if (!info) return;
    const listener = (e: KeyboardEvent) => {
      if (e.key === "Escape") setInfo(false);
    };
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, [info]);
  const result = comparison?.results[method];
  const frame =
    result?.frames[Math.min(result.frames.length - 1, Math.floor(minute / 5))];
  const dirty = Boolean(
    applied && JSON.stringify(parameters) !== JSON.stringify(applied),
  );
  const baseline = comparison?.results.none.metrics;
  const selectedZone = bootstrap?.zones.find(
    (zone) => zone.properties.id === selected,
  );
  const update = <K extends keyof Parameters>(key: K, value: Parameters[K]) =>
    setParameters((current) => ({ ...current, [key]: value }));
  const onSelect = (id: number) => {
    setSelected(id);
    setTab("zone");
  };

  return (
    <div className="app-shell">
      <header className="app-header">
        <a className="brand" href="/" aria-label="Rebalance главная">
          <span className="brand-icon">
            <Route size={24} />
          </span>
          <span>
            rebalance<span className="brand-period">.</span>
            <small>Minneapolis dispatch lab</small>
          </span>
        </a>
        <div className="header-context">
          <span>Intro to AI</span>
          <b>Исторические данные · июнь 2024</b>
        </div>
        <button className="quiet-button" onClick={() => setInfo(true)}>
          <CircleHelp size={17} />
          <span>О данных и модели</span>
        </button>
      </header>
      <main>
        <div className="page-heading">
          <div>
            <p className="eyebrow">Эксперимент с перераспределением</p>
            <h1>
              Диспетчерская самокатов
            </h1>
            <p>Миннеаполис · 87 районов · сравнение трёх стратегий</p>
          </div>
          <div className="experiment-tag">
            <Activity size={16} />
            Результаты симуляции
          </div>
        </div>
        <div className="experiment-toolbar">
          <div className="date-control">
            <label htmlFor="day">День эксперимента</label>
            <div className="select-wrap">
              <select
                id="day"
                aria-label="День эксперимента"
                value={parameters.date}
                disabled={!bootstrap || busy}
                onChange={(e) => update("date", e.target.value)}
              >
                {bootstrap?.dates.map((date) => (
                  <option key={date} value={date}>
                    {dateLabel(date)}
                  </option>
                ))}
              </select>
              <ChevronDown size={15} />
            </div>
          </div>
          <div className="training-note">
            <Check size={17} />
            <span>
              Обучение: 3–9 июня
              <br />
              <b>Проверка: 10–16 июня</b>
            </span>
          </div>
          <div className="toolbar-right">
            {dirty && <span className="dirty-note">Параметры изменены</span>}
            <button
              className="primary-button"
              disabled={!bootstrap || busy}
              onClick={() => void run(parameters)}
            >
              {busy ? (
                <LoaderCircle size={17} className="spin" />
              ) : (
                <Play size={16} />
              )}
              <span>{busy ? "Считаем стратегии…" : "Сравнить стратегии"}</span>
            </button>
          </div>
        </div>
        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
            <button
              onClick={() =>
                bootstrap ? void run(parameters) : void initialize()
              }
            >
              Повторить
            </button>
          </div>
        )}
        <section className="metrics-strip" aria-label="Итоговые показатели дня">
          <div>
            <span>
              <Bike size={17} />
              Выполнено поездок
            </span>
            <strong>
              {result ? number(result.metrics.served) : "—"}
              <small> / {result ? number(result.metrics.requests) : "—"}</small>
            </strong>
            <p>
              {result
                ? `${number(result.metrics.service_rate * 100)}% наблюдаемых запросов`
                : "Загрузка реальных поездок"}
            </p>
          </div>
          <div>
            <span>
              <Activity size={17} />
              Не хватило самоката
            </span>
            <strong>{result ? number(result.metrics.unserved) : "—"}</strong>
            <p
              className={
                result &&
                baseline &&
                result.metrics.unserved < baseline.unserved
                  ? "positive"
                  : ""
              }
            >
              {result && baseline
                ? `${number(baseline.unserved - result.metrics.unserved)} предотвращённых отказов`
                : "Сравнение с исходным сценарием"}
            </p>
          </div>
          <div>
            <span>
              <Truck size={17} />
              Перевезено самокатов
            </span>
            <strong>{result ? number(result.metrics.relocated) : "—"}</strong>
            <p>
              Один сервисный фургон · {applied?.capacity ?? parameters.capacity}{" "}
              мест
            </p>
          </div>
          <div>
            <span>
              <Route size={17} />
              Пробег фургона
            </span>
            <strong>
              {result ? number(result.metrics.distance_km) : "—"}
              <small> км</small>
            </strong>
            <p>По уличной сети города</p>
          </div>
        </section>
        <div className="workspace">
          <section className="map-panel">
            <div className="map-panel-heading">
              <div>
                <h2>Баланс по районам</h2>
                <span>{comparison?.date ?? "—"} · {clock(minute)} · America/Chicago</span>
              </div>
              <button
                className={`layer-button ${showLanduse ? "active" : ""}`}
                onClick={() => setShowLanduse((v) => !v)}
                aria-pressed={showLanduse}
              >
                <Layers3 size={17} />
                <span>Типы районов</span>
              </button>
            </div>
            <div className="method-tabs" aria-label="Стратегия на карте">
              {METHODS.map((id) => (
                <button
                  key={id}
                  className={method === id ? "active" : ""}
                  onClick={() => setMethod(id)}
                  aria-pressed={method === id}
                >
                  {NAMES[id]}
                  {id === "sa" && <span>AI</span>}
                </button>
              ))}
            </div>
            {bootstrap ? (
              <MapView
                bootstrap={bootstrap}
                result={result}
                frame={frame}
                minute={minute}
                selected={selected}
                onSelect={onSelect}
                showLanduse={showLanduse}
              />
            ) : (
              <div className="empty-map">
                <LoaderCircle className="spin" />
                <p>Подключаем карту Миннеаполиса</p>
              </div>
            )}
            <div className="timeline">
              <button
                className="play-button"
                aria-label={
                  playing ? "Остановить воспроизведение" : "Воспроизвести день"
                }
                disabled={!result}
                onClick={() => {
                  if (minute === 900) setMinute(0);
                  setPlaying((v) => !v);
                }}
              >
                {playing ? <Pause size={17} /> : <Play size={17} />}
              </button>
              <div className="timeline-track">
                <div className="time-labels">
                  <span>07:00</span>
                  <span>10:00</span>
                  <span>13:00</span>
                  <span>16:00</span>
                  <span>19:00</span>
                  <span>22:00</span>
                </div>
                <input
                  type="range"
                  aria-label="Время на карте"
                  min="0"
                  max="900"
                  step="5"
                  value={minute}
                  disabled={!result}
                  onChange={(e) => {
                    setMinute(+e.target.value);
                    setPlaying(false);
                  }}
                />
              </div>
              <strong className="current-time" data-testid="current-time">
                {clock(minute)}
              </strong>
            </div>
          </section>
          <aside className="inspector">
            <div className="inspector-tabs">
              <button
                className={tab === "settings" ? "active" : ""}
                onClick={() => setTab("settings")}
              >
                <SlidersHorizontal size={15} />
                Эксперимент
              </button>
              <button
                className={tab === "zone" ? "active" : ""}
                onClick={() => setTab("zone")}
              >
                Район{selectedZone && <span>1</span>}
              </button>
            </div>
            {tab === "zone" ? (
              selectedZone ? (
                <ZoneDetails
                  zone={selectedZone}
                  result={result}
                  frame={frame}
                />
              ) : (
                <div className="choose-zone">
                  <Layers3 size={30} />
                  <h3>Выберите район на карте</h3>
                  <p>Покажем запас, целевое количество и типы территории.</p>
                </div>
              )
            ) : (
              <div className="settings-panel">
                <div className="section-title">
                  <h3>Сервисный фургон</h3>
                  <span>01</span>
                </div>
                <fieldset disabled={busy}>
                  <label className="field-label" htmlFor="capacity">
                    Вместимость<span>{parameters.capacity} самокатов</span>
                  </label>
                  <input
                    id="capacity"
                    aria-label="Вместимость фургона"
                    type="range"
                    min="1"
                    max="50"
                    value={parameters.capacity}
                    onChange={(e) => update("capacity", +e.target.value)}
                  />
                  <label className="field-label" htmlFor="speed">
                    Средняя скорость<span>{parameters.speed_kmh} км/ч</span>
                  </label>
                  <input
                    id="speed"
                    aria-label="Средняя скорость фургона"
                    type="range"
                    min="5"
                    max="40"
                    value={parameters.speed_kmh}
                    onChange={(e) => update("speed_kmh", +e.target.value)}
                  />
                  <div className="fixed-assumption">
                    <Clock3 size={16} />
                    <span>
                      Перепланирование каждые 30 мин.
                      <br />
                      Погрузка: 1 мин. + 15 сек. / самокат
                    </span>
                  </div>
                  <div className="section-title separated">
                    <h3>Начальная расстановка</h3>
                    <ArrowDownToLine size={16} />
                  </div>
                  <label className="field-label" htmlFor="fleet">
                    Доля утреннего запаса
                    <span>{Math.round(parameters.fleet_fraction * 100)}%</span>
                  </label>
                  <input
                    id="fleet"
                    aria-label="Доля начального запаса"
                    type="range"
                    min="10"
                    max="100"
                    value={Math.round(parameters.fleet_fraction * 100)}
                    onChange={(e) =>
                      update("fleet_fraction", +e.target.value / 100)
                    }
                  />
                  <p className="field-help">
                    100% — наблюдаемый запас в 07:00. Меньшая доля задаёт
                    стресс-сценарий при тех же поездках.
                  </p>
                  <div className="section-title separated">
                    <h3>Поиск решения</h3>
                    <Activity size={16} />
                  </div>
                  <label className="field-label" htmlFor="iterations">
                    Итераций annealing<span>{parameters.iterations}</span>
                  </label>
                  <input
                    id="iterations"
                    aria-label="Итераций annealing"
                    type="range"
                    min="20"
                    max="800"
                    step="20"
                    value={parameters.iterations}
                    onChange={(e) => update("iterations", +e.target.value)}
                  />
                  <div className="seed-field">
                    <label htmlFor="seed">Seed</label>
                    <input
                      id="seed"
                      aria-label="Seed"
                      type="number"
                      min="0"
                      max="2147483647"
                      value={parameters.seed}
                      onChange={(e) =>
                        update(
                          "seed",
                          Math.max(
                            0,
                            Math.min(2147483647, Number(e.target.value) || 0),
                          ),
                        )
                      }
                    />
                    <span>Воспроизводимый запуск</span>
                  </div>
                </fieldset>
                <div className="live-ledger">
                  <div>
                    <span>В запасе сейчас</span>
                    <b>
                      {frame
                        ? number(frame.stock.reduce((a, b) => a + b, 0))
                        : "—"}
                    </b>
                  </div>
                  <div>
                    <span>В клиентских поездках</span>
                    <b>{frame ? number(frame.in_transit) : "—"}</b>
                  </div>
                  <div>
                    <span>В фургоне</span>
                    <b>{frame?.truck_load ?? "—"}</b>
                  </div>
                  <p>
                    <Check size={14} />
                    Количество самокатов проверяется на каждом шаге
                  </p>
                </div>
              </div>
            )}
          </aside>
        </div>
        <section className="comparison-panel" aria-label="Сравнение стратегий">
          <div className="comparison-heading">
            <div>
              <p className="eyebrow">Одинаковые входные данные</p>
              <h2>Что изменило перераспределение</h2>
            </div>
            <span>{comparison?.date ?? "—"} · 07:00–22:00</span>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Стратегия</th>
                  <th>Выполнено</th>
                  <th>Отказы</th>
                  <th>Доля обслуживания</th>
                  <th>Перевезено</th>
                  <th>Пробег</th>
                  <th>Расчёт</th>
                </tr>
              </thead>
              <tbody>
                {METHODS.map((id) => {
                  const metrics = comparison?.results[id].metrics;
                  return (
                    <tr
                      key={id}
                      className={method === id ? "selected" : ""}
                      onClick={() => setMethod(id)}
                    >
                      <th>
                        <button onClick={() => setMethod(id)}>
                          <i className={id} />
                          {NAMES[id]}
                        </button>
                      </th>
                      <td>{metrics ? number(metrics.served) : "—"}</td>
                      <td>{metrics ? number(metrics.unserved) : "—"}</td>
                      <td>
                        <div className="service-rate">
                          <b>
                            {metrics
                              ? `${number(metrics.service_rate * 100)}%`
                              : "—"}
                          </b>
                          <span>
                            <i
                              style={{
                                width: `${(metrics?.service_rate || 0) * 100}%`,
                              }}
                            />
                          </span>
                        </div>
                      </td>
                      <td>{metrics ? number(metrics.relocated) : "—"}</td>
                      <td>
                        {metrics ? `${number(metrics.distance_km)} км` : "—"}
                      </td>
                      <td>
                        {metrics ? `${number(metrics.runtime_ms)} мс` : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="comparison-footnote">
            Сравниваем воспроизведение наблюдаемых поездок. Фактический скрытый
            спрос, зарядка и ограничения поворотов в эту модель не входят.
          </p>
        </section>
        <footer>
          <span>Rebalance lab · Introduction to AI 2026</span>
          <button onClick={() => setInfo(true)}>Источники и допущения</button>
        </footer>
      </main>
      {info && (
        <div className="modal-backdrop" onClick={() => setInfo(false)}>
          <section
            className="data-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="modal-title"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              className="close-modal"
              autoFocus
              aria-label="Закрыть сведения о данных"
              onClick={() => setInfo(false)}
            >
              <X size={20} />
            </button>
            <p className="eyebrow">Источники и методология</p>
            <h2 id="modal-title">Где наблюдения, а где модель</h2>
            <p>
              Реальные поездки и утренние снимки доступности Миннеаполиса за
              3–16 июня 2024 года. Обучение и проверка разделены по времени.
            </p>
            <dl>
              <dt>Наблюдения</dt>
              <dd>
                Начальный запас в 07:00, начало и длительность поездок, районы
                отправления и прибытия. Источник: City of Minneapolis, CC0.
              </dd>
              <dt>Прогноз</dt>
              <dd>
                Средние часовые потоки за 3–9 июня отдельно для будней и
                выходных. Целевой запас покрывает ожидаемый двухчасовой
                дисбаланс с резервом.
              </dd>
              <dt>Фургон и алгоритмы</dt>
              <dd>
                Один фургон, моделируемая средняя скорость и время обслуживания.
                Greedy выбирает доступные переносы; simulated annealing улучшает
                порядок допустимых пар по прогнозному дефициту и пробегу.
                Будущие проверочные поездки планировщику недоступны.
              </dd>
              <dt>Границы модели</dt>
              <dd>
                Непривязанные и trail-концы отражены как граничные потоки.
                Внешние прибытия воспроизводятся как наблюдаемые. Скрытый спрос
                и батарея неизвестны. Результаты описывают симуляцию, а не
                эффект реального внедрения.
              </dd>
              <dt>Карта</dt>
              <dd>
                Текущая геометрия улиц и районов. Признаки землепользования —
                2020 год, Metropolitan Council. Версии отличаются от периода
                поездок. Маршруты учитывают B/F/T направления; ограничения
                поворотов и трафик отсутствуют.
              </dd>
            </dl>
            <a
              href="https://www.ci.minneapolis.mn.us/getting-around/scooters/scooter-data/"
              target="_blank"
              rel="noreferrer"
            >
              Открытые данные города
            </a>
            <button className="primary-button" onClick={() => setInfo(false)}>
              Понятно
            </button>
          </section>
        </div>
      )}
    </div>
  );
}

export default App;
