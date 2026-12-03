import { useEffect, useId, useState } from "react";
import { Ban, Battery, Check, LoaderCircle, RotateCcw, Trash2, Truck, X } from "lucide-react";
import { landUseLabel } from "../presentation";
import {
  DEFAULT_CLOSURE_MINUTES,
  MAX_CLOSURES,
  PERIOD_LABEL,
  TRUCK_COLORS,
  CANDIDATE_LIMIT,
  candidateKey,
  dateLabel,
  effectiveReturn,
  energyRefusals,
  filterCandidates,
  humanizeEventText,
  vanNo,
  localTime,
  maxDays,
  moveStatus,
  type ClosureCandidate,
} from "./lib";
import type {
  Closure,
  DEvent,
  DFrame,
  DMetrics,
  DResult,
  DispatchBootstrap,
  DispatchRun,
  Method,
  Period,
  RunRequest,
  Zone,
} from "./types";

export const NAMES: Record<Method, string> = {
  none: "No redistribution",
  greedy: "Greedy",
  sa: "Simulated annealing",
};
export const fmt = (n: number | undefined | null, digits = 1) =>
  n == null || Number.isNaN(n) ? "—" : new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(n);
const ACTIONS: Record<string, string> = { pickup: "Pick up", dropoff: "Drop off", collect: "Collect", deliver: "Drop off", depot: "To depot", return: "Return to depot", reposition: "Drive to pickup", relocate: "Relocate", deploy: "Deploy from depot" };
const actionLabel = (a: string) => ACTIONS[a] ?? a;

/* ---------- Параметры эксперимента ---------- */

function Range(p: { id: string; label: string; unit?: string; min: number; max: number; step?: number; value: number; onChange: (v: number) => void }) {
  return (
    <>
      <label className="field-label" htmlFor={p.id}>
        {p.label}
        <span>
          {fmt(p.value)} {p.unit}
        </span>
      </label>
      <input id={p.id} type="range" min={p.min} max={p.max} step={p.step ?? 1} value={p.value} onChange={(e) => p.onChange(+e.target.value)} />
    </>
  );
}

function NumberField(p: { id: string; label: string; min: number; max: number; value: number; onChange: (v: number) => void }) {
  return (
    <div className="dv-number">
      <label htmlFor={p.id}>{p.label}</label>
      <input
        id={p.id}
        type="number"
        min={p.min}
        max={p.max}
        value={p.value}
        onChange={(e) => p.onChange(Math.max(p.min, Math.min(p.max, Math.round(Number(e.target.value) || 0))))}
      />
    </div>
  );
}

export function Controls(p: {
  req: RunRequest;
  setReq: (next: RunRequest) => void;
  dates: string[];
  busy: boolean;
}) {
  const { req } = p;
  const set = <K extends keyof RunRequest>(key: K, value: RunRequest[K]) => p.setReq({ ...req, [key]: value });
  const operations = req.mode === "operations";
  const daysAllowed = maxDays(p.dates, req.date);
  return (
    <div className="settings-panel dv-controls">
      <fieldset disabled={p.busy}>
        <legend className="section-title"><h3>Mode</h3></legend>
        <div className="dv-segment" role="group" aria-label="Experiment mode">
          {(["task", "operations"] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={req.mode === m}
              className={req.mode === m ? "active" : ""}
              onClick={() => p.setReq({ ...req, mode: m, days: m === "task" ? 1 : req.days, battery: m === "task" ? false : req.battery })}
            >
              {m === "task" ? "Redistribution task" : "Operations"}
            </button>
          ))}
        </div>
        <p className="field-help dv-help">
          {operations
            ? "Continuous operations for 1–3 weekdays from 07:00; fleet state carries over between days."
            : "Independent redistribution before the next time slot; customer trips and batteries are disabled."}
        </p>

        <div className="dv-pair">
          <div>
            <label className="field-label" htmlFor="dv-date">Start date</label>
            <select
              id="dv-date"
              className="dv-select"
              value={req.date}
              onChange={(e) => p.setReq({ ...req, date: e.target.value, days: Math.min(req.days, maxDays(p.dates, e.target.value)) })}
            >
              {p.dates.map((d) => (
                <option key={d} value={d}>{dateLabel(d)}</option>
              ))}
            </select>
          </div>
          {operations ? (
            <div>
              <label className="field-label" htmlFor="dv-days">Consecutive days</label>
              <select id="dv-days" className="dv-select" value={req.days} onChange={(e) => set("days", +e.target.value)}>
                {Array.from({ length: daysAllowed }, (_, i) => i + 1).map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>
            </div>
          ) : (
            <div>
              <label className="field-label" htmlFor="dv-period">Time slot</label>
              <select id="dv-period" className="dv-select" value={req.period} onChange={(e) => set("period", e.target.value as Period)}>
                {(Object.keys(PERIOD_LABEL) as Period[]).map((k) => (
                  <option key={k} value={k}>{PERIOD_LABEL[k]}</option>
                ))}
              </select>
            </div>
          )}
        </div>
        {operations && daysAllowed < 3 && (
          <p className="field-help dv-help">
            From {dateLabel(req.date)}, up to {daysAllowed} {daysAllowed === 1 ? "day is" : "days are"} available: the period cannot extend beyond Friday.
          </p>
        )}

        <div className="section-title separated"><h3>Fleet and vans</h3><Truck size={16} aria-hidden="true" /></div>
        <Range id="dv-fleet" label="Scooters in fleet" min={150} max={200} value={req.fleet_size} onChange={(v) => set("fleet_size", v)} />
        <div className="dv-pair">
          <div>
            <label className="field-label" htmlFor="dv-vans">Vans</label>
            <select id="dv-vans" className="dv-select" value={req.vehicles} onChange={(e) => set("vehicles", +e.target.value)}>
              {[2, 3, 4, 5].map((n) => (
                <option key={n} value={n}>{n}{n === 3 ? " (default)" : ""}</option>
              ))}
            </select>
          </div>
          <div>
            <span className="field-label">Capacity</span>
            <div className="fixed-assumption dv-fixed">10 scooters (fixed)</div>
          </div>
        </div>
        <Range id="dv-speed" label="Van speed" unit="km/h" min={5} max={40} value={req.speed_kmh} onChange={(v) => set("speed_kmh", v)} />

        <label className="dv-check">
          <input type="checkbox" checked={effectiveReturn(req)} onChange={(e) => set("return_to_depot", e.target.checked)} />
          Prefer returning to depot
        </label>
        <Range id="dv-return" label="Depot return weight" unit="×" min={0} max={3} step={0.1} value={req.return_weight} onChange={(v) => set("return_weight", v)} />
        <p className="field-help dv-help">Weight ≤ 1: returning is no better than stopping, so a van may stay where it is. A weight above 1 is needed for returning to affect the route. This value applies to both modes and is retained when switching modes.</p>
        <p className="field-help dv-help">Soft objective: returning is optional; costs and remaining time are considered. {req.return_to_depot == null ? `Currently using the API default for mode «${operations ? "Operations" : "Redistribution task"}»: ${operations ? "enabled" : "disabled"}.` : "Manually selected value; retained when switching modes."}</p>

        {operations && (
          <>
            <div className="section-title separated"><h3>Batteries and economics</h3><Battery size={16} aria-hidden="true" /></div>
            <label className="dv-check">
              <input type="checkbox" checked={req.battery} onChange={(e) => set("battery", e.target.checked)} />
              Enable batteries and depot
            </label>
            {req.battery && (
              <>
                <Range id="dv-places" label="Depot charging places" min={1} max={40} value={req.charging_places} onChange={(v) => set("charging_places", v)} />
                <Range id="dv-charge" label="Full charge 0→100%" unit="min" min={60} max={480} step={30} value={req.charge_minutes} onChange={(v) => set("charge_minutes", v)} />
              </>
            )}
            <Range id="dv-cost" label="Van cost multiplier" unit="×" min={1} max={3} step={0.1} value={req.van_cost_multiplier} onChange={(v) => set("van_cost_multiplier", v)} />
            <Range id="dv-penalty" label="Penalty per unserved request" unit="model units" min={0} max={1000} step={10} value={req.refusal_penalty} onChange={(v) => set("refusal_penalty", v)} />
            <p className="field-help dv-help">The same penalty applies to unavailable scooters and insufficient charge; each request is penalized once. A higher penalty prioritizes service over transport costs. At 0, the objective is profit.</p>
          </>
        )}

        <div className="section-title separated"><h3>Solution search</h3></div>
        <Range id="dv-iter" label="Annealing iterations" min={20} max={800} step={20} value={req.iterations} onChange={(v) => set("iterations", v)} />
        <div className="dv-pair">
          <NumberField id="dv-seed" label="Algorithm seed" min={0} max={2147483647} value={req.seed} onChange={(v) => set("seed", v)} />
          <NumberField id="dv-envseed" label="Environment seed" min={0} max={2147483647} value={req.environment_seed} onChange={(v) => set("environment_seed", v)} />
        </div>
        <p className="field-help dv-help">One environment seed gives all three strategies identical conditions.</p>
      </fieldset>
    </div>
  );
}

/* ---------- Показатели ---------- */

export function MetricsStrip(p: { mode: "task" | "operations"; m?: DMetrics; baseline?: DMetrics; frame?: DFrame; stale: boolean }) {
  const { m, frame } = p;
  const dash = "—";
  const cards =
    p.mode === "task"
      ? [
          { t: "Task", v: m ? (m.completed == null ? dash : m.completed ? "Complete" : "Incomplete") : dash, s: m ? (m.completed == null ? "completion data unavailable" : m.completed ? "all vans have finished" : "unresolved imbalance remains") : "Run the comparison", warn: m && m.completed === false },
          { t: "Makespan", v: m ? (m.makespan_minutes == null ? "no" : fmt(m.makespan_minutes, 0)) : dash, u: m?.makespan_minutes == null ? "" : "min", s: m?.makespan_minutes == null && m ? "no makespan: task incomplete" : "time when the last van finished", warn: m && m.makespan_minutes == null },
          { t: "Remaining imbalance", v: fmt(m?.remaining_imbalance, 0), u: "scooters", s: p.baseline && m ? `without redistribution: ${fmt(p.baseline.remaining_imbalance, 0)}` : "shortfall after the task" },
          { t: "Total distance of all vans", v: fmt(m?.distance_km), u: "km", s: m ? `per van in route sheets · replans: ${fmt(m.replans, 0)}` : "" },
        ]
      : [
          { t: "Served / requests", v: fmt(m?.served, 0), u: `/ ${fmt(m?.requests, 0)}`, s: m ? `unserved: empty zone ${fmt(m.empty_blocked, 0)}${m.maintenance_blocked != null ? ` (of which awaiting charging ${fmt(m.maintenance_blocked, 0)})` : ""} · due to energy ${fmt(energyRefusals(m), 0)}` : "" },
          { t: "Operating profit", v: fmt(m?.operating_profit, 0), u: "model units", s: m ? `revenue ${fmt(m.revenue, 0)} − vans ${fmt(m.van_cost, 0)} − charging ${fmt(m.charging_cost, 0)}` : "" },
          { t: "Objective and penalties", v: fmt(m?.objective, 0), u: "model units", s: m ? `unserved-request penalty ${fmt(m.service_penalty ?? m.energy_penalty, 0)} · return ${fmt(m.terminal_return_cost, 0)}` : "" },
          {
            t: "SOC and depot (now)",
            v: frame?.mean_soc == null ? dash : `${fmt(frame.mean_soc * 100, 0)}%`,
            u: "mean SOC",
            s: frame?.depot ? `ready ${frame.depot.ready} · charging ${frame.depot.charging} · queued ${frame.depot.queued}` : "batteries disabled or data unavailable",
          },
        ];
  return (
    <section className={`metrics-strip dv-metrics ${p.stale ? "stale" : ""}`} aria-label="Summary metrics for the selected strategy">
      {cards.map((c) => (
        <div key={c.t} className={c.warn ? "warn" : ""}>
          <span>{c.t}</span>
          <strong>
            {c.v}
            {c.u && <small> {c.u}</small>}
          </strong>
          <p>{c.s}</p>
        </div>
      ))}
    </section>
  );
}

/* ---------- Сравнение стратегий ---------- */

export function Comparison(p: { run: DispatchRun; method: Method; setMethod: (m: Method) => void; stale: boolean }) {
  const ops = p.run.mode === "operations";
  return (
    <section className={`comparison-panel dv-compare ${p.stale ? "stale" : ""}`} aria-label="Strategy comparison">
      <div className="comparison-heading">
        <div>
          <p className="eyebrow">One environment, one seed, three strategies</p>
          <h2>Strategy comparison</h2>
        </div>
        <span>{ops ? "Operations: modeled economic units" : "Task: makespan and remaining imbalance"}</span>
      </div>
      <div className="table-scroll">
        <table className="dtable">
          <thead>
            <tr>
              <th>Strategy</th>
              <th>Makespan, min</th>
              <th>Remaining imbalance</th>
              <th>Unserved</th>
              <th>Total distance of all vans, km</th>
              <th>Replans</th>
              {ops && (
                <>
                  <th>Profit</th>
                  <th>Energy-related refusals</th>
                  <th>Penalty for all unserved requests</th>
                  <th>Return</th>
                  <th>Target</th>
                </>
              )}
              <th>Compute time, ms</th>
            </tr>
          </thead>
          <tbody>
            {(["none", "greedy", "sa"] as Method[]).map((id) => {
              const m = p.run.results[id].metrics;
              return (
                <tr key={id} className={p.method === id ? "selected" : ""}>
                  <th scope="row">
                    <button type="button" aria-pressed={p.method === id} onClick={() => p.setMethod(id)}>
                      <i className={id} />
                      {NAMES[id]}
                    </button>
                  </th>
                  <td>{m.makespan_minutes != null ? fmt(m.makespan_minutes, 0) : m.completed == null ? "—" : <span className="dv-bad">incomplete</span>}</td>
                  <td>{fmt(m.remaining_imbalance, 0)}</td>
                  <td>{fmt(m.unserved, 0)}</td>
                  <td>{fmt(m.distance_km)}</td>
                  <td>{fmt(m.replans, 0)}</td>
                  {ops && (
                    <>
                      <td>{fmt(m.operating_profit, 0)}</td>
                      <td>{fmt(energyRefusals(m), 0)}</td>
                      <td>{fmt(m.service_penalty ?? m.energy_penalty, 0)}</td>
                      <td>{fmt(m.terminal_return_cost, 0)}</td>
                      <td>{fmt(m.objective, 0)}</td>
                    </>
                  )}
                  <td>{fmt(m.runtime_ms, 0)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="comparison-footnote">
        Heuristic results are not proven optimal. Runtime and solution quality are measured separately. Energy-related refusals = insufficient charge + scooters already collected for charging but not yet replaced; “empty zone” (no scooter physically available) is counted separately. Economics use synthetic model units and do not replace makespan for the required task.
      </p>
    </section>
  );
}

/* ---------- Маршрутные листы ---------- */

export function RouteSheets(p: { result: DResult; bootstrap: DispatchBootstrap; startHour: number; minute: number; mode: RunRequest['mode']; method: Method }) {
  const ids = [...new Set([...p.result.route_sheets.map((s) => s.truck_id), ...p.result.moves.map((m) => m.truck_id)])].sort((a, b) => a - b);
  const [truck, setTruck] = useState(ids[0] ?? 0);
  const current = ids.includes(truck) ? truck : ids[0];
  const sheet = p.result.route_sheets.find((s) => s.truck_id === current);
  const moves = p.result.moves.filter((m) => m.truck_id === current).sort((a, b) => a.departure - b.departure);
  const zone = (id: number | null) => (id == null ? "intermediate node" : (p.bootstrap.zones[id]?.properties.name ?? `Zone ${id}`));
  const when = (minute: number) => {
    const t = localTime(p.startHour, minute);
    return t.dayOffset ? `+${t.dayOffset} d. ${t.clock}` : t.clock;
  };
  if (!ids.length)
    return (
      <section className="dv-card" aria-label="Route sheets">
        <h2>Route sheets</h2>
        <p className="dv-empty">Vans do not depart under this strategy: there is no redistribution.</p>
      </section>
    );
  return (
    <section className="dv-card" aria-label="Route sheets">
      <div className="dv-card-head">
        <h2>Route sheets</h2>
        <span>stops actually completed; their order is not proven optimal</span>
      </div>
      {p.mode === 'operations' && p.method !== 'none' && p.result.moves.length === 0 && (
        <p className="dv-empty" role="status">
          The planner assigned no trips during this period. In Operations mode, transfers are selected based on expected service,
          all unserved customer requests and costs; vans may stay idle when demand is low or operations are expensive.
          This is a heuristic decision, not proof of optimality. For a task with required target stocks, select “Redistribution task”.
        </p>
      )}
      <div role="tablist" aria-label="Van" className="dv-tabs">
        {ids.map((id) => (
          <button key={id} role="tab" aria-selected={id === current} className={id === current ? "active" : ""} onClick={() => setTruck(id)}>
            <i style={{ background: TRUCK_COLORS[id % TRUCK_COLORS.length] }} />
            Van {vanNo(id)}
          </button>
        ))}
      </div>
      {sheet ? (
        <dl className="dv-summary">
          <div><dt>This van’s distance</dt><dd>{fmt(sheet.distance_km)} km</dd></div>
          <div><dt>Working time</dt><dd>{fmt(sheet.vehicle_minutes, 0)} min</dd></div>
          <div><dt>Delivered</dt><dd>{fmt(sheet.delivered, 0)}</dd></div>
          <div><dt>Collected</dt><dd>{fmt(sheet.collected, 0)}</dd></div>
          <div><dt>Finished</dt><dd>{sheet.finished_at == null ? "incomplete" : when(sheet.finished_at)}</dd></div>
        </dl>
      ) : (
        <p className="dv-empty">The response contains no route sheet for this van.</p>
      )}
      <div className="table-scroll">
        <table className="dtable" aria-label={`Stops for van ${vanNo(current)}`}>
          <thead><tr><th>Time</th><th>Zone</th><th>Operation</th><th>Quantity</th></tr></thead>
          <tbody>
            {(sheet?.stops ?? []).map((s, i) => (
              <tr key={i} className={s.minute > p.minute ? "future" : ""}>
                <td>{when(s.minute)}</td><td>{zone(s.zone)}</td><td>{actionLabel(s.action)}</td><td>{s.quantity}</td>
              </tr>
            ))}
            {!sheet?.stops.length && <tr><td colSpan={4}>No stops</td></tr>}
          </tbody>
        </table>
      </div>
      <h3 className="dv-sub">Assignments and street routes</h3>
      <div className="table-scroll">
        <table className="dtable" aria-label={`Assignments for van ${vanNo(current)}`}>
          <thead><tr><th>Departure → arrival</th><th>Origin → destination</th><th>Action</th><th>km</th><th>Status</th></tr></thead>
          <tbody>
            {moves.map((m) => {
              const status = moveStatus(m, p.minute);
              return (
                <tr key={String(m.id)} className={status === "future" ? "future" : ""}>
                  <td>{when(m.departure)} → {m.arrival == null ? "incomplete" : when(m.arrival)}</td>
                  <td>{zone(m.origin)} → {zone(m.destination)}</td>
                  <td>{actionLabel(m.action)} · {m.quantity}</td>
                  <td>{fmt(m.distance_km)}</td>
                  <td>{status === "done" ? "done" : status === "active" ? (m.completed ? "in transit" : "in transit, incomplete") : "upcoming"}</td>
                </tr>
              );
            })}
            {!moves.length && <tr><td colSpan={5}>No assignments</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/* ---------- Район ---------- */

export function ZonePanel(p: { zone?: Zone; frame?: DFrame; isDepot: boolean }) {
  if (!p.zone)
    return (
      <div className="choose-zone">
        <h3>Select a zone on the map</h3>
        <p>View stock, target, low-charge scooters and the zone’s role.</p>
      </div>
    );
  const id = p.zone.properties.id;
  const f = p.frame;
  return (
    <div className="zone-detail dv-zone">
      <h3>{p.zone.properties.name}</h3>
      <p className="muted">
        Type based on 2020 land use (heuristic): {landUseLabel(p.zone.properties.area_based_label)}
        {p.isDepot && " · location of the modeled depot (synthetic, not real)"}
      </p>
      <dl className="dv-summary">
        <div><dt>Stock</dt><dd>{fmt(f?.stock[id], 0)}</dd></div>
        <div><dt>Target</dt><dd>{fmt(f?.targets[id], 0)}</dd></div>
        <div><dt>Low charge</dt><dd>{f?.low_battery ? fmt(f.low_battery[id], 0) : "no data"}</dd></div>
      </dl>
    </div>
  );
}

/* ---------- Перекрытия ---------- */

export function ClosurePanel(p: {
  candidates: ClosureCandidate[];
  picked: string | null;
  setPicked: (road: string | null) => void;
  duration: number;
  setDuration: (n: number) => void;
  closures: Closure[];
  events: DEvent[];
  minuteLabel: string;
  currentMinute: number;
  busy: boolean;
  recomputing: boolean;
  /** Текущая минута не раньше горизонта: backend отклонит перекрытие. */
  atHorizon: boolean;
  onAdd: () => void;
  onRemove: (index: number) => void;
  onReset: () => void;
}) {
  const full = p.closures.length >= MAX_CLOSURES;
  const selectId = useId();
  const [query, setQuery] = useState("");
  const [truck, setTruck] = useState<number | null>(null);
  const trucks = [...new Set(p.candidates.map((c) => c.truck_id))].sort((a, b) => a - b);
  const { shown, total } = filterCandidates(p.candidates, query, trucks.includes(truck as number) ? truck : null);
  return (
    <section className="dv-card dv-closures" aria-label="Road closures">
      <div className="dv-card-head">
        <h2><Ban size={16} aria-hidden="true" /> Road closures</h2>
        <span>{p.closures.length} of {MAX_CLOSURES}</span>
      </div>
      <p className="field-help dv-help">
        The event is added at the current minute ({p.minuteLabel}) and recalculated with the same seed: the past is preserved and the future changes. This is an on-demand server recalculation, not a real-time event stream.
      </p>
      <label className="field-label" htmlFor={selectId}>Road on van routes<span>{new Set(p.candidates.map((c) => c.road_id)).size} roads ahead</span></label>
      <div className="dv-pair">
        <input id={selectId} type="search" className="dv-select" placeholder="Road ID" value={query} disabled={p.busy || !p.candidates.length} onChange={(e) => setQuery(e.target.value)} />
        <select className="dv-select" aria-label="Filter by van" value={truck ?? ""} disabled={p.busy || !p.candidates.length} onChange={(e) => setTruck(e.target.value === "" ? null : +e.target.value)}>
          <option value="">All vans</option>
          {trucks.map((id) => <option key={id} value={id}>Van {vanNo(id)}</option>)}
        </select>
      </div>
      {p.picked && <p className="field-help dv-help">Selected: <b>{p.picked}</b>{!p.candidates.some((c) => c.road_id === p.picked) && " (from map)"} <button type="button" className="quiet-button" onClick={() => p.setPicked(null)}>Clear</button></p>}
      {p.candidates.length ? (
        <ul className="dv-roads" aria-label="Upcoming roads on van routes">
          {shown.map((c) => (
            <li key={candidateKey(c)}>
              <button type="button" aria-pressed={p.picked === c.road_id} className={p.picked === c.road_id ? "active" : ""} disabled={p.busy} onClick={() => p.setPicked(c.road_id)}>
                Van {vanNo(c.truck_id)} · {c.road_id}{c.kind === "current" ? " · currently traversing" : ""}
              </button>
            </li>
          ))}
          {!shown.length && <li className="muted">No matches — change the search or filter.</li>}
        </ul>
      ) : (
        <p className="field-help dv-help">No upcoming roads. Select a route segment on the map.</p>
      )}
      {p.candidates.some((c) => c.kind === "current") && (
        <p className="field-help dv-help">“Currently traversing” means the edge the van is already on: it may finish traversing it after closure, then replan at the next node. Closing such an edge does not necessarily change the route.</p>
      )}
      {total > shown.length && <p className="field-help dv-help" role="status">Showing {shown.length} of {total}: refine the search to see the rest (up to {CANDIDATE_LIMIT} at a time).</p>}
      <label className="field-label" htmlFor="dv-dur">Duration<span>{p.duration} min</span></label>
      <input id="dv-dur" type="range" min={5} max={240} step={5} value={p.duration} onChange={(e) => p.setDuration(+e.target.value)} />
      <button type="button" className="primary-button dv-wide" disabled={!p.picked || full || p.busy || p.atHorizon} onClick={p.onAdd}>
        {p.recomputing ? <LoaderCircle size={16} className="spin" /> : <Ban size={16} />}
        {p.recomputing ? "Recalculating…" : "Close road now"}
      </button>
      {full && <p className="dv-bad dv-help">Limit reached: 10 events.</p>}
      {p.atHorizon && <p className="dv-bad dv-help" role="status">End of experiment horizon: a closure cannot be added at this minute. Move the timeline back.</p>}
      <div aria-live="polite" className="dv-status">{p.recomputing ? "Deterministic recalculation in progress; the timeline stays at the same minute." : ""}</div>
      {p.closures.length > 0 && (
        <ul className="dv-list" aria-label="Closure events">
          {p.closures.map((c, i) => (
            <li key={`${c.road_id}-${c.minute}-${i}`}>
              <span>
                <b>{c.road_id}</b> · from {fmt(c.minute, 0)} min for {c.duration} min{" "}
                <em>{p.currentMinute < c.minute ? "upcoming" : p.currentMinute < c.minute + c.duration ? "closed" : "open"}</em>
              </span>
              <button type="button" aria-label={`Remove closure ${c.road_id}`} disabled={p.busy} onClick={() => p.onRemove(i)}>
                <Trash2 size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}
      {p.closures.length > 0 && (
        <button type="button" className="quiet-button dv-reset" disabled={p.busy} onClick={p.onReset}>
          <RotateCcw size={14} /> Reset events
        </button>
      )}
      <h3 className="dv-sub">Event log</h3>
      <ol className="dv-log" aria-label="Event log">
        {p.events.map((e, i) => (
          <li key={i} className={`${e.kind} ${e.minute > p.currentMinute ? "future" : ""}`}>
            <time>{fmt(e.minute, 0)} min</time>
            <span>{humanizeEventText(e.text, e.truck_id)}</span>
          </li>
        ))}
        {!p.events.length && <li className="muted">No events yet.</li>}
      </ol>
    </section>
  );
}

/* ---------- Допущения ---------- */

export function AssumptionsModal({ onClose, config }: { onClose: () => void; config?: Record<string, unknown> }) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [onClose]);
  const rows: [string, string][] = [
    ["Scale", "The fleet (150–200, default 175) and demand are scaled from real Minneapolis observations from 2024; these are not actual scooter tracks or operator data."],
    ["Streets and zones", "Current geometry of streets and 87 zones, not a 2024 archive. Land use is from 2020."],
    ["Traffic, depot, energy, prices", "Modeled. The traffic indicator is synthetic and depends only on local time (America/Chicago). There is one modeled depot, not a real depot."],
    ["Battery", "Initial SOC is randomized once at startup (environment seed). A full depot charge releases a scooter at 100% SOC. Nominal range is 50 km with reduced battery health. State carries over between days."],
    ["Economics", "Revenue is 1 + 0.2 per trip minute. Van cost is 2 per km + 0.1 per working minute, multiplied by the cost multiplier (default 1.5). The penalty for any unserved request is configurable from 0 to 1000, default 100: an empty zone and insufficient charge are treated equally, and each refusal is counted once. Soft depot return weight is configurable. All values are in model units."],
    ["Closures", "The event takes effect at the current minute; the planner has no advance knowledge of it. This is a deterministic server recalculation, not a real-time push. A van finishes traversing its current edge, then replans at the next node."],
    ["Optimality", "Greedy and simulated annealing are heuristics. The routes found are not proven optimal."],
  ];
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <section className="data-modal" role="dialog" aria-modal="true" aria-labelledby="dv-modal-title" onClick={(e) => e.stopPropagation()}>
        <button className="close-modal" autoFocus aria-label="Close" onClick={onClose}><X size={20} /></button>
        <p className="eyebrow">Model assumptions</p>
        <h2 id="dv-modal-title">Observations and model assumptions</h2>
        <dl>
          {rows.map(([k, v]) => (
            <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
          ))}
        </dl>
        {config && (
          <details className="dv-config">
            <summary>Configuration returned by the server</summary>
            <pre>{JSON.stringify(config, null, 2)}</pre>
          </details>
        )}
        <button className="primary-button" onClick={onClose}><Check size={15} /> Got it</button>
      </section>
    </div>
  );
}
