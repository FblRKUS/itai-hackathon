import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CircleHelp, Layers3, LoaderCircle, Pause, Play, Route, SlidersHorizontal, TriangleAlert } from "lucide-react";
import MapView from "./dispatch/MapView";
import { vanStatusLabel } from "./presentation";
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
  if (!response.ok) throw new Error(describeError(data, `Server returned error ${response.status}. Check the parameters and try again.`));
  if (data == null) throw new Error("The server returned an empty response.");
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
      setError({ text: (e as Error).message || "The request failed.", retry: () => void execute(request, kind) });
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
    let previous = performance.now();
    let timer: number;
    const tick = (time: number) => {
      // Elapsed wall time keeps every playback speed independent of refresh rate.
      // Skip hidden-tab time, so returning to the demo does not jump to its end.
      const elapsed = document.hidden ? 0 : time - previous;
      previous = time;
      setMinute((m) => {
        const next = m + elapsed * rate / 1000;
        if (next >= end) {
          setPlaying(false);
          return end;
        }
        return next;
      });
      timer = requestAnimationFrame(tick);
    };
    const resetClock = () => { previous = performance.now(); };
    document.addEventListener("visibilitychange", resetClock);
    timer = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(timer);
      document.removeEventListener("visibilitychange", resetClock);
    };
  }, [playing, rate, end]);

  const frame = result ? nearestFrame(result.frames, minute) : undefined;
  const now = minute;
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
    if (!picked || !frame || !canAddClosure(minute, run?.horizon)) return;
    recompute([...closures, { road_id: picked, minute, duration }]);
    setPicked(null);
  };

  const ticks = Array.from({ length: 6 }, (_, i) => {
    const t = localTime(sh, (end * i) / 5);
    return t.dayOffset ? `+${t.dayOffset} d. ${t.clock}` : t.clock;
  });

  const modeName = applied?.mode === "operations" ? `Operations · ${applied.days} ${applied.days === 1 ? "day" : "days"}` : "Redistribution task";
  const appliedLabel = applied
    ? `${modeName} · ${dateLabel(applied.date)}${applied.mode === "task" ? ` · ${PERIOD_LABEL[applied.period]}` : ""} · ${applied.fleet_size} scooters · ${applied.vehicles} vans · ${applied.speed_kmh} km/h · seed ${applied.seed}/${applied.environment_seed}${applied.battery ? " · batteries" : ""} · return to depot: ${effectiveReturn(applied) ? "yes" : "no"}`
    : "";
  const selectedZone = bootstrap?.zones.find((z) => z.properties.id === zone);
  const stale = dirty && !!run;

  return (
    <div className="app-shell dv-app">
      <header className="app-header">
        <a className="brand" href="/" aria-label="Rebalance home">
          <span className="brand-icon"><Route size={24} /></span>
          <span>rebalance<span className="brand-period">.</span><small>Minneapolis dispatch lab</small></span>
        </a>
        <div className="header-context"><span>Intro to AI</span><b>Synthetic simulation using Minneapolis 2024 data</b></div>
        <button className="quiet-button dv-assume" onClick={() => setInfo(true)}><CircleHelp size={17} /><span>Model assumptions</span></button>
      </header>
      <main>
        <div className="page-heading">
          <div>
            <p className="eyebrow">Redistribution dispatch</p>
            <h1>Vans and road closures</h1>
            <p>Minneapolis · 87 zones · none / greedy / simulated annealing in the same environment</p>
          </div>
        </div>
        {applied && (
          <p className={`dv-applied ${stale ? "stale" : ""}`}>
            <b>{stale ? "Showing the previous result:" : "Applied configuration:"}</b> {appliedLabel}
          </p>
        )}
        {bootError && (
          <div className="error-banner" role="alert">
            <span><TriangleAlert size={14} /> Could not load the map: {bootError}</span>
            <button onClick={loadBootstrap}>Retry</button>
          </div>
        )}
        {error && (
          <div className="error-banner" role="alert">
            <span><TriangleAlert size={14} /> {error.text}</span>
            <button onClick={error.retry}>Retry</button>
          </div>
        )}
        <MetricsStrip mode={run?.mode ?? req.mode} m={result?.metrics} baseline={run?.results.none.metrics} frame={frame} stale={stale} />
        <div className="workspace">
          <section className="map-panel">
            <div className="map-panel-heading">
              <div>
                <h2>Map and van routes</h2>
                <span>{run ? `${stamp(run.date, sh, now)} · America/Chicago · frame ${fmt(frame?.minute, 0)} min` : "—"}</span>
              </div>
              <div className="dv-heading-tools">
                <span className={`dv-traffic l${traffic.level}`} title="Modeled travel-time multiplier (backend): based only on local time, not measured">
                  <i /><i /><i /> {traffic.label} <small>(modeled)</small>
                </span>
                <button className={`layer-button ${landuse ? "active" : ""}`} aria-pressed={landuse} onClick={() => setLanduse((v) => !v)}>
                  <Layers3 size={17} /><span>Zone types</span>
                </button>
              </div>
            </div>
            <div className="method-tabs" role="group" aria-label="Strategy shown on the map">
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
                customerTrips={result?.customer_trips ?? []}
                operations={run?.mode === "operations"}
                frame={frame}
                minute={minute}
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
                <p>{bootError ? "Map unavailable" : "Loading the Minneapolis map"}</p>
              </div>
            )}
            {busy && (
              <div className="dv-busy" role="status">
                <LoaderCircle size={15} className="spin" />
                {busy === "recompute" ? "Recalculating with closure… keeping the current timeline minute" : "Calculating three strategies in the same environment…"}
              </div>
            )}
            {frame && (
              <ul className="dv-vans" aria-label="Vans">
                {frame.trucks.map((t) => (
                  <li key={t.id}>
                    <i style={{ background: TRUCK_COLORS[t.id % TRUCK_COLORS.length] }} />
                    <b>Van {t.id + 1}</b> {vanStatusLabel(t.status)} · {t.load === 0 ? "empty 0" : t.load}/10
                    {t.next_road_id && <small> · currently traversing {t.next_road_id}</small>}
                  </li>
                ))}
              </ul>
            )}
            <div className="timeline">
              <button
                className="play-button"
                aria-label={playing ? "Pause" : "Play"}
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
                  aria-label="Simulation minute"
                  aria-valuetext={`${time.clock}, day ${time.dayOffset + 1}`}
                  min={0}
                  max={end}
                  step={1}
                  value={Math.min(minute, end)}
                  disabled={!result || busy !== null}
                  onChange={(e) => { setMinute(+e.target.value); setPlaying(false); }}
                />
              </div>
              <select className="dv-rate" value={rate} onChange={(e) => setRate(+e.target.value)} aria-label="Playback speed">
                {SPEEDS.map((s) => <option key={s} value={s}>{s} min/s</option>)}
              </select>
              <strong className="current-time" data-testid="current-time">
                {time.dayOffset > 0 ? `+${time.dayOffset}d ` : ""}{time.clock}
              </strong>
            </div>
          </section>
          <aside className="inspector">
            <div className="inspector-tabs" role="tablist">
              <button role="tab" aria-selected={tab === "settings"} className={tab === "settings" ? "active" : ""} onClick={() => setTab("settings")}>
                <SlidersHorizontal size={15} /> Experiment
              </button>
              <button role="tab" aria-selected={tab === "closures"} className={tab === "closures" ? "active" : ""} onClick={() => setTab("closures")}>
                Roads{closures.length > 0 && <span>{closures.length}</span>}
              </button>
              <button role="tab" aria-selected={tab === "zone"} className={tab === "zone" ? "active" : ""} onClick={() => setTab("zone")}>
                Zone{selectedZone && <span>1</span>}
              </button>
            </div>
            {tab === "settings" && (
              <>
                <div className="dv-run">
                  {dirty && <span className="dirty-note" role="status">Parameters changed — apply them to update the results</span>}
                  <button className="primary-button" disabled={!bootstrap || busy !== null} onClick={start} aria-describedby="run-help">
                    {busy === "run" ? <LoaderCircle size={17} className="spin" /> : <SlidersHorizontal size={16} />}
                    <span>{busy === "run" ? "Recalculating…" : run ? "Apply and recalculate" : "Calculate scenario"}</span>
                  </button>
                  <p id="run-help">Calculate all three strategies with the selected parameters. The timeline starts at zero and added closures are removed.</p>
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
                minuteLabel={`${time.clock}${time.dayOffset ? `, +${time.dayOffset} d.` : ""}`}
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
        {!run && !busy && !error && bootstrap && <p className="dv-empty dv-card">No results yet. Click “Calculate scenario” in the Experiment panel.</p>}
        {run && result && bootstrap && (
          <>
            <RouteSheets result={result} bootstrap={bootstrap} startHour={sh} minute={now} mode={run.mode} method={method} />
            <Comparison run={run} method={method} setMethod={setMethod} stale={stale} />
          </>
        )}
        <footer>
          <span>Rebalance lab · Introduction to AI 2026</span>
          <button onClick={() => setInfo(true)}>Sources and assumptions</button>
        </footer>
      </main>
      {info && <AssumptionsModal onClose={() => setInfo(false)} config={run?.config} />}
    </div>
  );
}
