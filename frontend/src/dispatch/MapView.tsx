import { useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, Minus, Plus } from "lucide-react";
import type { Geometry } from "../types";
import { TRUCK_COLORS, isRoadFeature, moveStatus } from "./lib";
import type { Closure, DFrame, DMove, DispatchBootstrap, Position } from "./types";

// Тот же равноугольный упрощённый масштаб, что и в старой карте: градусы → условные единицы.
const project = ([lon, lat]: Position): Position => [(lon + 93.34) * 79000, (45.08 - lat) * 111000];
const line = (points: Position[], close = false) =>
  points.map((p, i) => `${i ? "L" : "M"}${project(p).map((n) => n.toFixed(1)).join(",")}`).join("") + (close ? "Z" : "");
const projectedLength = (points: Position[]) =>
  points.slice(1).reduce((sum, point, i) => {
    const [x1, y1] = project(points[i]);
    const [x2, y2] = project(point);
    return sum + Math.hypot(x2 - x1, y2 - y1);
  }, 0);

function geometryPath(g: Geometry): string {
  const c = g.coordinates;
  if (g.type === "Polygon") return (c as Position[][]).map((r) => line(r, true)).join("");
  if (g.type === "MultiPolygon") return (c as Position[][][]).flatMap((p) => p.map((r) => line(r, true))).join("");
  if (g.type === "LineString") return line(c as Position[]);
  if (g.type === "MultiLineString") return (c as Position[][]).map((r) => line(r)).join("");
  return "";
}

const LANDUSE: Record<string, string> = {
  residential: "var(--lu-residential)",
  industrial: "var(--lu-industrial)",
  institutional: "var(--lu-institutional)",
  recreation: "var(--lu-recreation)",
  mixed: "var(--lu-mixed)",
};

type Props = {
  bootstrap: DispatchBootstrap;
  moves: DMove[];
  frame?: DFrame;
  minute: number;
  selectedZone: number | null;
  onSelectZone: (id: number) => void;
  closures: Closure[];
  activeRoadIds: Set<string>;
  roadGeom: Map<string, Position[]>;
  pickedRoad: string | null;
  onPickRoad: (road: string) => void;
  showLanduse: boolean;
  dimmed: boolean;
};

export default function MapView(p: Props) {
  const { bootstrap, moves, frame, minute } = p;
  const base = useMemo(() => {
    const pts = bootstrap.zones.map((z) => project(z.properties.service_point));
    const xs = pts.map((q) => q[0]);
    const ys = pts.map((q) => q[1]);
    const pad = 700;
    const x = Math.min(...xs) - pad;
    const y = Math.min(...ys) - pad;
    return [x, y, Math.max(...xs) - x + pad, Math.max(...ys) - y + pad];
  }, [bootstrap]);
  const [view, setView] = useState(base);
  useEffect(() => setView(base), [base]);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ x: number; y: number; start: number[]; moved: boolean } | null>(null);
  const dragged = useRef(false);

  const roads = useMemo(
    () =>
      bootstrap.map.roads.map((r) => (isRoadFeature(r) ? line(r.path) : geometryPath(r as Geometry))).join(""),
    [bootstrap],
  );
  const streetLabels = useMemo(() => {
    const longestByName = new Map<string, { id: string; name: string; path: Position[]; length: number }>();
    for (const road of bootstrap.map.roads) {
      if (!isRoadFeature(road) || !road.name?.trim()) continue;
      const name = road.name.trim();
      const length = projectedLength(road.path);
      if (length < Math.max(750, name.length * 55)) continue;
      const key = name.toLocaleUpperCase();
      if (length > (longestByName.get(key)?.length ?? 0)) longestByName.set(key, { id: road.id, name, path: road.path, length });
    }
    return [...longestByName.values()].map(({ id, name, path }) => {
      const [x1, y1] = project(path[0]);
      const [x2, y2] = project(path[path.length - 1]);
      const reverse = x2 < x1 || (Math.abs(x2 - x1) < Math.abs(y2 - y1) * 0.25 && y2 > y1);
      return { id, name, path: reverse ? [...path].reverse() : path };
    });
  }, [bootstrap]);
  const showStreetLabels = view[2] <= base[2] * 0.82;
  const water = useMemo(() => bootstrap.map.water.map(geometryPath).join(""), [bootstrap]);
  const zones = useMemo(
    () => bootstrap.zones.map((z) => ({ zone: z, path: geometryPath(z.geometry) })),
    [bootstrap],
  );

  const zoom = (factor: number, cx = 0.5, cy = 0.5) =>
    setView(([x, y, w, h]) => {
      const boundedFactor = Math.min(factor, base[2] / w, base[3] / h);
      return [
        x + w * cx * (1 - boundedFactor),
        y + h * cy * (1 - boundedFactor),
        w * boundedFactor,
        h * boundedFactor,
      ];
    });
  // Колесо мыши: нужен неpassive-обработчик, чтобы страница не прокручивалась.
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const b = el.getBoundingClientRect();
      zoomRef.current(e.deltaY > 0 ? 1.15 : 1 / 1.15, (e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const trucks = frame?.trucks ?? [];
  const depot = frame?.depot;
  const [dx, dy] = project(bootstrap.depot_position);
  const closedNow = new Set([...p.activeRoadIds, ...(frame?.closed_roads ?? [])]);

  const routeLayer = moves.map((move) => {
    const status = moveStatus(move, minute);
    const color = TRUCK_COLORS[move.truck_id % TRUCK_COLORS.length];
    const aligned = move.segments && move.segments.length === move.roads.length;
    const cls = `dv-route ${status}`;
    if (aligned)
      return move.segments!.map((seg, i) => {
        const road = move.roads[i];
        const picked = p.pickedRoad === road;
        const pickable = seg.arrival > minute;
        return (
          <g key={`${move.id}-${i}`}>
            <path
              d={line(seg.path)}
              className={`${cls} ${seg.arrival <= minute ? "done" : ""} ${picked ? "picked" : ""}`}
              stroke={picked ? "rgb(var(--c-strong))" : color}
              style={{ pointerEvents: "none" }}
            />
            {pickable && (
              <path
                d={line(seg.path)}
                className="dv-hit"
                onClick={() => !dragged.current && p.onPickRoad(road)}
              >
                <title>{`Дорога ${road} · нажмите, чтобы выбрать для перекрытия`}</title>
              </path>
            )}
          </g>
        );
      });
    return <path key={String(move.id)} d={line(move.path)} className={cls} stroke={color} />;
  });

  return (
    <div className={`map-canvas dv-map ${p.dimmed ? "dimmed" : ""}`} data-testid="map">
      <svg
        ref={svg}
        className="city-map"
        viewBox={view.join(" ")}
        role="group"
        aria-label="Карта районов и улиц Миннеаполиса, маршруты фургонов"
        onPointerDown={(e) => {
          drag.current = { x: e.clientX, y: e.clientY, start: view, moved: false };
          dragged.current = false;
        }}
        onPointerMove={(e) => {
          const s = drag.current;
          if (!s) return;
          const ddx = e.clientX - s.x;
          const ddy = e.clientY - s.y;
          if (Math.abs(ddx) + Math.abs(ddy) > 4) {
            if (!s.moved) e.currentTarget.setPointerCapture(e.pointerId);
            s.moved = true;
            dragged.current = true;
          }
          if (s.moved) {
            const b = e.currentTarget.getBoundingClientRect();
            const k = Math.max(s.start[2] / b.width, s.start[3] / b.height);
            setView([s.start[0] - ddx * k, s.start[1] - ddy * k, s.start[2], s.start[3]]);
          }
        }}
        onPointerUp={() => {
          drag.current = null;
          setTimeout(() => (dragged.current = false), 0);
        }}
        onPointerCancel={() => (drag.current = null)}
      >
        <rect x="-30000" y="-30000" width="80000" height="80000" fill="rgb(var(--map-bg))" />
        {zones.map(({ zone, path }) => (
          <path
            key={zone.properties.id}
            d={path}
            fillRule="evenodd"
            className={`zone-shape ${p.selectedZone === zone.properties.id ? "selected" : ""}`}
            fill={p.showLanduse ? (LANDUSE[zone.properties.area_based_label] ?? "rgb(var(--map-zone))") : "rgb(var(--map-zone))"}
            onClick={() => !dragged.current && p.onSelectZone(zone.properties.id)}
          >
            <title>{zone.properties.name}</title>
          </path>
        ))}
        <path d={water} fill="rgb(var(--map-water))" fillRule="evenodd" pointerEvents="none" />
        <path d={roads} fill="none" stroke="rgb(var(--map-road))" strokeWidth="9" opacity="0.1" pointerEvents="none" />
        {showStreetLabels && streetLabels.map((road) => (
          <g key={road.id} className="dv-street-label">
            <path id={`street-label-path-${road.id}`} d={line(road.path)} />
            <text aria-label={road.name}>
              <textPath href={`#street-label-path-${road.id}`} startOffset="50%" textAnchor="middle">{road.name}</textPath>
            </text>
          </g>
        ))}
        {routeLayer}
        {[...closedNow].map((road) => {
          const geom = p.roadGeom.get(road);
          return geom ? (
            <path key={`c-${road}`} d={line(geom)} className="dv-closed" pointerEvents="none">
              <title>{`Дорога ${road} закрыта`}</title>
            </path>
          ) : null;
        })}
        {frame &&
          bootstrap.zones.map((z) => {
            const id = z.properties.id;
            const stock = frame.stock[id] ?? 0;
            const target = frame.targets[id] ?? 0;
            const low = frame.low_battery?.[id] ?? 0;
            const [x, y] = project(z.properties.service_point);
            const r = Math.min(170, 70 + Math.sqrt(Math.max(0, stock)) * 14);
            const deficit = stock < target;
            return (
              <g
                key={id}
                className="dv-zone-marker"
                tabIndex={0}
                role="button"
                aria-label={`${z.properties.name}: запас ${stock}, цель ${target}${low ? `, низкий заряд ${low}` : ""}`}
                onClick={() => !dragged.current && p.onSelectZone(id)}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && p.onSelectZone(id)}
              >
                <circle cx={x} cy={y} r={r} fill={deficit ? "rgb(var(--c-warn))" : "rgb(var(--c-accent))"} opacity="0.92" stroke="rgb(var(--map-bg))" strokeWidth="14" />
                <text x={x} y={y + 38} textAnchor="middle" fontSize="105" fill="rgb(var(--c-on-accent))" fontWeight="600">
                  {stock}
                </text>
                {low > 0 && (
                  <g>
                    <circle cx={x + r * 0.8} cy={y - r * 0.8} r="58" fill="rgb(var(--c-danger))" stroke="rgb(var(--map-bg))" strokeWidth="10" />
                    <text x={x + r * 0.8} y={y - r * 0.8 + 28} textAnchor="middle" fontSize="76" fill="rgb(var(--c-on-accent))" fontWeight="600">
                      {low}
                    </text>
                  </g>
                )}
              </g>
            );
          })}
        <g aria-label="Модельное депо (синтетическое)">
          <rect x={dx - 90} y={dy - 90} width="180" height="180" transform={`rotate(45 ${dx} ${dy})`} fill="rgb(var(--c-fg))" stroke="rgb(var(--map-bg))" strokeWidth="14" />
          <text x={dx + 150} y={dy - 110} fontSize="125" fontWeight="500" fill="rgb(var(--c-fg))" stroke="rgb(var(--map-bg))" strokeWidth="28" paintOrder="stroke">
            Депо (модель)
          </text>
        </g>
        {trucks.map((t) => {
          const [x, y] = project(t.position);
          const color = TRUCK_COLORS[t.id % TRUCK_COLORS.length];
          return (
            <g key={t.id} className="dv-truck">
              <title>{`Фургон ${t.id + 1}: ${t.status}, загружено ${t.load}`}</title>
              <rect x={x - 110} y={y - 80} width="220" height="160" rx="40" fill={color} stroke="rgb(var(--map-bg))" strokeWidth="16" />
              <text x={x} y={y + 40} textAnchor="middle" fontSize="120" fontWeight="600" fill="rgb(var(--c-on-accent))">
                {t.id + 1}
              </text>
            </g>
          );
        })}
      </svg>
      <div className="map-controls">
        <button aria-label="Приблизить карту" onClick={() => zoom(0.8)}><Plus size={17} /></button>
        <button aria-label="Отдалить карту" onClick={() => zoom(1.25)}><Minus size={17} /></button>
        <button aria-label="Вся карта" onClick={() => setView(base)}><Maximize2 size={15} /></button>
      </div>
      <div className="map-legend dv-legend" aria-hidden="true">
        <span><i className="dot-deficit" />запас ниже цели</span>
        <span><i className="dot-ok" />запас не ниже цели</span>
        <span><i className="dot-low" />низкий заряд</span>
        <span><i className="dot-closed" />закрытая дорога</span>
        {depot && <span>◆ депо: готово {depot.ready} · зарядка {depot.charging} · очередь {depot.queued}</span>}
      </div>
      <span className="map-attribution">Геометрия улиц и районов Миннеаполиса, без внешних тайлов</span>
    </div>
  );
}
