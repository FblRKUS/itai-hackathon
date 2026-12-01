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
export const TRUCK_COLORS = ["#e0702f", "#0f8a8a", "#5a55c8", "#b8368a", "#8c7a1f"];

export const PERIOD_START: Record<Period, number> = {
  morning: 7,
  daytime: 10,
  evening: 17,
  night: 22,
};
export const PERIOD_LABEL: Record<Period, string> = {
  morning: "Утро 07:00–10:00",
  daytime: "День 10:00–17:00",
  evening: "Вечер 17:00–22:00",
  night: "Ночь 22:00–07:00",
};

// Значения по умолчанию из задания; capacity фиксирована контрактом (ровно 10).
export const DEFAULT_REQUEST: RunRequest = {
  date: "2024-06-10",
  mode: "task",
  period: "morning",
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
  return_weight: 1.1,
  return_to_depot: true,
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
  };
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
  return new Date(utc(date)).toLocaleDateString("ru-RU", {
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

/** Ближайший реальный кадр (кадры идут каждые ~5 минут, массив отсортирован). */
export function nearestFrame(frames: DFrame[], minute: number): DFrame | undefined {
  if (!frames.length) return undefined;
  let lo = 0;
  let hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].minute < minute) lo = mid + 1;
    else hi = mid;
  }
  const prev = frames[Math.max(0, lo - 1)];
  return Math.abs(prev.minute - minute) <= Math.abs(frames[lo].minute - minute) ? prev : frames[lo];
}

export function lastMinute(run: DispatchRun | undefined, method: Method): number {
  const frames = run?.results[method].frames ?? [];
  return frames.length ? frames[frames.length - 1].minute : 0;
}

/** Синтетический индикатор загруженности дорог по местному часу (не данные backend). */
// Совпадает с backend/routing.py traffic_level: 07–10 ×1,7; 17–20 ×1,9; иначе ×1 (множитель умножает чувствительность ребра).
export function trafficLevel(hour: number): { level: 0 | 1 | 2; label: string; factor: number } {
  const h = ((hour % 24) + 24) % 24;
  if (h >= 7 && h < 10) return { level: 1, label: "Утренний пик ×1,7", factor: 1.7 };
  if (h >= 17 && h < 20) return { level: 2, label: "Вечерний пик ×1,9", factor: 1.9 };
  return { level: 0, label: "Вне пика ×1", factor: 1 };
}

export type ClosureCandidate = { road_id: string; truck_id: number; kind: "next" | "route" };

/**
 * Дороги, которые ещё предстоит проехать фургонам: ближайшая (frame.trucks[].next_road_id)
 * и остаток маршрута из moves[].roads. Уже пройденные сегменты исключаются, если они заданы.
 */
export function closureCandidates(frame: DFrame | undefined, moves: DMove[], minute: number): ClosureCandidate[] {
  const out: ClosureCandidate[] = [];
  const seen = new Set<string>();
  const add = (road_id: string | null | undefined, truck_id: number, kind: ClosureCandidate["kind"]) => {
    if (!road_id || seen.has(road_id)) return;
    seen.add(road_id);
    out.push({ road_id, truck_id, kind });
  };
  for (const truck of frame?.trucks ?? []) add(truck.next_road_id, truck.id, "next");
  const ids = new Set((frame?.trucks ?? []).map((t) => t.id));
  for (const move of moves) ids.add(move.truck_id);
  for (const id of [...ids].sort((a, b) => a - b)) {
    const upcoming = moves
      .filter((m) => m.truck_id === id && (m.arrival == null || m.arrival > minute))
      .sort((a, b) => a.departure - b.departure);
    for (const move of upcoming) {
      const aligned = move.segments && move.segments.length === move.roads.length;
      move.roads.forEach((road, i) => {
        if (aligned && move.segments![i].arrival <= minute) return;
        add(road, id, "route");
      });
    }
  }
  return out;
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
        return `${(item.loc ?? []).slice(1).join(".")}: ${item.msg ?? "ошибка"}`;
      })
      .join("; ");
  return fallback;
}

/** Проверка обязательных частей ответа. Необязательные поля (depot, mean_soc, …) не требуются. */
export function validateRun(data: unknown): DispatchRun {
  const run = data as DispatchRun;
  if (!run || typeof run !== "object" || !run.results)
    throw new Error("Ответ API не соответствует контракту: нет поля results.");
  for (const method of METHODS) {
    const r = run.results[method];
    if (!r) throw new Error(`Ответ API не соответствует контракту: нет результата «${method}».`);
    for (const key of ["frames", "moves", "route_sheets", "events"] as const)
      if (!Array.isArray(r[key]))
        throw new Error(`Ответ API не соответствует контракту: ${method}.${key} не массив.`);
    if (!r.metrics) throw new Error(`Ответ API не соответствует контракту: нет ${method}.metrics.`);
    if (!r.frames.length) throw new Error(`Ответ API не содержит кадров для «${method}».`);
  }
  return run;
}

/** Отказы из-за энергии: энергия + самокаты, собранные на зарядку, но ещё не заменённые. */
export const energyRefusals = (m: { energy_blocked: number; maintenance_blocked?: number | null }) =>
  m.energy_blocked + (m.maintenance_blocked ?? 0);
