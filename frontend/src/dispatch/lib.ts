// Чистая логика диспетчерского интерфейса: без React и без сети, чтобы её можно было тестировать.
import type {
  Closure,
  DFrame,
  DMove,
  DispatchRun,
  Method,
  Mode,
  Period,
  Position,
  RoadFeature,
  RunRequest,
} from "./types";

export const METHODS: Method[] = ["none", "greedy", "sa"];
export const MAX_CLOSURES = 10;
export const DEFAULT_CLOSURE_MINUTES = 120;
export const TRUCK_COLORS = ["var(--van-1)", "var(--van-2)", "var(--van-3)", "var(--van-4)", "var(--van-5)"];

export const PERIOD_START: Record<Period, number> = {
  full_day: 7,
  morning: 7,
  daytime: 10,
  evening: 17,
  night: 22,
};
export const PERIOD_LABEL: Record<Period, string> = {
  full_day: "Full day 07:00–07:00 (+1 day)",
  morning: "Morning 07:00–10:00",
  daytime: "Daytime 10:00–17:00",
  evening: "Evening 17:00–22:00",
  night: "Night 22:00–07:00",
};

// Значения по умолчанию из задания; capacity фиксирована контрактом (ровно 10).
export const DEFAULT_REQUEST: RunRequest = {
  date: "2024-06-10",
  mode: "task",
  period: "daytime",
  fleet_size: 175,
  vehicles: 3,
  capacity: 10,
  speed_kmh: 20,
  days: 1,
  battery: false,
  iterations: 200,
  seed: 42,
  environment_seed: 2026,
  charging_places: 20,
  charge_minutes: 240,
  van_cost_multiplier: 1.5,
  refusal_penalty: 100,
  return_weight: 1.1,
  return_to_depot: null, // не выбрано: как у API (task — выкл., operations — вкл.)
  closures: [],
};

const DAY_MS = 86_400_000;
const utc = (date: string) => Date.parse(`${date}T12:00:00Z`);

/** Сколько подряд идущих будней (1–3) можно взять начиная с date. Выходные не пересекаются. */
export function maxDays(dates: string[], date: string): number {
  const start = dates.indexOf(date);
  if (start < 0) return 1;
  let n = 1;
  while (
    n < 3 &&
    start + n < dates.length &&
    utc(dates[start + n]) - utc(dates[start + n - 1]) === DAY_MS
  )
    n++;
  return n;
}

/** Нормализация запроса под режим: лишние для режима поля приводятся к безопасным значениям. */
export function normalizeRequest(request: RunRequest, dates: string[]): RunRequest {
  const operations = request.mode === "operations";
  return {
    ...request,
    capacity: 10,
    period: operations ? "morning" : request.period,
    days: operations ? Math.min(request.days, maxDays(dates, request.date)) : 1,
    battery: operations ? request.battery : false,
    // Явный выбор сохраняется при смене режима; иначе подставляется умолчание API для режима.
    return_to_depot: effectiveReturn(request),
  };
}

/** Умолчание API: возврат включён в operations и выключен в task. */
export const effectiveReturn = (r: Pick<RunRequest, "mode" | "return_to_depot">): boolean =>
  r.return_to_depot ?? r.mode === "operations";

/** Пользовательский номер фургона (API отсчитывает с нуля). */
export const vanNo = (id: number): number => id + 1;

/** Текст события фургона начинается с его API-номера (с нуля), который равен truck_id; в UI показываем 1..N на любом языке. */
export const humanizeEventText = (text: string, truckId?: number): string =>
  text.replace(/^(\D*)(\d+)/, (all, prefix, n) => (Number(n) === truckId ? `${prefix}${vanNo(truckId)}` : all));

/** Перекрытие добавляется на текущей минуте; backend отклоняет minute >= horizon. */
export const canAddClosure = (minute: number, horizon: number | undefined): boolean =>
  horizon == null || minute < horizon;

export const CANDIDATE_LIMIT = 40;

/** Поиск по ID дороги и фильтр по фургону (truck — API-id, null — все); возвращает видимую часть и общее число совпадений. */
export function filterCandidates(
  list: ClosureCandidate[],
  query: string,
  truck: number | null,
  limit = CANDIDATE_LIMIT,
): { shown: ClosureCandidate[]; total: number } {
  const q = query.trim().toLowerCase();
  const all = list.filter((c) => (truck == null || c.truck_id === truck) && (!q || c.road_id.toLowerCase().includes(q)));
  return { shown: all.slice(0, limit), total: all.length };
}

/** Часть запроса, определяющая эксперимент (без списка перекрытий). */
export function configKey(request: RunRequest): string {
  const { closures: _closures, ...rest } = request;
  return JSON.stringify(rest);
}

export function startHour(mode: Mode, period: Period): number {
  return mode === "operations" ? 7 : PERIOD_START[period];
}

export function dateOffset(date: string, days: number): string {
  return new Date(utc(date) + days * DAY_MS).toISOString().slice(0, 10);
}

export function dateLabel(date: string): string {
  return new Date(utc(date)).toLocaleDateString("en-US", {
    weekday: "short",
    day: "numeric",
    month: "long",
    timeZone: "UTC",
  });
}

/** Местное время America/Chicago (модель) по минуте опыта: сдвиг в днях и «ЧЧ:ММ». */
export function localTime(startHourValue: number, minute: number) {
  const absolute = Math.round(startHourValue * 60 + minute);
  const dayOffset = Math.floor(absolute / 1440);
  const inDay = absolute - dayOffset * 1440;
  const hours = Math.floor(inDay / 60);
  const clock = `${String(hours).padStart(2, "0")}:${String(inDay % 60).padStart(2, "0")}`;
  return { dayOffset, clock, hour: inDay / 60 };
}

export function stamp(date: string, startHourValue: number, minute: number): string {
  const t = localTime(startHourValue, minute);
  return `${dateLabel(dateOffset(date, t.dayOffset))}, ${t.clock}`;
}

/** Последний доступный кадр на текущую минуту: не показываем будущее состояние. */
export function nearestFrame(frames: DFrame[], minute: number): DFrame | undefined {
  if (!frames.length) return undefined;
  let lo = 0;
  let hi = frames.length - 1;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (frames[mid].minute <= minute) lo = mid;
    else hi = mid - 1;
  }
  return frames[lo];
}

export function lastMinute(run: DispatchRun | undefined, method: Method): number {
  const frames = run?.results[method].frames ?? [];
  return frames.length ? frames[frames.length - 1].minute : 0;
}

/** Синтетический индикатор загруженности дорог по местному часу (не данные backend). */
// Совпадает с backend/routing.py traffic_level: 07–10 ×1,7; 17–20 ×1,9; иначе ×1 (множитель умножает чувствительность ребра).
export function trafficLevel(hour: number): { level: 0 | 1 | 2; label: string; factor: number } {
  const h = ((hour % 24) + 24) % 24;
  if (h >= 7 && h < 10) return { level: 1, label: "Morning peak ×1.7", factor: 1.7 };
  if (h >= 17 && h < 20) return { level: 2, label: "Evening peak ×1.9", factor: 1.9 };
  return { level: 0, label: "Off-peak ×1", factor: 1 };
}

/**
 * Одна запись на пару (фургон, дорога): общая дорога остаётся у каждого фургона, который по ней поедет.
 * current — ребро, на котором фургон находится сейчас (backend: truck.next_road_id = занятое ребро);
 * route — участок, в который фургон ещё не въехал.
 */
export type ClosureCandidate = { road_id: string; truck_id: number; kind: "current" | "route" };
export const candidateKey = (c: Pick<ClosureCandidate, "road_id" | "truck_id">) => `${c.truck_id}|${c.road_id}`;

/**
 * Дороги фургонов для перекрытия: сначала ещё не пройденные и не начатые участки по времени
 * (moves[].segments, если выровнены с roads), затем занятое сейчас ребро. Пройденные исключаются.
 */
export function closureCandidates(frame: DFrame | undefined, moves: DMove[], minute: number): ClosureCandidate[] {
  const future = new Map<string, ClosureCandidate>();
  const current = new Map<string, ClosureCandidate>();
  const put = (map: Map<string, ClosureCandidate>, road_id: string, truck_id: number, kind: ClosureCandidate["kind"]) => {
    const c = { road_id, truck_id, kind };
    if (!map.has(candidateKey(c))) map.set(candidateKey(c), c);
  };
  const occupied = new Map<number, string>();
  for (const truck of frame?.trucks ?? []) if (truck.next_road_id) occupied.set(truck.id, truck.next_road_id);
  const ids = new Set([...(frame?.trucks ?? []).map((t) => t.id), ...moves.map((m) => m.truck_id)]);
  for (const id of [...ids].sort((a, b) => a - b)) {
    const upcoming = moves
      .filter((m) => m.truck_id === id && (m.arrival == null || m.arrival > minute))
      .sort((a, b) => a.departure - b.departure);
    for (const move of upcoming) {
      const aligned = !!move.segments && move.segments.length === move.roads.length;
      move.roads.forEach((road, i) => {
        if (aligned) {
          const seg = move.segments![i];
          if (seg.arrival <= minute) return; // пройден
          if (seg.departure <= minute) return put(current, road, id, "current");
        } else if (move.departure <= minute && road === occupied.get(id)) return put(current, road, id, "current");
        put(future, road, id, "route");
      });
    }
    const road = occupied.get(id);
    // Minute snapshots can still name an edge already left at a fractional playback time.
    // Aligned timed segments are authoritative; retain snapshot fallback for older responses.
    const timed = moves.some((m) => m.truck_id === id && m.segments?.length && m.segments.length === m.roads.length);
    if (road && !timed) put(current, road, id, "current");
  }
  // участок, ещё предстоящий в маршруте, важнее: он закрывается до въезда
  return [...future.values(), ...[...current].filter(([k]) => !future.has(k)).map(([, c]) => c)];
}

export function activeClosures(closures: Closure[], minute: number): Closure[] {
  return closures.filter((c) => c.minute <= minute && minute < c.minute + c.duration);
}

export const isRoadFeature = (item: unknown): item is RoadFeature =>
  !!item && typeof item === "object" && "id" in item && "path" in item;

/** Геометрия дорог по ID: из bootstrap.map.roads и из выровненных segments[i] ↔ roads[i]. */
export function roadGeometry(
  roads: unknown[],
  moves: DMove[],
): Map<string, Position[]> {
  const map = new Map<string, Position[]>();
  for (const road of roads) if (isRoadFeature(road)) map.set(String(road.id), road.path);
  for (const move of moves)
    if (move.segments && move.segments.length === move.roads.length)
      move.roads.forEach((road, i) => {
        if (!map.has(road)) map.set(road, move.segments![i].path);
      });
  return map;
}

export type MoveStatus = "done" | "active" | "future";
/** arrival == null: этап не завершён к концу расчёта, значит он не «выполнен» и остаётся активным после выезда. */
export const moveStatus = (move: DMove, minute: number): MoveStatus =>
  move.arrival != null && move.arrival <= minute ? "done" : move.departure <= minute ? "active" : "future";

export function describeError(data: unknown, fallback: string): string {
  const detail = (data as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((d) => {
        const item = d as { loc?: unknown[]; msg?: string };
        return `${(item.loc ?? []).slice(1).join(".")}: ${item.msg ?? "error"}`;
      })
      .join("; ");
  return fallback;
}

/** Проверка обязательных частей ответа. Необязательные поля (depot, mean_soc, …) не требуются. */
export function validateRun(data: unknown): DispatchRun {
  const run = data as DispatchRun;
  if (!run || typeof run !== "object" || !run.results)
    throw new Error("Invalid API response: results is missing.");
  for (const method of METHODS) {
    const r = run.results[method];
    if (!r) throw new Error(`Invalid API response: missing result «${method}».`);
    for (const key of ["frames", "moves", "route_sheets", "events"] as const)
      if (!Array.isArray(r[key]))
        throw new Error(`Invalid API response: ${method}.${key} is not an array.`);
    if (!r.metrics) throw new Error(`Invalid API response: missing ${method}.metrics.`);
    if (!r.frames.length) throw new Error(`The API response contains no frames for «${method}».`);
  }
  return run;
}

/** Отказы из-за энергии: энергия + самокаты, собранные на зарядку, но ещё не заменённые. */
export const energyRefusals = (m: { energy_blocked: number; maintenance_blocked?: number | null }) =>
  m.energy_blocked + (m.maintenance_blocked ?? 0);
