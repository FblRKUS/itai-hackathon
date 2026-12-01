"""Deterministic event simulation with explicit vehicle and scooter ledgers."""

from dataclasses import dataclass, replace
import heapq
import math

from backend.planners import choose


@dataclass(frozen=True)
class Trip:
    id: str
    start: float
    end: float
    origin: int | None
    destination: int | None


@dataclass(frozen=True)
class Config:
    method: str = "sa"
    capacity: int = 20
    speed_kmh: float = 20
    handling_minutes: float = 0.25
    stop_minutes: float = 1
    decision_interval: int = 30
    plan_minutes: int = 60
    iterations: int = 300
    seed: int = 42
    fleet_fraction: float = 1.0


@dataclass(frozen=True)
class Scenario:
    initial: list[int]
    trips: list[Trip]
    targets: list[list[int]]
    distances: list[list[float | None]]
    depot: int = 0
    horizon: int = 900
    start_hour: int = 7


def validate(scenario, config):
    n = len(scenario.initial)
    if not n or any(x < 0 or int(x) != x for x in scenario.initial):
        raise ValueError("Initial inventory must be nonnegative integers")
    if config.method not in {"none", "greedy", "sa"} or not 0 <= scenario.depot < n:
        raise ValueError("Unknown policy or depot")
    if config.capacity < 1 or config.speed_kmh <= 0 or config.decision_interval <= 0:
        raise ValueError("Invalid vehicle configuration")
    if not 0 < config.fleet_fraction <= 1 or config.iterations < 0:
        raise ValueError("Invalid fleet fraction or search budget")
    if config.handling_minutes < 0 or config.stop_minutes < 0 or config.plan_minutes <= 0:
        raise ValueError("Invalid service duration")
    if len(scenario.targets) != 24 or any(len(t) != n or any(x < 0 for x in t) for t in scenario.targets):
        raise ValueError("Targets must contain 24 nonnegative zone vectors")
    if len(scenario.distances) != n or any(len(row) != n for row in scenario.distances):
        raise ValueError("Distance matrix size mismatch")
    for trip in scenario.trips:
        if trip.end <= trip.start or trip.start < 0 or not math.isfinite(trip.start + trip.end):
            raise ValueError("Invalid trip interval")
        if any(z is not None and not 0 <= z < n for z in [trip.origin, trip.destination]):
            raise ValueError("Unknown trip zone")


def simulate(scenario, config):
    validate(scenario, config)
    stock = [math.floor(x * config.fleet_fraction) for x in scenario.initial]
    initial_total = sum(stock)
    targets = [row[:] for row in scenario.targets]
    events = []
    sequence = 0

    def add(t, priority, kind, payload):
        nonlocal sequence
        if t <= scenario.horizon:
            heapq.heappush(events, (t, priority, sequence, kind, payload))
            sequence += 1

    for trip in sorted(scenario.trips, key=lambda t: (t.start, t.id)):
        if trip.origin is None:
            # Observed arrivals from unresolved endpoints are exogenous inflows.
            add(trip.end, 0, "external_arrival", trip)
        else:
            add(trip.start, 2, "departure", trip)
    for t in range(0, scenario.horizon + 1, config.decision_interval):
        add(t, 3, "decision", None)
    for t in range(0, scenario.horizon + 1, 5):
        add(t, 9, "frame", None)
    if scenario.horizon % 5:
        add(scenario.horizon, 9, "frame", None)
    truck_position = scenario.depot
    truck_load = 0
    truck_busy = False
    in_transit = 0
    metrics = dict(served=0, unserved=0, boundary_in=0, boundary_out=0,
                   distance_km=0.0, relocated=0, initial_scooters=initial_total)
    moves, frames = [], []
    zone_served = [0] * len(stock)
    zone_unserved = [0] * len(stock)

    def dispatch(t, stops, origin):
        nonlocal truck_busy
        if not stops:
            truck_busy = False
            return
        destination, action, requested = stops[0]
        distance = scenario.distances[origin][destination]
        if distance is None:
            truck_busy = False
            return
        travel = distance / config.speed_kmh * 60
        arrival = t + travel
        # Complete each whole leg within the horizon; never teleport a truck.
        if arrival > scenario.horizon:
            truck_busy = False
            return
        truck_busy = True
        metrics["distance_km"] += distance
        move = dict(departure=round(t, 4), arrival=round(arrival, 4), origin=origin,
                    destination=destination, action=action, requested=requested, quantity=0,
                    distance_km=round(distance, 4))
        moves.append(move)
        add(arrival, 1, "truck", (stops, len(moves) - 1))

    while events:
        t, _, _, kind, payload = heapq.heappop(events)
        if kind == "departure":
            trip = payload
            if stock[trip.origin] > 0:
                stock[trip.origin] -= 1
                in_transit += 1
                metrics["served"] += 1
                zone_served[trip.origin] += 1
                # Even when its return is outside the horizon, it remains in transit.
                add(trip.end, 0, "return", trip)
            else:
                metrics["unserved"] += 1
                zone_unserved[trip.origin] += 1
        elif kind == "return":
            in_transit -= 1
            if payload.destination is None:
                metrics["boundary_out"] += 1
            else:
                stock[payload.destination] += 1
        elif kind == "external_arrival":
            if payload.destination is not None:
                stock[payload.destination] += 1
                metrics["boundary_in"] += 1
        elif kind == "truck":
            stops, move_index = payload
            destination, action, requested = stops[0]
            truck_position = destination
            if action == "pickup":
                quantity = min(requested, stock[destination], config.capacity - truck_load)
                stock[destination] -= quantity
                truck_load += quantity
            else:
                quantity = min(requested, truck_load)
                truck_load -= quantity
                stock[destination] += quantity
                metrics["relocated"] += quantity
            service_end = t + config.stop_minutes + config.handling_minutes * quantity
            moves[move_index].update(quantity=quantity, service_end=round(service_end, 4))
            add(service_end, 1, "continue", (stops[1:], destination))
        elif kind == "continue":
            dispatch(t, *payload)
        elif kind == "decision" and not truck_busy and truck_load == 0:
            hour = (scenario.start_hour + int(t // 60)) % 24
            plan_config = replace(config, seed=config.seed + int(t),
                                  plan_minutes=min(config.plan_minutes, scenario.horizon - int(t)))
            if plan_config.plan_minutes > 0:
                plan = choose(stock, targets[hour], scenario.distances, truck_position, plan_config)
                stops = [(zone, action, q) for a, b, q in plan
                         for zone, action in [(a, "pickup"), (b, "dropoff")]]
                dispatch(t, stops, truck_position)
        elif kind == "frame":
            hour = (scenario.start_hour + int(t // 60)) % 24
            frame = dict(minute=t, stock=stock[:], targets=targets[hour],
                         in_transit=in_transit, truck_load=truck_load, truck_position=truck_position,
                         served=metrics["served"], unserved=metrics["unserved"],
                         boundary_in=metrics["boundary_in"], boundary_out=metrics["boundary_out"],
                         zone_served=zone_served[:], zone_unserved=zone_unserved[:])
            expected = initial_total + metrics["boundary_in"] - metrics["boundary_out"]
            assert min(stock) >= 0 and 0 <= truck_load <= config.capacity
            assert sum(stock) + truck_load + in_transit == expected, "Scooter conservation violated"
            frames.append(frame)
    total = metrics["served"] + metrics["unserved"]
    metrics.update(requests=total, service_rate=round(metrics["served"] / total, 6) if total else 1.0,
                   distance_km=round(metrics["distance_km"], 4), constraint_violations=0)
    return dict(method=config.method, metrics=metrics, frames=frames, moves=moves)
