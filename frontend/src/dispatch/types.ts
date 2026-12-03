import type { Geometry, Position, Zone } from "../types";

export type { Position, Zone };
export type Method = "none" | "greedy" | "sa";
export type Mode = "task" | "operations";
export type Period = "full_day" | "morning" | "daytime" | "evening" | "night";

export type Closure = { road_id: string; minute: number; duration: number };

export type RunRequest = {
  date: string;
  mode: Mode;
  period: Period;
  fleet_size: number;
  vehicles: number;
  capacity: number;
  speed_kmh: number;
  days: number;
  battery: boolean;
  iterations: number;
  seed: number;
  environment_seed: number;
  charging_places: number;
  charge_minutes: number;
  van_cost_multiplier: number;
  refusal_penalty: number;
  return_weight: number;
  /** Мягкий возврат в депо. null — выбор пользователя не сделан: по умолчанию API (task — выкл., operations — вкл.). */
  return_to_depot: boolean | null;
  closures: Closure[];
};

export type RoadFeature = { id: string; name?: string; path: Position[] };
export type DispatchBootstrap = {
  zones: Zone[];
  dates: string[];
  depot: number;
  depot_position: Position;
  manifest: { limitations?: string[] } & Record<string, unknown>;
  map: { roads: (Geometry | RoadFeature)[]; water: Geometry[] };
};

export type TruckState = {
  id: number;
  position: Position;
  node?: number;
  load: number;
  status: string;
  next_road_id: string | null;
};
export type DepotState = { ready: number; charging: number; queued: number };
export type DFrame = {
  minute: number;
  stock: number[];
  targets: number[];
  low_battery?: number[];
  in_transit?: number;
  mean_soc?: number;
  served: number;
  unserved: number;
  depot?: DepotState;
  trucks: TruckState[];
  closed_roads?: string[];
};
export type Segment = { departure: number; arrival: number; path: Position[] };
export type DMove = {
  id: string | number;
  truck_id: number;
  departure: number;
  /** null — этап ещё не завершён к концу расчёта. */
  arrival: number | null;
  completed: boolean;
  origin: number | null;
  destination: number;
  action: string;
  quantity: number;
  distance_km: number;
  path: Position[];
  roads: string[];
  segments?: Segment[];
};
export type Stop = { minute: number; zone: number; action: string; quantity: number };
/** Served simulation rides; endpoints are zone indices, not GPS tracks. */
export type CustomerTrip = {
  id: string | number;
  scooter_id: string;
  departure: number;
  arrival: number;
  origin: number;
  destination: number;
  distance_km: number;
};
export type RouteSheet = {
  truck_id: number;
  distance_km: number;
  vehicle_minutes: number;
  delivered: number;
  collected: number;
  finished_at: number | null;
  stops: Stop[];
};
export type DEvent = {
  minute: number;
  kind: string;
  text: string;
  truck_id?: number;
  road_id?: string;
};
export type DMetrics = {
  requests: number;
  served: number;
  unserved: number;
  /** null, если запросов не было. */
  service_rate: number | null;
  empty_blocked: number;
  energy_blocked: number;
  /** Подмножество empty_blocked: самокат ещё на зарядке. Старый backend поле не присылает. */
  maintenance_blocked?: number | null;
  relocated: number;
  collected: number;
  charged: number;
  distance_km: number;
  vehicle_minutes: number;
  runtime_ms: number;
  constraint_violations: number;
  remaining_imbalance: number;
  /** null в operations: статическая задача там не ставится. */
  completed: boolean | null;
  makespan_minutes: number | null;
  replans: number;
  revenue: number;
  van_cost: number;
  charging_cost: number;
  operating_profit: number;
  energy_penalty: number;
  empty_penalty?: number;
  service_penalty?: number;
  terminal_return_cost: number;
  objective: number;
  initial_scooters?: number;
};
export type DResult = {
  customer_trips?: CustomerTrip[];
  metrics: DMetrics;
  frames: DFrame[];
  moves: DMove[];
  route_sheets: RouteSheet[];
  events: DEvent[];
};
export type DispatchRun = {
  date: string;
  mode: Mode;
  period: Period;
  start_hour: number;
  horizon: number;
  config?: Record<string, unknown>;
  results: Record<Method, DResult>;
};
