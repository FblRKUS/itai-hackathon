import { describe, expect, it } from "vitest";
import {
  activeClosures,
  configKey,
  closureCandidates,
  describeError,
  localTime,
  moveStatus,
  maxDays,
  nearestFrame,
  normalizeRequest,
  roadGeometry,
  trafficLevel,
  validateRun,
  DEFAULT_REQUEST,
  energyRefusals,
  effectiveReturn,
  canAddClosure,
  filterCandidates,
  humanizeEventText,
  vanNo,
  CANDIDATE_LIMIT,
} from "./lib";
import type { DFrame, DMove } from "./types";

const WEEK = ["2024-06-10", "2024-06-11", "2024-06-12", "2024-06-13", "2024-06-14"];

describe("периоды операций", () => {
  it("3 суток нельзя начать в четверг и пятницу", () => {
    expect(maxDays(WEEK, "2024-06-10")).toBe(3);
    expect(maxDays(WEEK, "2024-06-12")).toBe(3);
    expect(maxDays(WEEK, "2024-06-13")).toBe(2);
    expect(maxDays(WEEK, "2024-06-14")).toBe(1);
  });
  it("режим task сбрасывает сутки и батареи, capacity всегда 10", () => {
    const r = normalizeRequest(
      { ...DEFAULT_REQUEST, mode: "task", days: 3, battery: true, capacity: 20 },
      WEEK,
    );
    expect([r.days, r.battery, r.capacity]).toEqual([1, false, 10]);
  });
  it("operations ограничивает сутки концом недели", () => {
    const r = normalizeRequest(
      { ...DEFAULT_REQUEST, mode: "operations", days: 3, date: "2024-06-13" },
      WEEK,
    );
    expect(r.days).toBe(2);
  });
});

describe("время", () => {
  it("местное время и сдвиг дня", () => {
    expect(localTime(7, 0)).toMatchObject({ dayOffset: 0, clock: "07:00" });
    expect(localTime(22, 150)).toMatchObject({ dayOffset: 1, clock: "00:30" });
    expect(localTime(7, 24 * 60 + 15).dayOffset).toBe(1);
  });
  it("индикатор трафика совпадает с backend traffic_level", () => {
    expect(trafficLevel(7).factor).toBe(1.7);
    expect(trafficLevel(9.9).factor).toBe(1.7);
    expect(trafficLevel(10).factor).toBe(1);
    expect(trafficLevel(16.5).factor).toBe(1);
    expect(trafficLevel(17).factor).toBe(1.9);
    expect(trafficLevel(19.99).factor).toBe(1.9);
    expect(trafficLevel(20).factor).toBe(1);
    expect(trafficLevel(2).factor).toBe(1);
  });
});

const frame = (minute: number): DFrame => ({
  minute,
  stock: [],
  targets: [],
  served: 0,
  unserved: 0,
  trucks: [{ id: 0, position: [0, 0], load: 0, status: "driving", next_road_id: "r2" }],
});

describe("кадры и перекрытия", () => {
  it("nearestFrame берёт последний кадр без просмотра будущего", () => {
    const frames = [0, 5, 10, 15].map(frame);
    expect(nearestFrame(frames, 7)?.minute).toBe(5);
    expect(nearestFrame(frames, 8)?.minute).toBe(5);
    expect(nearestFrame(frames, 10)?.minute).toBe(10);
    expect(nearestFrame([0, 1, 2, 3].map(frame), 1)?.minute).toBe(1);
    expect(nearestFrame([0, 1, 2, 3].map(frame), 1.9)?.minute).toBe(1);
    expect(nearestFrame(frames, 99)?.minute).toBe(15);
    expect(nearestFrame([], 3)).toBeUndefined();
  });
  const move: DMove = {
    id: "m1",
    truck_id: 0,
    departure: 0,
    arrival: 30,
    origin: 1,
    destination: 2,
    action: "dropoff",
    quantity: 3,
    distance_km: 4,
    completed: true,
    path: [],
    roads: ["r1", "r2", "r3"],
    segments: [
      { departure: 0, arrival: 10, path: [[0, 0], [1, 0]] },
      { departure: 10, arrival: 20, path: [[1, 0], [2, 0]] },
      { departure: 20, arrival: 30, path: [[2, 0], [3, 0]] },
    ],
  };
  it("кандидаты: пройденный сегмент исключён, предстоящий первым, занятый сейчас — последним", () => {
    const list = closureCandidates(frame(12), [move], 12);
    expect(list.map((c) => [c.road_id, c.kind])).toEqual([["r3", "route"], ["r2", "current"]]);
    // в момент 25 r1 и r2 пройдены, r3 уже занята: предстоящих нет
    expect(closureCandidates({ ...frame(25), trucks: [{ ...frame(25).trucks[0], next_road_id: "r3" }] }, [move], 25).map((c) => [c.road_id, c.kind])).toEqual([["r3", "current"]]);
  });
  it("общая дорога сохраняется за каждым фургоном; повтор внутри фургона схлопывается", () => {
    const seg = (d: number, a: number) => ({ departure: d, arrival: a, path: [[0, 0], [1, 0]] as [number, number][] });
    const shared = (id: string, truck: number, roads: string[], dep: number): DMove => ({
      ...move, id, truck_id: truck, departure: dep, arrival: dep + 30, roads, segments: roads.map((_, i) => seg(dep + 10 * i, dep + 10 * i + 10)),
    });
    const moves = [shared("a", 0, ["x", "y"], 100), shared("b", 1, ["x", "z", "x"], 100), shared("c", 1, ["x"], 200)];
    const list = closureCandidates(undefined, moves, 0);
    expect(list.map((c) => `${c.truck_id}|${c.road_id}`)).toEqual(["0|x", "0|y", "1|x", "1|z"]);
    expect(filterCandidates(list, "", 1).shown.map((c) => c.road_id)).toEqual(["x", "z"]);
    expect(filterCandidates(list, "x", 0).shown).toHaveLength(1);
    // для карты/закрытия ID по-прежнему уникальны
    expect(new Set(list.map((c) => c.road_id)).size).toBe(3);
  });
  it("занятое сейчас ребро без timed-сегментов тоже помечено current и не дублируется", () => {
    const flat: DMove = { ...move, segments: undefined, departure: 0 };
    const list = closureCandidates(frame(12), [flat], 12);
    expect(list.map((c) => [c.road_id, c.kind])).toEqual([["r1", "route"], ["r3", "route"], ["r2", "current"]]);
  });
  it("весь список общих дорог остаётся стабильным и ограниченным при фильтре", () => {
    const list = Array.from({ length: 60 }, (_, i) => [0, 1].map((t) => ({ road_id: `s${i}`, truck_id: t, kind: "route" as const }))).flat();
    expect(filterCandidates(list, "", 1)).toMatchObject({ total: 60 });
    expect(filterCandidates(list, "", 1).shown).toHaveLength(CANDIDATE_LIMIT);
    expect(filterCandidates(list, "s7", 1).shown.map((c) => c.road_id)).toEqual(["s7"]);
  });
  it("геометрия дорог берётся из выровненных segments", () => {
    expect(roadGeometry([], [move]).get("r3")).toEqual([[2, 0], [3, 0]]);
  });
  it("незавершённый этап (arrival null) не считается выполненным и даёт кандидатов", () => {
    const open: DMove = { ...move, id: "m2", arrival: null, completed: false, departure: 5 };
    expect(moveStatus(open, 100)).toBe("active");
    expect(moveStatus(open, 2)).toBe("future");
    expect(moveStatus(move, 30)).toBe("done");
    expect(moveStatus(move, 12)).toBe("active");
    // пройденный сегмент r1 исключён, непройденные остаются, хотя arrival этапа неизвестен
    expect(closureCandidates(frame(12), [open], 12).map((c) => c.road_id)).toEqual(["r3", "r2"]);
    // без segments все дороги этапа — кандидаты
    expect(closureCandidates(undefined, [{ ...open, segments: undefined }], 100).map((c) => c.road_id)).toEqual(["r1", "r2", "r3"]);
  });
  it("активные перекрытия по текущей минуте", () => {
    const c = [{ road_id: "r2", minute: 10, duration: 120 }];
    expect(activeClosures(c, 5)).toHaveLength(0);
    expect(activeClosures(c, 10)).toHaveLength(1);
    expect(activeClosures(c, 130)).toHaveLength(0);
  });
});

describe("ответы API", () => {
  it("описывает 422 FastAPI", () => {
    expect(describeError({ detail: [{ loc: ["body", "days"], msg: "слишком много" }] }, "x")).toBe(
      "days: слишком много",
    );
    expect(describeError({}, "запасной текст")).toBe("запасной текст");
  });
  it("не скрывает нарушение контракта", () => {
    expect(() => validateRun({})).toThrow(/results/);
    expect(() => validateRun({ results: { none: {}, greedy: {}, sa: {} } })).toThrow(/frames/);
  });
});

describe("метрики operations", () => {
  const ops = {
    metrics: { completed: null, makespan_minutes: null, service_rate: null, requests: 0 },
    frames: [{ minute: 0 }],
    moves: [],
    route_sheets: [],
    events: [],
  };
  it("completed/makespan/service_rate = null — допустимый ответ, не ошибка контракта", () => {
    const run = validateRun({ results: { none: ops, greedy: ops, sa: ops } });
    expect(run.results.sa.metrics.completed).toBeNull();
    expect(run.results.sa.metrics.makespan_minutes).toBeNull();
  });
});

describe("вес возврата", () => {
  it("значение веса не меняется при смене режима и явном выборе возврата", () => {
    for (const mode of ["task", "operations"] as const) {
      const r = normalizeRequest({ ...DEFAULT_REQUEST, mode, return_weight: 0.8, return_to_depot: true }, WEEK);
      expect([r.return_weight, r.return_to_depot]).toEqual([0.8, true]);
    }
  });
});

describe("return_to_depot: умолчание API и явный выбор", () => {
  const norm = (r: Partial<typeof DEFAULT_REQUEST>) => normalizeRequest({ ...DEFAULT_REQUEST, ...r }, WEEK).return_to_depot;
  it("без выбора — как у API: task выкл., operations вкл.", () => {
    expect(DEFAULT_REQUEST.return_to_depot).toBeNull();
    expect(norm({ mode: "task" })).toBe(false);
    expect(norm({ mode: "operations" })).toBe(true);
  });
  it("явный выбор сохраняется при смене режима в обе стороны", () => {
    expect(norm({ mode: "task", return_to_depot: true })).toBe(true);
    expect(norm({ mode: "operations", return_to_depot: true })).toBe(true);
    expect(norm({ mode: "operations", return_to_depot: false })).toBe(false);
    expect(norm({ mode: "task", return_to_depot: false })).toBe(false);
  });
  it("отправляется явным boolean и сериализуется в JSON", () => {
    expect(JSON.parse(JSON.stringify(normalizeRequest(DEFAULT_REQUEST, WEEK))).return_to_depot).toBe(false);
    expect(effectiveReturn({ mode: "operations", return_to_depot: null })).toBe(true);
  });
  it("смена режима меняет нормализованный ключ только если выбор не явный", () => {
    const key = (r: Partial<typeof DEFAULT_REQUEST>) => configKey(normalizeRequest({ ...DEFAULT_REQUEST, ...r }, WEEK));
    // ничего не выбрано: режим меняет и умолчание возврата
    expect(JSON.parse(key({ mode: "operations" })).return_to_depot).toBe(true);
    expect(JSON.parse(key({ mode: "task" })).return_to_depot).toBe(false);
    expect(JSON.parse(key({ mode: "operations", return_to_depot: false })).return_to_depot).toBe(false);
  });
});

describe("границы перекрытия", () => {
  it("нельзя добавить на минуте >= horizon", () => {
    expect(canAddClosure(179, 180)).toBe(true);
    expect(canAddClosure(180, 180)).toBe(false);
    expect(canAddClosure(200, 180)).toBe(false);
    expect(canAddClosure(1000, undefined)).toBe(true);
  });
});

describe("выбор дороги", () => {
  const list = Array.from({ length: 100 }, (_, i) => ({ road_id: `road-${i}`, truck_id: i % 3, kind: i === 0 ? ("current" as const) : ("route" as const) }));
  it("ограничивает длинный список и сообщает общее число", () => {
    const r = filterCandidates(list, "", null);
    expect([r.shown.length, r.total]).toEqual([CANDIDATE_LIMIT, 100]);
  });
  it("поиск по ID без учёта регистра и пробелов", () => {
    expect(filterCandidates(list, "  ROAD-99 ", null).shown.map((c) => c.road_id)).toEqual(["road-99"]);
    expect(filterCandidates(list, "нет такой", null).total).toBe(0);
  });
  it("фильтр по фургону сочетается с поиском", () => {
    const r = filterCandidates(list, "road-1", 1);
    expect(r.shown.every((c) => c.truck_id === 1 && c.road_id.includes("road-1"))).toBe(true);
    expect(filterCandidates(list, "", 2).total).toBe(33);
  });
});

describe("человеческие номера фургонов", () => {
  it("API с нуля, UI с единицы", () => {
    expect(vanNo(0)).toBe(1);
    expect(humanizeEventText("Фургон 0: маршрут пересчитан", 0)).toBe("Фургон 1: маршрут пересчитан");
    expect(humanizeEventText("Фургон 10: путь 3→4 недоступен", 10)).toBe("Фургон 11: путь 3→4 недоступен");
  });
  it("не зависит от языка текста и меняет только номер фургона", () => {
    expect(humanizeEventText("Van 0: route recalculated", 0)).toBe("Van 1: route recalculated");
    expect(humanizeEventText("Van 2: path 2→4 unavailable", 2)).toBe("Van 3: path 2→4 unavailable");
  });
  it("не трогает текст без truck_id или с другим номером", () => {
    expect(humanizeEventText("Дорога r1 закрыта")).toBe("Дорога r1 закрыта");
    expect(humanizeEventText("Самокат s012 заряжен до 100%")).toBe("Самокат s012 заряжен до 100%");
    expect(humanizeEventText("Фургон 1: уже с единицы", 0)).toBe("Фургон 1: уже с единицы");
  });
});

describe("отказы по энергии", () => {
  it("энергетические отказы = energy + maintenance, поле может отсутствовать", () => {
    expect(energyRefusals({ energy_blocked: 4, maintenance_blocked: 3 })).toBe(7);
    expect(energyRefusals({ energy_blocked: 4 })).toBe(4);
    expect(energyRefusals({ energy_blocked: 4, maintenance_blocked: null })).toBe(4);
  });
});
