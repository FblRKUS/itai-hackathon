import { useEffect, useId, useState } from "react";
import { Ban, Battery, Check, LoaderCircle, RotateCcw, Trash2, Truck, X } from "lucide-react";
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
  none: "Без перераспределения",
  greedy: "Greedy",
  sa: "Simulated annealing",
};
export const fmt = (n: number | undefined | null, digits = 1) =>
  n == null || Number.isNaN(n) ? "—" : new Intl.NumberFormat("ru-RU", { maximumFractionDigits: digits }).format(n);
const ACTIONS: Record<string, string> = { pickup: "Забрать", dropoff: "Выгрузить", collect: "Собрать", deliver: "Выгрузить", depot: "В депо", return: "Вернуться в депо" };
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
        <legend className="section-title"><h3>Режим</h3></legend>
        <div className="dv-segment" role="group" aria-label="Режим эксперимента">
          {(["task", "operations"] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={req.mode === m}
              className={req.mode === m ? "active" : ""}
              onClick={() => p.setReq({ ...req, mode: m, days: m === "task" ? 1 : req.days, battery: m === "task" ? false : req.battery })}
            >
              {m === "task" ? "Задача на слот" : "Операции"}
            </button>
          ))}
        </div>
        <p className="field-help dv-help">
          {operations
            ? "Непрерывная работа 1–3 будних дня с 07:00; состояние парка не сбрасывается между сутками."
            : "Независимое перераспределение до следующего слота; поездки клиентов и батареи отключены."}
        </p>

        <div className="dv-pair">
          <div>
            <label className="field-label" htmlFor="dv-date">Дата начала</label>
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
              <label className="field-label" htmlFor="dv-days">Суток подряд</label>
              <select id="dv-days" className="dv-select" value={req.days} onChange={(e) => set("days", +e.target.value)}>
                {Array.from({ length: daysAllowed }, (_, i) => i + 1).map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>
            </div>
          ) : (
            <div>
              <label className="field-label" htmlFor="dv-period">Слот</label>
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
            От {dateLabel(req.date)} доступно не более {daysAllowed} {daysAllowed === 1 ? "суток" : "суток"}: период не выходит за пятницу.
          </p>
        )}

        <div className="section-title separated"><h3>Парк и фургоны</h3><Truck size={16} aria-hidden="true" /></div>
        <Range id="dv-fleet" label="Самокатов в парке" min={150} max={200} value={req.fleet_size} onChange={(v) => set("fleet_size", v)} />
        <div className="dv-pair">
          <div>
            <label className="field-label" htmlFor="dv-vans">Фургонов</label>
            <select id="dv-vans" className="dv-select" value={req.vehicles} onChange={(e) => set("vehicles", +e.target.value)}>
              {[2, 3, 4, 5].map((n) => (
                <option key={n} value={n}>{n}{n === 3 ? " (базовый)" : ""}</option>
              ))}
            </select>
          </div>
          <div>
            <span className="field-label">Вместимость</span>
            <div className="fixed-assumption dv-fixed">10 самокатов (фиксировано)</div>
          </div>
        </div>
        <Range id="dv-speed" label="Скорость фургона" unit="км/ч" min={5} max={40} value={req.speed_kmh} onChange={(v) => set("speed_kmh", v)} />

        <label className="dv-check">
          <input type="checkbox" checked={effectiveReturn(req)} onChange={(e) => set("return_to_depot", e.target.checked)} />
          Предпочитать возврат в депо
        </label>
        <Range id="dv-return" label="Вес возврата в депо" unit="×" min={0} max={3} step={0.1} value={req.return_weight} onChange={(v) => set("return_weight", v)} />
        <p className="field-help dv-help">Вес ≤ 1: возврат не выгоднее остановки, и фургон может предпочесть остаться на месте; чтобы возврат влиял на маршрут, нужен вес больше 1. Значение общее для обоих режимов и не сбрасывается при смене режима.</p>
        <p className="field-help dv-help">Мягкая цель: возврат не обязателен, учитываем затраты и оставшееся время. {req.return_to_depot == null ? `Сейчас — умолчание API для режима «${operations ? "Операции" : "Задача на слот"}»: ${operations ? "включено" : "выключено"}.` : "Значение выбрано вручную и сохраняется при смене режима."}</p>

        {operations && (
          <>
            <div className="section-title separated"><h3>Батареи и экономика</h3><Battery size={16} aria-hidden="true" /></div>
            <label className="dv-check">
              <input type="checkbox" checked={req.battery} onChange={(e) => set("battery", e.target.checked)} />
              Учитывать батареи и депо
            </label>
            {req.battery && (
              <>
                <Range id="dv-places" label="Зарядных мест в депо" min={1} max={40} value={req.charging_places} onChange={(v) => set("charging_places", v)} />
                <Range id="dv-charge" label="Полная зарядка 0→100%" unit="мин" min={60} max={480} step={30} value={req.charge_minutes} onChange={(v) => set("charge_minutes", v)} />
              </>
            )}
            <Range id="dv-cost" label="Множитель стоимости фургона" unit="×" min={1} max={3} step={0.1} value={req.van_cost_multiplier} onChange={(v) => set("van_cost_multiplier", v)} />
            <Range id="dv-penalty" label="Штраф за необслуженную заявку" unit="мод. ед." min={0} max={1000} step={10} value={req.refusal_penalty} onChange={(v) => set("refusal_penalty", v)} />
            <p className="field-help dv-help">Одинаково за отсутствие самоката и нехватку заряда; одна заявка штрафуется один раз. Больше штраф — важнее обслуживание относительно затрат на перевозку. При 0 остаётся цель прибыли.</p>
          </>
        )}

        <div className="section-title separated"><h3>Поиск решения</h3></div>
        <Range id="dv-iter" label="Итераций annealing" min={20} max={800} step={20} value={req.iterations} onChange={(v) => set("iterations", v)} />
        <div className="dv-pair">
          <NumberField id="dv-seed" label="Seed алгоритма" min={0} max={2147483647} value={req.seed} onChange={(v) => set("seed", v)} />
          <NumberField id="dv-envseed" label="Seed среды" min={0} max={2147483647} value={req.environment_seed} onChange={(v) => set("environment_seed", v)} />
        </div>
        <p className="field-help dv-help">Один seed среды — одинаковые условия для всех трёх стратегий.</p>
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
          { t: "Задача", v: m ? (m.completed == null ? dash : m.completed ? "Завершена" : "Не завершена") : dash, s: m ? (m.completed == null ? "нет данных о завершении" : m.completed ? "все фургоны закончили работу" : "остался незавершённый дисбаланс") : "Запустите сравнение", warn: m && m.completed === false },
          { t: "Makespan", v: m ? (m.makespan_minutes == null ? "нет" : fmt(m.makespan_minutes, 0)) : dash, u: m?.makespan_minutes == null ? "" : "мин", s: m?.makespan_minutes == null && m ? "нет makespan: задача не завершена" : "время, когда последний фургон закончил работу", warn: m && m.makespan_minutes == null },
          { t: "Остаток дисбаланса", v: fmt(m?.remaining_imbalance, 0), u: "сам.", s: p.baseline && m ? `без перераспределения: ${fmt(p.baseline.remaining_imbalance, 0)}` : "ниже цели после задания" },
          { t: "Суммарный пробег всех фургонов", v: fmt(m?.distance_km), u: "км", s: m ? `по фургонам — в маршрутных листах · перепланирований: ${fmt(m.replans, 0)}` : "" },
        ]
      : [
          { t: "Обслужено / запросов", v: fmt(m?.served, 0), u: `/ ${fmt(m?.requests, 0)}`, s: m ? `отказов: район пуст ${fmt(m.empty_blocked, 0)}${m.maintenance_blocked != null ? ` (из них ждут зарядки ${fmt(m.maintenance_blocked, 0)})` : ""} · по энергии ${fmt(energyRefusals(m), 0)}` : "" },
          { t: "Операционная прибыль", v: fmt(m?.operating_profit, 0), u: "мод. ед.", s: m ? `выручка ${fmt(m.revenue, 0)} − фургоны ${fmt(m.van_cost, 0)} − зарядка ${fmt(m.charging_cost, 0)}` : "" },
          { t: "Цель и штрафы", v: fmt(m?.objective, 0), u: "мод. ед.", s: m ? `штраф отказов ${fmt(m.service_penalty ?? m.energy_penalty, 0)} · возврат ${fmt(m.terminal_return_cost, 0)}` : "" },
          {
            t: "SOC и депо (сейчас)",
            v: frame?.mean_soc == null ? dash : `${fmt(frame.mean_soc * 100, 0)}%`,
            u: "средний SOC",
            s: frame?.depot ? `готово ${frame.depot.ready} · заряжается ${frame.depot.charging} · очередь ${frame.depot.queued}` : "батареи отключены или нет данных",
          },
        ];
  return (
    <section className={`metrics-strip dv-metrics ${p.stale ? "stale" : ""}`} aria-label="Итоговые показатели выбранной стратегии">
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
    <section className={`comparison-panel dv-compare ${p.stale ? "stale" : ""}`} aria-label="Сравнение стратегий">
      <div className="comparison-heading">
        <div>
          <p className="eyebrow">Одна среда, один seed, три стратегии</p>
          <h2>Сравнение стратегий</h2>
        </div>
        <span>{ops ? "Операции: модельные экономические единицы" : "Задача: makespan и остаток дисбаланса"}</span>
      </div>
      <div className="table-scroll">
        <table className="dtable">
          <thead>
            <tr>
              <th>Стратегия</th>
              <th>Makespan, мин</th>
              <th>Остаток дисбаланса</th>
              <th>Не обслужено</th>
              <th>Суммарный пробег всех фургонов, км</th>
              <th>Перепл.</th>
              {ops && (
                <>
                  <th>Прибыль</th>
                  <th>Отказы по энергии</th>
                  <th>Штраф всех отказов</th>
                  <th>Возврат</th>
                  <th>Цель</th>
                </>
              )}
              <th>Расчёт, мс</th>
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
                  <td>{m.makespan_minutes != null ? fmt(m.makespan_minutes, 0) : m.completed == null ? "—" : <span className="dv-bad">не завершено</span>}</td>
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
        Результат эвристик не доказан как оптимальный. Время расчёта и качество решения меряются отдельно. Отказы по энергии = нехватка заряда + самокаты, уже собранные на зарядку, но ещё не заменённые; «район пуст» (физически нет самоката) считается отдельно. Экономика — синтетические единицы модели и не заменяет makespan обязательной задачи.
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
  const zone = (id: number | null) => (id == null ? "промежуточный узел" : (p.bootstrap.zones[id]?.properties.name ?? `Район ${id}`));
  const when = (minute: number) => {
    const t = localTime(p.startHour, minute);
    return t.dayOffset ? `+${t.dayOffset} д. ${t.clock}` : t.clock;
  };
  if (!ids.length)
    return (
      <section className="dv-card" aria-label="Маршрутные листы">
        <h2>Маршрутные листы</h2>
        <p className="dv-empty">В этой стратегии фургоны не выезжают: перераспределения нет.</p>
      </section>
    );
  return (
    <section className="dv-card" aria-label="Маршрутные листы">
      <div className="dv-card-head">
        <h2>Маршрутные листы</h2>
        <span>фактически выполненные остановки; не доказано, что порядок оптимален</span>
      </div>
      {p.mode === 'operations' && p.method !== 'none' && p.result.moves.length === 0 && (
        <p className="dv-empty" role="status">
          Планировщик не назначил поездок за этот период. В режиме «Операции» перевозки выбираются по ожидаемому обслуживанию,
          всем клиентским отказам и затратам; при слабом спросе или дорогой работе простой возможен.
          Это решение эвристики, а не доказательство оптимальности. Для задачи с обязательными целевыми запасами выберите «Задача на слот».
        </p>
      )}
      <div role="tablist" aria-label="Фургон" className="dv-tabs">
        {ids.map((id) => (
          <button key={id} role="tab" aria-selected={id === current} className={id === current ? "active" : ""} onClick={() => setTruck(id)}>
            <i style={{ background: TRUCK_COLORS[id % TRUCK_COLORS.length] }} />
            Фургон {vanNo(id)}
          </button>
        ))}
      </div>
      {sheet ? (
        <dl className="dv-summary">
          <div><dt>Пробег этого фургона</dt><dd>{fmt(sheet.distance_km)} км</dd></div>
          <div><dt>Время работы</dt><dd>{fmt(sheet.vehicle_minutes, 0)} мин</dd></div>
          <div><dt>Выгружено</dt><dd>{fmt(sheet.delivered, 0)}</dd></div>
          <div><dt>Забрано</dt><dd>{fmt(sheet.collected, 0)}</dd></div>
          <div><dt>Завершил</dt><dd>{sheet.finished_at == null ? "не завершил" : when(sheet.finished_at)}</dd></div>
        </dl>
      ) : (
        <p className="dv-empty">Для этого фургона нет маршрутного листа в ответе.</p>
      )}
      <div className="table-scroll">
        <table className="dtable" aria-label={`Остановки фургона ${vanNo(current)}`}>
          <thead><tr><th>Время</th><th>Район</th><th>Операция</th><th>Кол-во</th></tr></thead>
          <tbody>
            {(sheet?.stops ?? []).map((s, i) => (
              <tr key={i} className={s.minute > p.minute ? "future" : ""}>
                <td>{when(s.minute)}</td><td>{zone(s.zone)}</td><td>{actionLabel(s.action)}</td><td>{s.quantity}</td>
              </tr>
            ))}
            {!sheet?.stops.length && <tr><td colSpan={4}>Остановок нет</td></tr>}
          </tbody>
        </table>
      </div>
      <h3 className="dv-sub">Назначения и путь по улицам</h3>
      <div className="table-scroll">
        <table className="dtable" aria-label={`Назначения фургона ${vanNo(current)}`}>
          <thead><tr><th>Выезд → приезд</th><th>Откуда → куда</th><th>Действие</th><th>Км</th><th>Статус</th></tr></thead>
          <tbody>
            {moves.map((m) => {
              const status = moveStatus(m, p.minute);
              return (
                <tr key={String(m.id)} className={status === "future" ? "future" : ""}>
                  <td>{when(m.departure)} → {m.arrival == null ? "не завершён" : when(m.arrival)}</td>
                  <td>{zone(m.origin)} → {zone(m.destination)}</td>
                  <td>{actionLabel(m.action)} · {m.quantity}</td>
                  <td>{fmt(m.distance_km)}</td>
                  <td>{status === "done" ? "выполнено" : status === "active" ? (m.completed ? "в пути" : "в пути, не завершён") : "впереди"}</td>
                </tr>
              );
            })}
            {!moves.length && <tr><td colSpan={5}>Назначений нет</td></tr>}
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
        <h3>Выберите район на карте</h3>
        <p>Покажем запас, цель, самокаты с низким зарядом и роль района.</p>
      </div>
    );
  const id = p.zone.properties.id;
  const f = p.frame;
  return (
    <div className="zone-detail dv-zone">
      <h3>{p.zone.properties.name}</h3>
      <p className="muted">
        Тип по землепользованию 2020 (эвристика): {p.zone.properties.area_based_label}
        {p.isDepot && " · здесь расположено модельное депо (синтетическое, не реальное)"}
      </p>
      <dl className="dv-summary">
        <div><dt>Запас</dt><dd>{fmt(f?.stock[id], 0)}</dd></div>
        <div><dt>Цель</dt><dd>{fmt(f?.targets[id], 0)}</dd></div>
        <div><dt>Низкий заряд</dt><dd>{f?.low_battery ? fmt(f.low_battery[id], 0) : "нет данных"}</dd></div>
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
    <section className="dv-card dv-closures" aria-label="Перекрытие дорог">
      <div className="dv-card-head">
        <h2><Ban size={16} aria-hidden="true" /> Перекрытие дорог</h2>
        <span>{p.closures.length} из {MAX_CLOSURES}</span>
      </div>
      <p className="field-help dv-help">
        Событие добавляется на текущую минуту ({p.minuteLabel}) и пересчитывается тем же seed: прошлое остаётся, меняется будущее. Это перерасчёт на сервере по запросу, а не поток событий в реальном времени.
      </p>
      <label className="field-label" htmlFor={selectId}>Дорога на пути фургонов<span>{new Set(p.candidates.map((c) => c.road_id)).size} дорог впереди</span></label>
      <div className="dv-pair">
        <input id={selectId} type="search" className="dv-select" placeholder="ID дороги" value={query} disabled={p.busy || !p.candidates.length} onChange={(e) => setQuery(e.target.value)} />
        <select className="dv-select" aria-label="Фильтр по фургону" value={truck ?? ""} disabled={p.busy || !p.candidates.length} onChange={(e) => setTruck(e.target.value === "" ? null : +e.target.value)}>
          <option value="">Все фургоны</option>
          {trucks.map((id) => <option key={id} value={id}>Фургон {vanNo(id)}</option>)}
        </select>
      </div>
      {p.picked && <p className="field-help dv-help">Выбрана: <b>{p.picked}</b>{!p.candidates.some((c) => c.road_id === p.picked) && " (с карты)"} <button type="button" className="quiet-button" onClick={() => p.setPicked(null)}>Снять</button></p>}
      {p.candidates.length ? (
        <ul className="dv-roads" aria-label="Предстоящие дороги фургонов">
          {shown.map((c) => (
            <li key={candidateKey(c)}>
              <button type="button" aria-pressed={p.picked === c.road_id} className={p.picked === c.road_id ? "active" : ""} disabled={p.busy} onClick={() => p.setPicked(c.road_id)}>
                Фургон {vanNo(c.truck_id)} · {c.road_id}{c.kind === "current" ? " · проезжает сейчас" : ""}
              </button>
            </li>
          ))}
          {!shown.length && <li className="muted">Ничего не найдено — измените поиск или фильтр.</li>}
        </ul>
      ) : (
        <p className="field-help dv-help">Нет предстоящих дорог. Выберите сегмент маршрута на карте.</p>
      )}
      {p.candidates.some((c) => c.kind === "current") && (
        <p className="field-help dv-help">«Проезжает сейчас» — ребро, на котором фургон уже находится: он может закончить его после закрытия, а перепланирование начнётся в следующем узле. Закрытие такого ребра не обязательно меняет маршрут.</p>
      )}
      {total > shown.length && <p className="field-help dv-help" role="status">Показано {shown.length} из {total}: уточните поиск, чтобы увидеть остальные (до {CANDIDATE_LIMIT} за раз).</p>}
      <label className="field-label" htmlFor="dv-dur">Длительность<span>{p.duration} мин</span></label>
      <input id="dv-dur" type="range" min={5} max={240} step={5} value={p.duration} onChange={(e) => p.setDuration(+e.target.value)} />
      <button type="button" className="primary-button dv-wide" disabled={!p.picked || full || p.busy || p.atHorizon} onClick={p.onAdd}>
        {p.recomputing ? <LoaderCircle size={16} className="spin" /> : <Ban size={16} />}
        {p.recomputing ? "Пересчитываем…" : "Закрыть дорогу сейчас"}
      </button>
      {full && <p className="dv-bad dv-help">Достигнут лимит: 10 событий.</p>}
      {p.atHorizon && <p className="dv-bad dv-help" role="status">Конец горизонта опыта: перекрытие на этой минуте добавить нельзя. Сдвиньте таймлайн раньше.</p>}
      <div aria-live="polite" className="dv-status">{p.recomputing ? "Идёт детерминированный пересчёт; таймлайн остаётся на той же минуте." : ""}</div>
      {p.closures.length > 0 && (
        <ul className="dv-list" aria-label="Активные перекрытия">
          {p.closures.map((c, i) => (
            <li key={`${c.road_id}-${c.minute}-${i}`}>
              <span>
                <b>{c.road_id}</b> · с {fmt(c.minute, 0)}-й мин на {c.duration} мин{" "}
                <em>{p.currentMinute < c.minute ? "ещё не наступило" : p.currentMinute < c.minute + c.duration ? "закрыта" : "открыта"}</em>
              </span>
              <button type="button" aria-label={`Убрать перекрытие ${c.road_id}`} disabled={p.busy} onClick={() => p.onRemove(i)}>
                <Trash2 size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}
      {p.closures.length > 0 && (
        <button type="button" className="quiet-button dv-reset" disabled={p.busy} onClick={p.onReset}>
          <RotateCcw size={14} /> Сбросить события
        </button>
      )}
      <h3 className="dv-sub">Журнал событий</h3>
      <ol className="dv-log" aria-label="Журнал событий">
        {p.events.map((e, i) => (
          <li key={i} className={`${e.kind} ${e.minute > p.currentMinute ? "future" : ""}`}>
            <time>{fmt(e.minute, 0)} мин</time>
            <span>{humanizeEventText(e.text, e.truck_id)}</span>
          </li>
        ))}
        {!p.events.length && <li className="muted">Событий пока нет.</li>}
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
    ["Масштаб", "Парк (150–200, по умолчанию 175) и спрос масштабированы с реальных наблюдений Миннеаполиса за 2024 год; это не трек реальных самокатов и не данные оператора."],
    ["Улицы и районы", "Текущая геометрия улиц и 87 районов, а не архив 2024 года. Землепользование — 2020 год."],
    ["Трафик, депо, энергия, цены", "Смоделированы. Индикатор трафика на экране зависит только от местного часа (America/Chicago) и синтетический. Депо одно и модельное, не реальное."],
    ["Батарея", "Начальный SOC случайный, один раз при старте (seed среды). Полная зарядка в депо выпускает самокат с SOC 100%. Номинал 50 км со сниженным здоровьем. Между сутками состояние не сбрасывается."],
    ["Экономика", "Выручка 1 + 0,2 за минуту поездки. Фургон 2 за км + 0,1 за минуту работы, умноженные на множитель (по умолчанию 1,5). Штраф за любую необслуженную заявку настраивается от 0 до 1000, по умолчанию 100: пустой район и нехватка заряда равнозначны, один отказ считается один раз. Мягкий вес возврата в депо задаётся параметром. Всё в модельных единицах."],
    ["Перекрытия", "Событие применяется на текущей минуте; планировщик не знает о нём заранее. Это детерминированный перерасчёт на сервере, а не push в реальном времени. Ребро, которое фургон уже проезжает, он заканчивает; перепланирование происходит в следующем узле."],
    ["Оптимальность", "Greedy и simulated annealing — эвристики. Найденные маршруты не доказаны оптимальными."],
  ];
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <section className="data-modal" role="dialog" aria-modal="true" aria-labelledby="dv-modal-title" onClick={(e) => e.stopPropagation()}>
        <button className="close-modal" autoFocus aria-label="Закрыть" onClick={onClose}><X size={20} /></button>
        <p className="eyebrow">Допущения модели</p>
        <h2 id="dv-modal-title">Что здесь наблюдение, а что модель</h2>
        <dl>
          {rows.map(([k, v]) => (
            <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
          ))}
        </dl>
        {config && (
          <details className="dv-config">
            <summary>Конфигурация, присланная сервером</summary>
            <pre>{JSON.stringify(config, null, 2)}</pre>
          </details>
        )}
        <button className="primary-button" onClick={onClose}><Check size={15} /> Понятно</button>
      </section>
    </div>
  );
}
