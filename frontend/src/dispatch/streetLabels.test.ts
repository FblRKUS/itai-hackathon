import { describe, expect, it } from "vitest";
import { nonOverlappingLabels, streetLabel } from "./streetLabels";

describe("подписи улиц", () => {
  it("на изгибе размещает всю надпись в одной точке с одним углом", () => {
    const label = streetLabel("1", "WIRTH PKWY", [[0, 0], [1000, 0], [1000, 2000]])!;
    expect([label.x, label.y, label.angle]).toEqual([1000, 500, 90]);
  });
  it("сохраняет читаемое направление независимо от порядка точек", () => {
    expect(streetLabel("1", "MAIN ST", [[2000, 0], [0, 0]])?.angle).toBe(0);
    expect(streetLabel("1", "MAIN ST", [[0, 0], [2000, 0]])?.angle).toBe(0);
    expect(streetLabel("1", "MAIN ST", [[0, 0], [0, 0]])).toBeUndefined();
  });
  it("скрывает пересекающиеся подписи с учётом поворота", () => {
    const a = streetLabel("a", "MAIN ST", [[0, 0], [2000, 0]])!;
    const b = streetLabel("b", "CROSS ST", [[1000, -1000], [1000, 1000]])!;
    const c = streetLabel("c", "OTHER ST", [[0, 3000], [2000, 3000]])!;
    expect(nonOverlappingLabels([a, b, c]).map(l => l.id)).toEqual(["a", "c"]);
  });
});
