export type Position = [number, number];
export type Geometry = { type: string; coordinates: unknown };
export type Zone = {
  type: string;
  geometry: Geometry;
  properties: {
    id: number;
    name: string;
    service_point: Position;
    area_based_label: string;
    residential_share: number;
    office_share: number;
    commercial_share: number;
    industrial_share: number;
    institutional_share: number;
    recreation_share: number;
    mixed_use_share: number;
  };
};
export type Method = "none" | "greedy" | "sa";
export type Parameters = {
  date: string;
  capacity: number;
  speed_kmh: number;
  fleet_fraction: number;
  iterations: number;
  seed: number;
};
export type Frame = {
  minute: number;
  stock: number[];
  targets: number[];
  in_transit: number;
  truck_load: number;
  truck_position: number;
  served: number;
  unserved: number;
  boundary_in: number;
  boundary_out: number;
  zone_served: number[];
  zone_unserved: number[];
};
export type Move = {
  departure: number;
  arrival: number;
  service_end?: number;
  origin: number;
  destination: number;
  action: string;
  quantity: number;
  distance_km: number;
};
export type Metrics = {
  served: number;
  unserved: number;
  requests: number;
  service_rate: number;
  relocated: number;
  distance_km: number;
  runtime_ms: number;
  initial_scooters: number;
  constraint_violations: number;
  boundary_in: number;
  boundary_out: number;
};
export type Result = {
  method: Method;
  metrics: Metrics;
  frames: Frame[];
  moves: Move[];
  paths: Record<string, Position[]>;
};
export type Comparison = {
  date: string;
  snapshot_time: string[];
  start_hour: number;
  horizon: number;
  results: Record<Method, Result>;
};
export type Bootstrap = {
  zones: Zone[];
  dates: string[];
  depot: number;
  profiles: Record<string, { pickups: number[][]; returns: number[][] }>;
  map: { roads: Geometry[]; water: Geometry[] };
  manifest: {
    training_dates: string[];
    evaluation_dates: string[];
    quality_audit: Record<string, number>;
    network: {
      nodes_in_largest_strong_component: number;
      directed_edges: number;
    };
    limitations: string[];
  };
};
