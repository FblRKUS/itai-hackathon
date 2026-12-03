import { describe, expect, it } from "vitest";
import { pathPose, project, rideCurve, vanPose, vanSegments } from "./motion";
import { closureCandidates } from "./lib";
import type { Position, Segment } from "./types";

const a: Position = [-93.3, 45];
const b: Position = [-93.29, 45];
const c: Position = [-93.29, 45.01];
const segments: Segment[] = [
  { departure: 2, arrival: 4, path: [a, b] },
  { departure: 6, arrival: 8, path: [b, c] },
];

describe("timed road motion", () => {
  it("selects the occupied road from timed segments, without stale snapshot roads", () => {
    const move = { id: "m", truck_id: 0, departure: 2, arrival: 8, completed: true,
      origin: 0, destination: 1, action: "relocate", quantity: 1, distance_km: 1,
      path: [a, b, c], roads: ["first", "second"], segments };
    const timed = vanSegments([move]).get(0)!;
    expect(vanPose(timed, 3, a).currentRoad).toBe("first");
    expect(vanPose(timed, 5, a).currentRoad).toBeUndefined();
    expect(vanPose(timed, 6, a).currentRoad).toBe("second");
    const frame = { minute: 4, stock: [], targets: [], served: 0, unserved: 0,
      trucks: [{ id: 0, position: b, load: 1, status: "relocate", next_road_id: "first" }] };
    expect(closureCandidates(frame, [move], 4.5)).toEqual([{ road_id: "second", truck_id: 0, kind: "route" }]);
  });
  it("follows interior vertices by distance rather than cutting across a bend", () => {
    // Backend weighting makes these two legs equally long.
    const bend: Position = [-93.29, 45 + .01 / 1.4];
    expect(pathPose([a, b, bend], .5).position[0]).toBeCloseTo(project(b)[0], 6);
    expect(pathPose([a, b, bend], .5).position[1]).toBeCloseTo(project(b)[1], 6);
    expect(pathPose([a, b], .5).angle).toBe(0);
    expect(pathPose([b, c], .5).angle).toBe(-90);
  });
  it("waits between segments, supports reverse seeking and holds unfinished segments at their timestamp", () => {
    expect(vanPose(segments, 1, a).position).toEqual(project(a));
    expect(vanPose(segments, 5, a).position).toEqual(project(b));
    expect(vanPose(segments, 6, a).position).toEqual(project(b));
    expect(vanPose(segments, 9, a).position).toEqual(project(c));
    const halfway = vanPose(segments, 3, a).position;
    expect(halfway[0]).toBeCloseTo((project(a)[0] + project(b)[0]) / 2);
    expect(vanPose(segments, 2, a).position).toEqual(project(a));
  });
  it("handles duplicate vertices and clamps progress", () => {
    expect(pathPose([a, a, b], -.5).position).toEqual(project(a));
    expect(pathPose([a, b, b], 2).position).toEqual(project(b));
    expect(pathPose([a, a], .5).position).toEqual(project(a));
  });
});

describe("schematic customer trips", () => {
  it("joins zone endpoints and makes local rides visible without inventing a street path", () => {
    const curve = rideCurve(a, c);
    expect(curve.at(0)).toEqual(project(a));
    expect(curve.at(1)).toEqual(project(c));
    const local = rideCurve(a, a);
    expect(local.at(0)).toEqual(local.at(1));
    expect(local.at(.5)[1]).toBeLessThan(project(a)[1]);
  });
});
