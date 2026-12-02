import type { Position } from "./types";

export type StreetLabel = {
  id: string;
  name: string;
  x: number;
  y: number;
  angle: number;
  bounds: [number, number, number, number];
};

/** Anchor a whole, rigid label at the road's halfway point in projected map units. */
export function streetLabel(id: string, name: string, points: Position[]): StreetLabel | undefined {
  const lengths = points.slice(1).map((point, i) => Math.hypot(point[0] - points[i][0], point[1] - points[i][1]));
  const total = lengths.reduce((a, b) => a + b, 0);
  const width = name.length * 75;
  if (total < Math.max(750, width)) return;
  let remaining = total / 2;
  for (let i = 0; i < lengths.length; i++) {
    const length = lengths[i];
    if (!length) continue;
    if (remaining > length) { remaining -= length; continue; }
    const [ax, ay] = points[i];
    const [bx, by] = points[i + 1];
    const x = ax + (bx - ax) * remaining / length;
    const y = ay + (by - ay) * remaining / length;
    let angle = Math.atan2(by - ay, bx - ax) * 180 / Math.PI;
    if (angle > 90) angle -= 180;
    if (angle < -90) angle += 180;
    const radians = angle * Math.PI / 180;
    // Include the text halo and a gap between neighboring labels.
    const halfWidth = (Math.abs(Math.cos(radians)) * width + Math.abs(Math.sin(radians)) * 150) / 2 + 60;
    const halfHeight = (Math.abs(Math.sin(radians)) * width + Math.abs(Math.cos(radians)) * 150) / 2 + 60;
    return { id, name, x, y, angle, bounds: [x - halfWidth, y - halfHeight, x + halfWidth, y + halfHeight] };
  }
}

/** Keep earlier (higher priority) labels when their bounding boxes overlap. */
export function nonOverlappingLabels(labels: StreetLabel[]): StreetLabel[] {
  const placed: StreetLabel[] = [];
  for (const label of labels) {
    const [left, top, right, bottom] = label.bounds;
    if (placed.some(({ bounds: [l, t, r, b] }) => left < r && right > l && top < b && bottom > t)) continue;
    placed.push(label);
  }
  return placed;
}
