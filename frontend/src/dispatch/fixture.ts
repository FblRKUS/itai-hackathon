// ТОЛЬКО РАЗРАБОТКА: синтетический сервер-заглушка по контракту docs/dispatch-contract.md.
// Подключается из DispatchApp лишь при `import.meta.env.DEV` и адресе `?fixture=1`; в production-сборку не попадает.
// Сетка 9×10 «районов» — не Миннеаполис; числа не имеют отношения к реальным результатам.
import type {
  Closure,
  DEvent,
  DFrame,
  DMove,
  DResult,
  DispatchBootstrap,
  DispatchRun,
  Method,
  Position,
  RouteSheet,
  RunRequest,
  Stop,
} from "./types";

const COLS = 9;
const ROWS = 10;
const ZONES = 87;
const STEP: Position = [0.0155, 0.0155];
const ORIGIN: Position = [-93.33, 45.04];
const DEPOT = 40;
const node = (id: number): Position => [
  ORIGIN[0] + (id % COLS) * STEP[0],
  ORIGIN[1] - Math.floor(id / COLS) * STEP[1],
];
const edgeId = (a: number, b: number) => `e${Math.min(a, b)}-${Math.max(a, b)}`;
const neighbors = (id: number) => {
  const c = id % COLS;
  const out: number[] = [];
  if (c > 0) out.push(id - 1);
  if (c < COLS - 1) out.push(id + 1);
  if (id >= COLS) out.push(id - COLS);
  if (id + COLS < COLS * ROWS) out.push(id + COLS);
  return out;
};

function rng(seed: number) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function fixtureBootstrap(): DispatchBootstrap {
  const zones = Array.from({ length: ZONES }, (_, id) => {
    const [x, y] = node(id);
    const [hx, hy] = [STEP[0] / 2, STEP[1] / 2];
    const ring: Position[] = [[x - hx, y + hy], [x + hx, y + hy], [x + hx, y - hy], [x - hx, y - hy], [x - hx, y + hy]];
    return {
      type: "Feature",
      geometry: { type: "Polygon", coordinates: [ring] },
      properties: {
        id,
        name: `Район-образец ${id + 1}`,
        service_point: [x, y] as Position,
        area_based_label: id % 5 === 0 ? "industrial" : "residential",
        residential_share: 0.5,
        office_share: 0.1,
        commercial_share: 0.1,
        industrial_share: 0.1,
        institutional_share: 0.1,
        recreation_share: 0.05,
        mixed_use_share: 0.05,
      },
    };
  });
  const roads: { id: string; path: Position[] }[] = [];
  for (let a = 0; a < COLS * ROWS; a++)
    for (const b of neighbors(a)) if (b > a) roads.push({ id: edgeId(a, b), path: [node(a), node(b)] });
  const [lon0, lat0] = node(0);
  const [lon1, lat1] = node(COLS * ROWS - 1);
  return {
    zones,
    dates: ["2024-06-10", "2024-06-11", "2024-06-12", "2024-06-13", "2024-06-14"],
    depot: DEPOT,
    depot_position: node(DEPOT),
    manifest: { limitations: ["Тестовые данные разработки: сетка 9×10, не Миннеаполис."] },
    map: {
      roads,
      water: [{ type: "Polygon", coordinates: [[[lon0 + 0.02, lat1 + 0.01], [lon1 - 0.02, lat1 + 0.01], [lon1 - 0.02, lat1 - 0.004], [lon0 + 0.02, lat1 - 0.004], [lon0 + 0.02, lat1 + 0.01]]] }],
    },
  };
}

type Seg = { departure: number; arrival: number; path: Position[]; road: string };

/** Кратчайший путь по сетке без закрытых в момент t рёбер (поиск в ширину). */
function bfs(from: number, to: number, blocked: Set<string>): number[] | null {
  const prev = new Map<number, number>([[from, from]]);
  const queue = [from];
  for (let i = 0; i < queue.length; i++) {
    const cur = queue[i];
    if (cur === to) break;
    for (const next of neighbors(cur))
      if (!prev.has(next) && !blocked.has(edgeId(cur, next))) {
        prev.set(next, cur);
        queue.push(next);
      }
  }
  if (!prev.has(to)) return null;
  const path = [to];
  while (path[0] !== from) path.unshift(prev.get(path[0])!);
  return path;
}

const closedAt = (closures: Closure[], t: number) =>
  new Set(closures.filter((c) => c.minute <= t && t < c.minute + c.duration).map((c) => c.road_id));

export function fixtureRun(req: RunRequest, bootstrap = fixtureBootstrap()): DispatchRun {
  const operations = req.mode === "operations";
  const startHour = operations ? 7 : { full_day: 7, morning: 7, daytime: 10, evening: 17, night: 22 }[req.period];
  const horizon = operations ? req.days * 1440 : req.period === "full_day" ? 1440 : req.period === "night" ? 540 : req.period === "daytime" ? 420 : req.period === "evening" ? 300 : 180;
  const results = {} as Record<Method, DResult>;
  for (const method of ["none", "greedy", "sa"] as Method[]) results[method] = simulate(method, req, horizon, startHour);
  void bootstrap;
  return { date: req.date, mode: req.mode, period: req.period, start_hour: startHour, horizon, config: { ...req, capacity: 10 }, results };
}

function simulate(method: Method, req: RunRequest, horizon: number, startHour: number): DResult {
  const operations = req.mode === "operations";
  const rand = rng(req.seed);
  const base = Array.from({ length: ZONES }, () => Math.floor(rand() * 9));
  const targets = Array.from({ length: ZONES }, () => 3 + Math.floor(rand() * 3));
  const zoneOrder = Array.from({ length: ZONES }, (_, i) => i);
  const dist = (a: number, b: number) => Math.abs((a % COLS) - (b % COLS)) + Math.abs(Math.floor(a / COLS) - Math.floor(b / COLS));
  const surplus = zoneOrder.filter((z) => base[z] - targets[z] >= 2 && z !== DEPOT);
  const deficit = zoneOrder.filter((z) => targets[z] - base[z] >= 2 && z !== DEPOT);
  const sortNear = (list: number[]) => (method === "sa" ? [...list].sort((a, b) => dist(a, DEPOT) - dist(b, DEPOT)) : list);
  const events: DEvent[] = [];
  const moves: DMove[] = [];
  const sheets: RouteSheet[] = [];
  const timeline: { minute: number; zone: number; delta: number }[] = [];
  const trucks: { id: number; segs: Seg[]; loads: [number, number][] }[] = [];
  const replanMarks = new Set<string>();
  let replans = 0;

  if (method !== "none") {
    for (const c of req.closures) {
      events.push({ minute: c.minute, kind: "closure", text: `Закрыта дорога ${c.road_id} на ${c.duration} мин.`, road_id: c.road_id });
      events.push({ minute: c.minute + c.duration, kind: "reopen", text: `Дорога ${c.road_id} снова открыта.`, road_id: c.road_id });
    }
    const days = operations ? req.days : 1;
    for (let t = 0; t < req.vehicles; t++) {
      const segs: Seg[] = [];
      const loads: [number, number][] = [[0, 0]];
      const stops: Stop[] = [];
      let distance = 0;
      let delivered = 0;
      let collected = 0;
      let clock = 5 + t * 3;
      for (let day = 0; day < days; day++) {
        clock = day * 1440 + 5 + t * 3;
        const pick = sortNear(surplus)[t % Math.max(1, surplus.length)] ?? DEPOT + 1;
        const drops = sortNear(deficit).slice(t * 2, t * 2 + 2);
        const plan: [number, "pickup" | "dropoff", number][] = [[pick, "pickup", 6], ...drops.map((z): [number, "dropoff", number] => [z, "dropoff", 3])];
        let at = DEPOT;
        let load = 0;
        for (const [zone, action, qty] of plan) {
          const moveSegs: Seg[] = [];
          const origin = at;
          let guard = 0;
          while (at !== zone && guard++ < 200) {
            const ideal = bfs(at, zone, new Set())!;
            const path = bfs(at, zone, closedAt(req.closures, clock)) ?? ideal;
            const next = path[1];
            if (next !== ideal[1]) {
              const key = `${t}:${clock}:${at}`;
              if (!replanMarks.has(key)) {
                replanMarks.add(key);
                replans++;
                events.push({ minute: clock, kind: "replan", text: `Фургон ${t + 1}: перепланирование в узле ${at}, объезд закрытой дороги.`, truck_id: t, road_id: edgeId(at, ideal[1]) });
              }
            }
            const minutes = 4;
            moveSegs.push({ departure: clock, arrival: clock + minutes, path: [node(at), node(next)], road: edgeId(at, next) });
            clock += minutes;
            at = next;
          }
          if (!moveSegs.length) continue;
          const km = moveSegs.length * 1.2;
          distance += km;
          segs.push(...moveSegs);
          load = action === "pickup" ? load + qty : Math.max(0, load - qty);
          loads.push([clock, load]);
          if (action === "pickup") collected += qty;
          else delivered += qty;
          timeline.push({ minute: clock, zone, delta: action === "pickup" ? -qty : qty });
          stops.push({ minute: clock, zone, action, quantity: qty });
          moves.push({
            id: `${t}-${day}-${moves.length}`,
            truck_id: t,
            departure: moveSegs[0].departure,
            arrival: clock,
            completed: true,
            origin,
            destination: zone,
            action,
            quantity: qty,
            distance_km: km,
            path: moveSegs.flatMap((s, i) => (i ? s.path.slice(1) : s.path)),
            roads: moveSegs.map((s) => s.road),
            segments: moveSegs.map(({ departure, arrival, path }) => ({ departure, arrival, path })),
          });
          clock += 3;
        }
      }
      trucks.push({ id: t, segs, loads });
      sheets.push({ truck_id: t, distance_km: distance, vehicle_minutes: clock, delivered, collected, finished_at: clock, stops });
    }
  }

  const frames: DFrame[] = [];
  const finished = Math.max(0, ...sheets.map((s) => s.finished_at ?? 0));
  for (let minute = 0; minute <= horizon; minute += 5) {
    const stock = [...base];
    for (const ev of timeline) if (ev.minute <= minute) stock[ev.zone] += ev.delta;
    const served = Math.floor(minute * 0.9);
    const frameTrucks = trucks.map(({ id, segs, loads }) => {
      const seg = segs.find((s) => minute < s.arrival && minute >= s.departure);
      const lastLoad = [...loads].reverse().find(([m]) => m <= minute)?.[1] ?? 0;
      if (seg) {
        const f = (minute - seg.departure) / (seg.arrival - seg.departure);
        const [a, b] = seg.path;
        return { id, position: [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f] as Position, load: lastLoad, status: "driving", next_road_id: seg.road };
      }
      const past = [...segs].reverse().find((s) => s.arrival <= minute);
      return { id, position: past ? past.path[1] : node(DEPOT), load: lastLoad, status: minute >= (sheets[id]?.finished_at ?? 0) ? "idle" : "service", next_road_id: null };
    });
    frames.push({
      minute,
      stock,
      targets,
      low_battery: base.map((_, z) => (operations && req.battery ? (z * 7 + minute / 5) % 3 | 0 : 0)),
      in_transit: 6 + ((minute / 5) % 7),
      mean_soc: operations && req.battery ? Math.max(0.25, 0.9 - minute / horizon / 2) : undefined,
      served,
      unserved: Math.floor(minute / 40),
      depot: operations && req.battery ? { ready: 8, charging: Math.min(req.charging_places, 12), queued: (minute / 60) | 0 } : undefined,
      trucks: frameTrucks,
      closed_roads: [...closedAt(req.closures, minute)],
    });
  }
  const end = frames[frames.length - 1].stock;
  const remaining = end.reduce((sum, v, z) => sum + Math.max(0, targets[z] - v), 0);
  const distance_km = sheets.reduce((s, x) => s + x.distance_km, 0);
  const completed = method !== "none" && finished > 0 && finished <= horizon;
  const revenue = frames[frames.length - 1].served * 1.4;
  const van_cost = distance_km * 2 * req.van_cost_multiplier;
  const unserved = frames[frames.length - 1].unserved;
  const energyBlocked = operations && req.battery ? Math.min(2, unserved) : 0;
  const maintenanceBlocked = operations && req.battery ? Math.min(1, unserved - energyBlocked) : 0;
  const energyPenalty = (energyBlocked + maintenanceBlocked) * req.refusal_penalty;
  const servicePenalty = unserved * req.refusal_penalty;
  const chargingCost = operations && req.battery ? 30 : 0;
  const returnCost = operations ? 12 * req.return_weight : 0;
  return {
    metrics: {
      requests: frames[frames.length - 1].served + unserved,
      served: frames[frames.length - 1].served,
      unserved,
      service_rate: 0.9,
      empty_blocked: unserved - energyBlocked,
      maintenance_blocked: maintenanceBlocked,
      energy_blocked: energyBlocked,
      relocated: sheets.reduce((s, x) => s + x.delivered, 0),
      collected: sheets.reduce((s, x) => s + x.collected, 0),
      charged: operations && req.battery ? 40 : 0,
      distance_km,
      vehicle_minutes: sheets.reduce((s, x) => s + x.vehicle_minutes, 0),
      runtime_ms: method === "sa" ? 410 : 12,
      constraint_violations: 0,
      remaining_imbalance: remaining,
      completed,
      makespan_minutes: completed ? finished : null,
      replans,
      revenue,
      van_cost,
      charging_cost: chargingCost,
      operating_profit: revenue - van_cost - chargingCost,
      energy_penalty: energyPenalty,
      empty_penalty: servicePenalty - energyPenalty,
      service_penalty: servicePenalty,
      terminal_return_cost: returnCost,
      objective: revenue - van_cost - chargingCost - servicePenalty - returnCost,
      initial_scooters: req.fleet_size,
    },
    frames,
    moves,
    route_sheets: sheets,
    events: events.sort((a, b) => a.minute - b.minute),
  };
}
