import { useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, Minus, Plus } from "lucide-react";
import { streetLabel, nonOverlappingLabels } from "./streetLabels";
import { vanStatusLabel } from "../presentation";
import type { Geometry } from "../types";
import { TRUCK_COLORS, isRoadFeature, moveStatus } from "./lib";
import { project, rideCurve, vanPose, vanSegments } from "./motion";
import type { Closure, CustomerTrip, DFrame, DMove, DispatchBootstrap, Position } from "./types";

// Тот же равноугольный упрощённый масштаб, что и в старой карте: градусы → условные единицы.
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
  customerTrips: CustomerTrip[];
  operations: boolean;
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
  const [showRides, setShowRides] = useState(true);
  const segments = useMemo(() => vanSegments(moves), [moves]);
  const rides = useMemo(() => p.customerTrips.flatMap((trip) => {
    const a = bootstrap.zones.find((z) => z.properties.id === trip.origin);
    const b = bootstrap.zones.find((z) => z.properties.id === trip.destination);
    return a && b ? [{ ...trip, curve: rideCurve(a.properties.service_point, b.properties.service_point),
      label: `${a.properties.name} → ${b.properties.name}` }] : [];
  }), [p.customerTrips, bootstrap]);
  const activeRides = showRides && p.operations ? rides.filter((r) => r.departure <= minute && minute < r.arrival) : [];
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
  const [size, setSize] = useState({ width: 1000, height: 650 });
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => setSize(entry.contentRect));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const unit = Math.max(view[2] / Math.max(1, size.width), view[3] / Math.max(1, size.height));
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
    return nonOverlappingLabels([...longestByName.values()]
      .sort((a, b) => b.length - a.length || a.id.localeCompare(b.id))
      .flatMap(({ id, name, path }) => {
        const label = streetLabel(id, name, path.map(project));
        return label ? [label] : [];
      }));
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
  const truckPoses = trucks.map((truck) => ({ truck, pose: vanPose(segments.get(truck.id) ?? [], minute, truck.position) }));
  const depot = frame?.depot;
  const [dx, dy] = project(bootstrap.depot_position);
  const closedNow = new Set([...p.activeRoadIds, ...(frame?.closed_roads ?? [])]);

  const pickRoad = useRef(p.onPickRoad);
  pickRoad.current = p.onPickRoad;
  const routeMinute = Math.floor(minute);
  // Route styling follows minute snapshots; vehicle poses use the continuous clock.
  const routeLayer = useMemo(() => moves.map((move) => {
    const status = moveStatus(move, routeMinute);
    const color = TRUCK_COLORS[move.truck_id % TRUCK_COLORS.length];
    const aligned = move.segments && move.segments.length === move.roads.length;
    const cls = `dv-route ${status}`;
    if (aligned)
      return move.segments!.map((seg, i) => {
        const road = move.roads[i];
        const picked = p.pickedRoad === road;
        const pickable = seg.arrival > routeMinute;
        return (
          <g key={`${move.id}-${i}`}>
            <path
              d={line(seg.path)}
              className={`${cls} ${seg.arrival <= routeMinute ? "done" : ""} ${picked ? "picked" : ""}`}
              stroke={picked ? "rgb(var(--c-strong))" : color}
              style={{ pointerEvents: "none" }}
            />
            {pickable && (
              <path
                d={line(seg.path)}
                className="dv-hit"
                onClick={() => !dragged.current && pickRoad.current(road)}
              >
                <title>{`Road ${road} · click to select for closure`}</title>
              </path>
            )}
          </g>
        );
      });
    return <path key={String(move.id)} d={line(move.path)} className={cls} stroke={color} />;
  }), [moves, routeMinute, p.pickedRoad]);

  return (
    <div className={`map-canvas dv-map ${p.dimmed ? "dimmed" : ""}`} data-testid="map">
      <svg
        ref={svg}
        className="city-map"
        viewBox={view.join(" ")}
        role="group"
        aria-label="Map of Minneapolis zones and streets, with van routes"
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
          <text key={road.id} className="dv-street-label"
            transform={`translate(${road.x} ${road.y}) rotate(${road.angle})`}
            textAnchor="middle" dominantBaseline="central" aria-label={road.name}>
            {road.name}
          </text>
        ))}
        {routeLayer}
        {truckPoses.map(({ truck, pose }) => pose.currentRoad && pose.currentPath ? (
          <g key={`occupied-${truck.id}`} className="dv-occupied-road" onClick={() => !dragged.current && p.onPickRoad(pose.currentRoad!)}>
            <title>{`Van ${truck.id + 1} is on road ${pose.currentRoad} · click to select for closure`}</title>
            <path d={line(pose.currentPath)} fill="none" stroke="rgb(var(--map-bg))" strokeWidth="7" vectorEffect="non-scaling-stroke" pointerEvents="none" />
            <path d={line(pose.currentPath)} fill="none" stroke={TRUCK_COLORS[truck.id % TRUCK_COLORS.length]} strokeWidth="3" vectorEffect="non-scaling-stroke" pointerEvents="none" />
            <path d={line(pose.currentPath)} fill="none" stroke="transparent" strokeWidth="12" vectorEffect="non-scaling-stroke" pointerEvents="stroke" />
          </g>
        ) : null)}
        {activeRides.map((ride) => {
          const k = (minute - ride.departure) / (ride.arrival - ride.departure);
          const [x, y] = ride.curve.at(k);
          return <g key={`${ride.id}-${ride.departure}`} className="dv-customer-trip">
            <title>{`Simulated customer trip: ${ride.label}. Schematic connection, not a GPS track.`}</title>
            <path d={ride.curve.d} className="dv-ride-arc" />
            <g transform={`translate(${x} ${y}) scale(${unit * .1})`}>
              <circle r="94" fill="rgb(var(--map-bg))" stroke="rgb(var(--c-accent))" strokeWidth="12" />
              <g fill="none" stroke="rgb(var(--c-accent))" strokeWidth="12" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="-43" cy="30" r="15" /><circle cx="43" cy="30" r="15" />
                <path d="M-43 12L18 12L36 -40H12M18 12L43 30" />
              </g>
            </g>
          </g>;
        })}
        {[...closedNow].map((road) => {
          const geom = p.roadGeom.get(road);
          return geom ? (
            <path key={`c-${road}`} d={line(geom)} className="dv-closed" pointerEvents="none">
              <title>{`Road ${road} closed`}</title>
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
                aria-label={`${z.properties.name}: stock ${stock}, target ${target}${low ? `, low charge ${low}` : ""}`}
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
        <g aria-label="Modeled depot (synthetic)">
          <rect x={dx - 90} y={dy - 90} width="180" height="180" transform={`rotate(45 ${dx} ${dy})`} fill="rgb(var(--c-fg))" stroke="rgb(var(--map-bg))" strokeWidth="14" />
          <text x={dx + 150} y={dy - 110} fontSize="125" fontWeight="500" fill="rgb(var(--c-fg))" stroke="rgb(var(--map-bg))" strokeWidth="28" paintOrder="stroke">
            Depot (modeled)
          </text>
        </g>
        {truckPoses.map(({ truck: t, pose }) => {
          const [x, y] = pose.position;
          const color = TRUCK_COLORS[t.id % TRUCK_COLORS.length];
          return (
            <g key={t.id} className={`dv-truck ${pose.currentRoad ? "on-road" : ""}`} transform={`translate(${x} ${y}) scale(${unit})`}
              onClick={() => !dragged.current && pose.currentRoad && p.onPickRoad(pose.currentRoad)}>
              <title>{`Van ${t.id + 1}: ${vanStatusLabel(t.status)}, loaded ${t.load}${pose.currentRoad ? ` · on road ${pose.currentRoad} · click to select for closure` : ""}`}</title>
              <g transform={`scale(.085) rotate(${pose.angle})`}>
                <rect x="-150" y="-99" width="306" height="198" rx="55" fill="rgb(var(--map-bg))" opacity=".9" />
                <g fill="#202b2a">
                  <rect x="-100" y="-101" width="48" height="25" rx="9" /><rect x="70" y="-101" width="44" height="25" rx="9" />
                  <rect x="-100" y="76" width="48" height="25" rx="9" /><rect x="70" y="76" width="44" height="25" rx="9" />
                </g>
                <path d="M-112 -80H72Q135 -80 140 -32V32Q135 80 72 80H-112Q-137 80 -137 55V-55Q-137 -80 -112 -80Z" fill={color} stroke="rgb(var(--map-bg))" strokeWidth="8" />
                <rect x="-113" y="-61" width="152" height="122" rx="16" fill="white" opacity=".19" />
                <path d="M65 -61L103 -53Q120 -35 121 0Q120 35 103 53L65 61Q84 0 65 -61Z" fill="#d7eeeb" stroke="#223b38" strokeWidth="7" />
                <path d="M-119 0H25M-43 -49V49" stroke="white" opacity=".22" strokeWidth="6" />
                <path d="M130 -49V-27M130 27V49" stroke="#fff3b4" strokeWidth="12" strokeLinecap="round" />
                <path d="M-130 -50V-30M-130 30V50" stroke="#ffad8d" strokeWidth="9" strokeLinecap="round" />
              </g>
              <rect x="-27" y="-32" width="54" height="15" rx="4" fill="rgb(var(--map-bg))" stroke={color} strokeWidth="1" />
              <text y="-21" textAnchor="middle" fontSize="10" fontWeight="600" fill="rgb(var(--c-fg))">{t.id + 1} · {t.load}/10</text>
            </g>
          );
        })}
      </svg>
      <div className="map-controls">
        <button aria-label="Zoom in" onClick={() => zoom(0.8)}><Plus size={17} /></button>
        <button aria-label="Zoom out" onClick={() => zoom(1.25)}><Minus size={17} /></button>
        <button aria-label="Fit map" onClick={() => setView(base)}><Maximize2 size={15} /></button>
      </div>
      {p.operations && <label className="dv-rides-toggle">
        <input type="checkbox" checked={showRides} onChange={(e) => setShowRides(e.target.checked)} />
        Customer trips{showRides ? ` · ${activeRides.length} active` : ""}
        <small>Schematic zone connections · not GPS tracks</small>
      </label>}
      <div className="map-legend dv-legend" aria-hidden="true">
        <span><i className="dot-deficit" />stock below target</span>
        <span><i className="dot-ok" />stock at or above target</span>
        <span><i className="dot-low" />low charge</span>
        <span><i className="dot-closed" />closed road</span>
        <span>Bold segment = occupied road · click van or segment to select</span>
        {depot && <span>◆ depot: ready {depot.ready} · charging {depot.charging} · queued {depot.queued}</span>}
      </div>
      <span className="map-attribution">Minneapolis street and zone geometry, no external map tiles</span>
    </div>
  );
}
