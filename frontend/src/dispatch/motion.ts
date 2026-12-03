import type { DMove, Position, Segment } from "./types";

export const project = ([lon, lat]: Position): Position => [(lon + 93.34) * 79000, (45.08 - lat) * 111000];

/** Match backend interpolation along a timed edge, including its interior vertices. */
export function pathPose(path: Position[], fraction: number) {
  const lengths = path.slice(1).map((b, i) => Math.hypot(b[0] - path[i][0], (b[1] - path[i][1]) * 1.4));
  let remaining = lengths.reduce((a, b) => a + b, 0) * Math.max(0, Math.min(1, fraction));
  for (let i = 0; i < lengths.length; i++) {
    const length = lengths[i];
    if (!length) continue;
    if (remaining <= length || i === lengths.length - 1) {
      const a = project(path[i]);
      const b = project(path[i + 1]);
      const k = Math.min(1, remaining / length);
      return { position: [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k] as Position,
        angle: Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI };
    }
    remaining -= length;
  }
  return { position: project(path.at(-1) ?? [0, 0]), angle: 0 };
}

type RoadSegment = Segment & { roadId?: string };

export function vanSegments(moves: DMove[]) {
  const byVan = new Map<number, RoadSegment[]>();
  for (const move of moves) {
    const segments = byVan.get(move.truck_id) ?? [];
    segments.push(...(move.segments ?? []).map((seg, i) => ({ ...seg,
      roadId: move.segments?.length === move.roads.length ? move.roads[i] : undefined })));
    byVan.set(move.truck_id, segments);
  }
  for (const segments of byVan.values()) segments.sort((a, b) => a.departure - b.departure);
  return byVan;
}

/** Before departure use the snapshot; between edges hold at the last reached node. */
export function vanPose(segments: RoadSegment[], minute: number, fallback: Position) {
  let lo = 0;
  let hi = segments.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (segments[mid].departure <= minute) lo = mid + 1;
    else hi = mid;
  }
  const seg = segments[lo - 1];
  const current = seg && minute < seg.arrival ? seg : undefined;
  const pose = seg?.path.length
    ? pathPose(seg.path, seg.arrival > seg.departure ? (minute - seg.departure) / (seg.arrival - seg.departure) : 1)
    : { position: project(fallback), angle: 0 };
  return { ...pose, currentRoad: current?.roadId, currentPath: current?.path };
}

/** Schematic OD arc in map units. A local ride is a loop, never a claimed street route. */
export function rideCurve(a: Position, b: Position) {
  const [x, y] = project(a);
  const [xx, yy] = project(b);
  const dx = xx - x, dy = yy - y;
  const local = Math.hypot(dx, dy) < 1;
  const c1: Position = local ? [x + 500, y - 650] : [x + dx / 3 - dy * .16, y + dy / 3 + dx * .16];
  const c2: Position = local ? [x - 500, y - 650] : [x + dx * 2 / 3 - dy * .16, y + dy * 2 / 3 + dx * .16];
  return {
    d: `M${x},${y}C${c1.join(",")} ${c2.join(",")} ${xx},${yy}`,
    at(t: number): Position {
      const u = 1 - t;
      return [u ** 3 * x + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * xx,
        u ** 3 * y + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * yy];
    },
  };
}
