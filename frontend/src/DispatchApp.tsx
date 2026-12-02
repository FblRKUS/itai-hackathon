import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CircleHelp, Layers3, LoaderCircle, Pause, Play, Route, SlidersHorizontal, TriangleAlert } from "lucide-react";
import MapView from "./dispatch/MapView";
import {
  AssumptionsModal,
  ClosurePanel,
  Comparison,
  Controls,
  MetricsStrip,
  NAMES,
  RouteSheets,
  ZonePanel,
  fmt,
} from "./dispatch/Panels";
import {
  DEFAULT_CLOSURE_MINUTES,
  DEFAULT_REQUEST,
  METHODS,
  PERIOD_LABEL,
  TRUCK_COLORS,
  activeClosures,
  canAddClosure,
  closureCandidates,
  effectiveReturn,
  configKey,
  dateLabel,
  describeError,
  lastMinute,
  localTime,
  nearestFrame,
  normalizeRequest,
  roadGeometry,
  stamp,
  startHour,
  trafficLevel,
  validateRun,
} from "./dispatch/lib";
import type { Closure, DispatchBootstrap, DispatchRun, Method, RunRequest } from "./dispatch/types";

// Заглушка данных работает только в `npm run dev` с адресом `?fixture=1`; в production-сборке ветка вырезается.
const USE_FIXTURE = import.meta.env.DEV && new URLSearchParams(window.location.search).has("fixture");

async function api<T>(path: string, body?: unknown): Promise<T> {
  if (import.meta.env.DEV && USE_FIXTURE) {
    const fx = await import("./dispatch/fixture");
    await new Promise((r) => setTimeout(r, 400));
    return (path.endsWith("bootstrap") ? fx.fixtureBootstrap() : fx.fixtureRun(body as RunRequest)) as T;
  }
  const response = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined);
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    /* тело не JSON — ошибка ниже */
  }
  if (!response.ok) throw new Error(describeError(data, `Сервер вернул ошибку ${response.status}. Проверьте параметры и повторите.`));
  if (data == null) throw new Error("Сервер вернул пустой ответ.");
  return data as T;
}

const SPEEDS = [1, 15, 30, 60, 180]; // минут модели в секунду

export default function DispatchApp() {
  const [bootstrap, setBootstrap] = useState<DispatchBootstrap>();
  const [bootError, setBootError] = useState("");
  const [req, setReq] = useState<RunRequest>(DEFAULT_REQUEST);
  const [applied, setApplied] = useState<RunRequest>();
  const [run, setRun] = useState<DispatchRun>();
  const [busy, setBusy] = useState<"run" | "recompute" | null>(null);
  const [error, setError] = useState<{ text: string; retry: () => void } | null>(null);
  const [method, setMethod] = useState<Method>("sa");
  const [minute, setMinute] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(30);
  const [zone, setZone] = useState<number | null>(null);
  const [tab, setTab] = useState<"settings" | "zone" | "closures">("settings");
  const [picked, setPicked] = useState<string | null>(null);
  const [duration, setDuration] = useState(DEFAULT_CLOSURE_MINUTES);
  const [info, setInfo] = useState(false);
  const [landuse, setLanduse] = useState(false);
  const seq = useRef(0);
  const resume = useRef(false);

  const loadBootstrap = useCallback(() => {
    setBootError("");
    api<DispatchBootstrap>("/api/dispatch/bootstrap")
      .then(setBootstrap)
      .catch((e: Error) => setBootError(e.message));
  }, []);
  useEffect(loadBootstrap, [loadBootstrap]);

  const execute = useCallback(async (request: RunRequest, kind: "run" | "recompute") => {
    const id = ++seq.current;
    setBusy(kind);
    setError(null);
    try {
      const next = validateRun(await api<DispatchRun>("/api/dispatch/run", request));
      if (id !== seq.current) return; // пришёл устаревший ответ
      setRun(next);
      setApplied(request);
      setMinute((m) => (kind === "run" ? 0 : Math.min(m, lastMinute(next, "sa"))));
      setPlaying(kind === "recompute" && resume.current);
      if (kind === "run") setPicked(null);
    } catch (e) {
      if (id !== seq.current) return;
      setPlaying(false);
      setError({ text: (e as Error).message || "Не удалось выполнить запрос.", retry: () => void execute(request, kind) });
    } finally {
      if (id === seq.current) setBusy(null);
    }
  }, []);

  const dates = bootstrap?.dates ?? [];
  const start = () => {
    setPlaying(false);
    void execute(normalizeRequest({ ...req, closures: [] }, dates), "run");
  };
  const firstRun = useRef(false);
  useEffect(() => {
    if (bootstrap && !firstRun.current) {
      firstRun.current = true;
      const first = bootstrap.dates.includes(req.date) ? req : { ...req, date: bootstrap.dates[0] };
      setReq(first);
      void execute(normalizeRequest({ ...first, closures: [] }, bootstrap.dates), "run");
    }
  }, [bootstrap, req, execute]);

  const result = run?.results[method];
  const end = lastMinute(run, method);
  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => {
      setMinute((m) => {
        const next = m + rate;
        if (next >= end) {
          setPlaying(false);
          return end;
        }
        return next;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [playing, rate, end]);

  const frame = result ? nearestFrame(result.frames, minute) : undefined;
  const now = frame?.minute ?? minute;
  const sh = run?.start_hour ?? startHour(req.mode, req.period);
  const closures: Closure[] = applied?.closures ?? [];
  const dirty = !!applied && configKey(normalizeRequest(req, dates)) !== configKey(applied);
  const roadGeom = useMemo(() => roadGeometry(bootstrap?.map.roads ?? [], result?.moves ?? []), [bootstrap, result]);
  const candidates = useMemo(() => closureCandidates(frame, result?.moves ?? [], now), [frame, result, now]);
  const activeIds = useMemo(() => new Set(activeClosures(closures, now).map((c) => c.road_id)), [closures, now]);
  const time = localTime(sh, now);
  const traffic = trafficLevel(time.hour);
  const recompute = (next: Closure[]) => {
    if (!applied) return;
    resume.current = playing;
    setPlaying(false);
    void execute({ ...applied, closures: next }, "recompute");
  };
  const addClosure = () => {
    if (!picked || !frame || !canAddClosure(frame.minute, run?.horizon)) return;
    recompute([...closures, { road_id: picked, minute: frame.minute, duration }]);
    setPicked(null);
  };

  const ticks = Array.from({ length: 6 }, (_, i) => {
    const t = localTime(sh, (end * i) / 5);
    return t.dayOffset ? `+${t.dayOffset} д. ${t.clock}` : t.clock;
  });

  const modeName = applied?.mode === "operations" ? `Операции · ${applied.days} дн.` : "Задача на слот";
  const appliedLabel = applied
    ? `${modeName} · ${dateLabel(applied.date)}${applied.mode === "task" ? ` · ${PERIOD_LABEL[applied.period]}` : ""} · ${applied.fleet_size} самокатов · ${applied.vehicles} фургона · ${applied.speed_kmh} км/ч · seed ${applied.seed}/${applied.environment_seed}${applied.battery ? " · батареи" : ""} · возврат в депо: ${effectiveReturn(applied) ? "да" : "нет"}`
    : "";
  const selectedZone = bootstrap?.zones.find((z) => z.properties.id === zone);
  const stale = dirty && !!run;

  return (
    <div className="app-shell dv-app">
      <header className="app-header">
        <a className="brand" href="/" aria-label="Rebalance главная">
          <span className="brand-icon"><Route size={24} /></span>
          <span>rebalance<span className="brand-period">.</span><small>Minneapolis dispatch lab</small></span>
        </a>
        <div className="header-context"><span>Intro to AI</span><b>Синтетическая симуляция на данных Миннеаполиса 2024</b></div>
        <button className="quiet-button dv-assume" onClick={() => setInfo(true)}><CircleHelp size={17} /><span>Допущения модели</span></button>
      </header>
      <main>
        <div className="page-heading">
          <div>
            <p className="eyebrow">Диспетчерская перераспределения</p>
            <h1>Фургоны и перекрытия дорог</h1>
            <p>Миннеаполис · 87 районов · none / greedy / simulated annealing на одной среде</p>
          </div>
        </div>
        {applied && (
          <p className={`dv-applied ${stale ? "stale" : ""}`}>
            <b>{stale ? "Показан прежний расчёт:" : "Применённая конфигурация:"}</b> {appliedLabel}
          </p>
        )}
        {bootError && (
          <div className="error-banner" role="alert">
            <span><TriangleAlert size={14} /> Не удалось загрузить карту: {bootError}</span>
            <button onClick={loadBootstrap}>Повторить</button>
          </div>
        )}
        {error && (
          <div className="error-banner" role="alert">
            <span><TriangleAlert size={14} /> {error.text}</span>
            <button onClick={error.retry}>Повторить</button>
          </div>
        )}
        <MetricsStrip mode={run?.mode ?? req.mode} m={result?.metrics} baseline={run?.results.none.metrics} frame={frame} stale={stale} />
        <div className="workspace">
          <section className="map-panel">
            <div className="map-panel-heading">
              <div>
                <h2>Карта и маршруты фургонов</h2>
                <span>{run ? `${stamp(run.date, sh, now)} · America/Chicago · кадр ${fmt(frame?.minute, 0)} мин` : "—"}</span>
              </div>
              <div className="dv-heading-tools">
                <span className={`dv-traffic l${traffic.level}`} title="Модельный множитель времени проезда (backend): зависит только от местного часа, не измерен">
                  <i /><i /><i /> {traffic.label} <small>(модель)</small>
                </span>
                <button className={`layer-button ${landuse ? "active" : ""}`} aria-pressed={landuse} onClick={() => setLanduse((v) => !v)}>
                  <Layers3 size={17} /><span>Типы районов</span>
                </button>
              </div>
            </div>
            <div className="method-tabs" role="group" aria-label="Стратегия на карте">
              {METHODS.map((id) => (
                <button key={id} className={method === id ? "active" : ""} aria-pressed={method === id} onClick={() => setMethod(id)}>
                  {NAMES[id]}{id === "sa" && <span>AI</span>}
                </button>
              ))}
            </div>
            {bootstrap ? (
              <MapView
                bootstrap={bootstrap}
                moves={result?.moves ?? []}
                frame={frame}
                minute={now}
                selectedZone={zone}
                onSelectZone={(id) => { setZone(id); setTab("zone"); }}
                closures={closures}
                activeRoadIds={activeIds}
                roadGeom={roadGeom}
                pickedRoad={picked}
                onPickRoad={(road) => { setPicked(road); setTab("closures"); }}
                showLanduse={landuse}
                dimmed={busy !== null || stale}
              />
            ) : (
              <div className="empty-map">
                {bootError ? <TriangleAlert /> : <LoaderCircle className="spin" />}
                <p>{bootError ? "Карта недоступна" : "Подключаем карту Миннеаполиса"}</p>
              </div>
            )}
            {busy && (
              <div className="dv-busy" role="status">
                <LoaderCircle size={15} className="spin" />
                {busy === "recompute" ? "Пересчёт с перекрытием… таймлайн остаётся на текущей минуте" : "Считаем три стратегии на одинаковой среде…"}
              </div>
            )}
            {frame && (
              <ul className="dv-vans" aria-label="Фургоны">
                {frame.trucks.map((t) => (
                  <li key={t.id}>
                    <i style={{ background: TRUCK_COLORS[t.id % TRUCK_COLORS.length] }} />
                    <b>Фургон {t.id + 1}</b> {t.status} · {t.load === 0 ? "пусто 0" : t.load}/10
                    {t.next_road_id && <small> · проезжает сейчас {t.next_road_id}</small>}
                  </li>
                ))}
              </ul>
            )}
            <div className="timeline">
              <button
                className="play-button"
                aria-label={playing ? "Пауза" : "Воспроизвести"}
                disabled={!result || busy !== null}
                onClick={() => {
                  if (minute >= end) setMinute(0);
                  setPlaying((v) => !v);
                }}
              >
                {playing ? <Pause size={17} /> : <Play size={17} />}
              </button>
              <div className="timeline-track">
                <div className="time-labels">{ticks.map((t, i) => <span key={i}>{t}</span>)}</div>
                <input
                  type="range"
                  aria-label="Минута модели"
                  aria-valuetext={`${time.clock}, день ${time.dayOffset + 1}`}
                  min={0}
                  max={end}
                  step={1}
                  value={Math.min(minute, end)}
                  disabled={!result || busy !== null}
                  onChange={(e) => { setMinute(+e.target.value); setPlaying(false); }}
                />
              </div>
              <select className="dv-rate" value={rate} onChange={(e) => setRate(+e.target.value)} aria-label="Скорость воспроизведения">
                {SPEEDS.map((s) => <option key={s} value={s}>{s} мин/с</option>)}
              </select>
              <strong className="current-time" data-testid="current-time">
                {time.dayOffset > 0 ? `+${time.dayOffset}д ` : ""}{time.clock}
              </strong>
            </div>
          </section>
          <aside className="inspector">
            <div className="inspector-tabs" role="tablist">
              <button role="tab" aria-selected={tab === "settings"} className={tab === "settings" ? "active" : ""} onClick={() => setTab("settings")}>
                <SlidersHorizontal size={15} /> Эксперимент
              </button>
              <button role="tab" aria-selected={tab === "closures"} className={tab === "closures" ? "active" : ""} onClick={() => setTab("closures")}>
                Дороги{closures.length > 0 && <span>{closures.length}</span>}
              </button>
              <button role="tab" aria-selected={tab === "zone"} className={tab === "zone" ? "active" : ""} onClick={() => setTab("zone")}>
                Район{selectedZone && <span>1</span>}
              </button>
            </div>
            {tab === "settings" && (
              <>
                <div className="dv-run">
                  {dirty && <span className="dirty-note" role="status">Параметры изменены — примените их для обновления результатов</span>}
                  <button className="primary-button" disabled={!bootstrap || busy !== null} onClick={start} aria-describedby="run-help">
                    {busy === "run" ? <LoaderCircle size={17} className="spin" /> : <SlidersHorizontal size={16} />}
                    <span>{busy === "run" ? "Пересчитываем…" : run ? "Применить и пересчитать" : "Рассчитать сценарий"}</span>
                  </button>
                  <p id="run-help">Рассчитать все три стратегии с выбранными параметрами. Таймлайн начнётся с нуля, добавленные перекрытия будут удалены.</p>
                </div>
                <Controls req={req} setReq={setReq} dates={dates} busy={busy !== null} />
              </>
            )}
            {tab === "zone" && <ZonePanel zone={selectedZone} frame={frame} isDepot={zone === bootstrap?.depot} />}
            {tab === "closures" && (
              <ClosurePanel
                candidates={candidates}
                picked={picked}
                setPicked={setPicked}
                duration={duration}
                setDuration={setDuration}
                closures={closures}
                events={result?.events ?? []}
                minuteLabel={`${time.clock}${time.dayOffset ? `, +${time.dayOffset} д.` : ""}`}
                currentMinute={now}
                busy={busy !== null || !result}
                recomputing={busy === "recompute"}
                atHorizon={!canAddClosure(now, run?.horizon)}
                onAdd={addClosure}
                onRemove={(i) => recompute(closures.filter((_, j) => j !== i))}
                onReset={() => recompute([])}
              />
            )}
          </aside>
        </div>
        {!run && !busy && !error && bootstrap && <p className="dv-empty dv-card">Результатов пока нет. Нажмите «Рассчитать сценарий» в панели «Эксперимент».</p>}
        {run && result && bootstrap && (
          <>
            <RouteSheets result={result} bootstrap={bootstrap} startHour={sh} minute={now} mode={run.mode} method={method} />
            <Comparison run={run} method={method} setMethod={setMethod} stale={stale} />
          </>
        )}
        <footer>
          <span>Rebalance lab · Introduction to AI 2026</span>
          <button onClick={() => setInfo(true)}>Источники и допущения</button>
        </footer>
      </main>
      {info && <AssumptionsModal onClose={() => setInfo(false)} config={run?.config} />}
    </div>
  );
}
