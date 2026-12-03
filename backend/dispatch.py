"""Event simulation of shared vans on a directed road graph.

Task mode: fixed stock -> fixed targets, makespan of all jobs.
Operations mode: continuous days with client requests, batteries and a depot.
All monetary rates are model units, not real money. See docs/dispatch.md.
"""

from collections import deque
from dataclasses import dataclass, field
import heapq
import math
import random

from backend.routing import RoadNetwork, traffic_level

# event priorities at equal time: closures first, decisions last
P_CLOSE, P_OPEN, P_RETURN, P_VAN, P_CHARGE, P_REQUEST, P_DECIDE = range(7)
METHODS = {'none', 'greedy', 'sa'}
TASK_UNIT = 1e6  # task: one resolved unit outweighs any distance/time cost (lexicographic score)


def cool(temperature):
    """Course SA schedule shared by both planners: exponential cooling 0.985, floor 0.01."""
    return max(0.01, temperature * 0.985)


@dataclass
class World:
    graph: dict
    zone_nodes: list
    distances: list
    initial: list
    target_schedule: list          # [(minute, targets)], first entry at 0
    depot: int
    horizon: float
    requests: list = field(default_factory=list)   # [id, minute, duration, origin, dest, km]
    depot_stock: int = 0           # fully charged scooters in the depot (part of the fleet)
    forecast_schedule: list | None = None  # [(minute, expected pickups per zone over the next 2 h)], training only
    start_hour: int = 7


@dataclass(frozen=True)
class DispatchConfig:
    mode: str = 'task'
    method: str = 'greedy'
    vehicles: int = 3
    capacity: int = 10
    speed_kmh: float = 20
    iterations: int = 200
    seed: int = 42
    environment_seed: int = 2026
    battery: bool = False
    charging_places: int = 20
    charge_minutes: float = 240
    van_cost_multiplier: float = 1.5
    return_weight: float = 1.1
    soc_min: float = 0.0
    soc_max: float = 1.0
    health_min: float = 0.9
    health_max: float = 1.0
    nominal_range_km: float = 50
    reserve_km: float = 1.0        # range that must remain after a trip
    low_range_km: float = 10.0     # below this a scooter is "low battery"
    degradation_max: float = 0.001  # one-sided loss per completed charge cycle
    health_floor: float = 0.7
    energy_penalty: float = 100
    empty_penalty: float = 100       # ordinary empty-zone refusals; maintenance is counted only once
    ride_base: float = 1.0
    ride_per_minute: float = 0.2
    van_km_cost: float = 2.0
    van_minute_cost: float = 0.1
    charge_cost: float = 1.0
    stop_minutes: float = 1.0
    handling_minutes: float = 0.25
    frame_interval: float = 5       # minutes between snapshots; web playback uses 1
    decision_interval: float = 15
    plan_minutes: float = 90
    max_candidates: int = 80
    max_jobs_per_van: int = 3
    unit_value: float | None = None  # planning value of one unit; default by mode
    makespan_weight: float = 2.0
    return_to_depot: bool | None = None  # soft return near the horizon; None: on in operations, off in task
    return_window: float = 60       # minutes before the horizon in which an idle van may return
    multistop: bool = False         # task only: one outing may make several pickups and drops (docs/dispatch-multistop.md)
    tour_pairs: int = 6             # multistop: maximum pickup/drop pairs per outing

    def __post_init__(self):
        bad = (self.mode not in {'task', 'operations'} or self.method not in METHODS
               or not 1 <= self.vehicles <= 10 or self.capacity < 1 or self.speed_kmh <= 0
               or not 0 <= self.iterations <= 5000 or self.charging_places < 1 or self.charge_minutes <= 0
               or not 0 <= self.soc_min <= self.soc_max <= 1
               or not 0 < self.health_min <= self.health_max <= 1
               or self.nominal_range_km <= 0 or self.van_cost_multiplier < 0 or self.return_weight < 0
               or not math.isfinite(self.frame_interval) or self.frame_interval <= 0
               or not math.isfinite(self.energy_penalty) or self.energy_penalty < 0
               or not math.isfinite(self.empty_penalty) or self.empty_penalty < 0
               or self.stop_minutes < 0 or self.handling_minutes < 0 or self.decision_interval <= 0
               or not 0 <= self.degradation_max < 1 or not 0 < self.health_floor <= 1)
        if self.multistop and (self.mode != 'task' or self.battery or self.tour_pairs < 1):
            bad = True
        if bad:
            raise ValueError('Invalid dispatch configuration')


class Scooter:
    __slots__ = ('id', 'soc', 'health', 'zone', 'where', 'reserved', 'cycles', 'km', 'charge_from')

    def __init__(self, ident, soc, health, zone, where):
        self.id, self.soc, self.health, self.zone, self.where = ident, soc, health, zone, where
        self.reserved = None
        self.cycles = 0
        self.km = 0.0
        self.charge_from = None

    def range_km(self, nominal):
        return nominal * self.health * self.soc


class Van:
    def __init__(self, index, node, zone):
        self.id, self.node, self.zone = index, node, zone
        self.cargo = []
        self.job = None
        self.leg = None
        self.edge = None            # (coords, t0, t1, road_id)
        self.status = 'idle'
        self.km = 0.0
        self.minutes = 0.0
        self.delivered = 0
        self.collected = 0
        self.finished_at = None
        self.stops = []
        self.waiting = False
        self.service = None
        self.service_token = 0      # stale 'service_done' events (after a reschedule) are ignored
        self.service_pick = None    # None, or the pickups (job / tour group) being loaded now
        self.dest = {}              # multistop: scooter id -> zone it must be delivered to


def validate(world, config):
    n = len(world.initial)
    if not n or any(x < 0 or int(x) != x for x in world.initial) or world.depot_stock < 0:
        raise ValueError('Initial stock must be nonnegative integers')
    if len(world.zone_nodes) != n or len(world.distances) != n or not 0 <= world.depot < n:
        raise ValueError('Zone data size mismatch')
    if world.horizon <= 0 or not world.target_schedule or world.target_schedule[0][0] != 0:
        raise ValueError('Invalid horizon or target schedule')
    for _, t in world.target_schedule:
        if len(t) != n or any(x < 0 for x in t):
            raise ValueError('Invalid targets')


def largest_remainder(weights, total):
    """Integer allocation of `total` proportional to weights, sum preserved."""
    s = sum(weights)
    if s <= 0:
        weights, s = [1] * len(weights), len(weights)
    raw = [w * total / s for w in weights]
    out = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - out[i]), i))
    for i in order[:total - sum(out)]:
        out[i] += 1
    return out


class Sim:
    def __init__(self, world, config, closures):
        validate(world, config)
        self.w, self.c = world, config
        self.net = RoadNetwork(world.graph)
        road_ids = {d['road_id'] for _, _, d in self.net.graph.edges(data=True)}
        for item in closures:
            if item['road_id'] not in road_ids:
                raise ValueError(f"Unknown road_id {item['road_id']}")
            if item['minute'] < 0 or item['duration'] <= 0:
                raise ValueError('Invalid closure time')
        self.closures = closures
        self.n = len(world.initial)
        self.offset = (world.start_hour - 7) * 60
        self.queue, self.seq = [], 0
        self.now = 0.0
        self.closed_count = {}
        self.version = 0
        self.blocked = set()
        if config.unit_value is not None:
            self.unit_value = config.unit_value
        elif config.mode == 'task':
            self.unit_value = TASK_UNIT
        elif world.forecast_schedule:   # expected margin of one ride (brief: 10-12 min average rental)
            self.unit_value = config.ride_base + config.ride_per_minute * 11
        else:
            self.unit_value = 6.0
        self.zone_scooters = [[] for _ in range(self.n)]
        self.scooters = []
        self.build_scooters()
        self.initial_audit = [self.audit(s) for s in self.scooters]
        self.depot_wait, self.depot_charging, self.depot_ready = deque(), [], []
        for s in self.scooters:
            if s.where == 'depot':
                self.depot_ready.append(s)
        self.vans = [Van(i, world.zone_nodes[world.depot], world.depot) for i in range(config.vehicles)]
        self.moves, self.events, self.frames, self.releases = [], [], [], []
        self.customer_trips = []  # presentation trace only; no inferred street/GPS route
        self.served = self.unserved = self.empty_blocked = self.energy_blocked = 0
        self.maintenance_blocked = 0
        self.maint = [0] * self.n    # low units collected from a zone and not yet replaced by a usable unit
        self.return_enabled = config.return_to_depot if config.return_to_depot is not None else config.mode == 'operations'
        self.revenue = self.charging_cost = 0.0
        self.relocated = self.collected = self.deployed = self.charged = 0
        self.replans = self.violations = 0
        self.rides = 0
        self.epoch = 0
        self.decide_times = set()
        self.targets = world.target_schedule[0][1]
        self.next_frame = 0.0
        self.total = len(self.scooters)

    # ---- environment -------------------------------------------------
    def build_scooters(self):
        rng = random.Random(f'{self.c.environment_seed}:init')
        for z, count in enumerate(self.w.initial):
            for _ in range(int(count)):
                self.add_scooter(rng, z, 'zone')
        for _ in range(self.w.depot_stock):
            self.add_scooter(rng, self.w.depot, 'depot', full=True)

    def add_scooter(self, rng, zone, where, full=False):
        c = self.c
        if c.battery:
            soc = rng.uniform(c.soc_min, c.soc_max)
            if full:
                soc = 1.0
            health = rng.uniform(c.health_min, c.health_max)
        else:
            soc = health = 1.0
        s = Scooter(f's{len(self.scooters):03d}', soc, health, zone, where)
        self.scooters.append(s)
        if where == 'zone':
            self.zone_scooters[zone].append(s)

    def eff_soc(self, s, minute):
        """SOC including linear progress of an ongoing charge (rate 1/charge_minutes per minute)."""
        if s.where == 'charging':
            started, soc0 = s.charge_from
            return min(1.0, soc0 + (minute - started) / self.c.charge_minutes)
        return s.soc

    def audit(self, s, minute=0.0):
        return dict(id=s.id, soc=round(self.eff_soc(s, minute), 6), health=round(s.health, 6),
                    location=s.zone if s.where == 'zone' else s.where,
                    state=s.where, cycles=s.cycles, km=round(s.km, 3))

    def loss(self, s):
        # pure function of (seed, scooter, cycle): independent of event order and policy
        return random.Random(f'{self.c.environment_seed}:deg:{s.id}:{s.cycles}').uniform(0, self.c.degradation_max)

    # ---- event queue ---------------------------------------------------
    def push(self, time, prio, kind, *payload):
        self.seq += 1
        heapq.heappush(self.queue, (time, prio, self.seq, kind, payload))

    def log(self, kind, text, **extra):
        self.events.append(dict(minute=round(self.now, 3), kind=kind, text=text, **extra))

    def rt(self, minute):
        return minute + self.offset

    def request_decision(self, time=None):
        time = self.now if time is None else time
        if time not in self.decide_times and time <= self.w.horizon:
            self.decide_times.add(time)
            self.push(time, P_DECIDE, 'decide')

    def run(self):
        w, c = self.w, self.c
        for item in self.closures:
            self.push(item['minute'], P_CLOSE, 'close', item['road_id'])
            self.push(item['minute'] + item['duration'], P_OPEN, 'open', item['road_id'])
        for row in w.requests:
            if 0 <= row[1] < w.horizon:
                self.push(row[1], P_REQUEST, 'request', row)
        if c.method != 'none':
            self.request_decision(0)
            for minute, _ in w.target_schedule[1:]:
                self.request_decision(minute)
            if self.return_enabled:   # explicit wake-up when the soft-return window opens
                self.request_decision(max(0.0, w.horizon - c.return_window))
            if c.mode == 'operations':
                t = c.decision_interval
                while t <= w.horizon:
                    self.request_decision(t)
                    t += c.decision_interval
        while self.queue and self.queue[0][0] <= w.horizon:
            time, _, _, kind, payload = heapq.heappop(self.queue)
            self.emit_frames(time)
            self.now = time
            getattr(self, 'on_' + kind)(*payload)
        self.emit_frames(w.horizon + 1e-9)
        self.now = w.horizon
        return self.finish()

    def emit_frames(self, until):
        while self.next_frame < until and self.next_frame <= self.w.horizon:
            self.frames.append(self.snapshot(self.next_frame))
            self.next_frame += self.c.frame_interval

    # ---- state queries -------------------------------------------------
    def active_targets(self, minute):
        out = self.w.target_schedule[0][1]
        for t, values in self.w.target_schedule:
            if t <= minute:
                out = values
        return out

    def usable(self, s):
        return not self.c.battery or s.range_km(self.c.nominal_range_km) >= self.c.low_range_km

    def is_low(self, s):
        return self.c.battery and not self.usable(s)

    def van_position(self, van, minute):
        if van.edge:
            coords, t0, t1, _ = van.edge
            if t1 > t0 and len(coords) > 1:
                return interpolate(coords, min(1.0, max(0.0, (minute - t0) / (t1 - t0))))
        return self.w.graph['nodes'][van.node]

    def snapshot(self, minute):
        c = self.c
        zones = self.zone_scooters
        stock = [len(z) for z in zones]
        low = [sum(1 for s in z if self.is_low(s)) for z in zones]
        in_vans = sum(len(v.cargo) for v in self.vans)
        depot = dict(ready=len(self.depot_ready), charging=len(self.depot_charging), queued=len(self.depot_wait))
        if sum(stock) + in_vans + self.rides + sum(depot.values()) != self.total or any(
                s.soc < -1e-9 or s.soc > 1 + 1e-9 or s.health > 1 for s in self.scooters) or any(
                len(v.cargo) > c.capacity for v in self.vans):
            self.violations += 1
        trucks = [dict(id=v.id, position=self.van_position(v, minute), node=v.node, load=len(v.cargo),
                       status=v.status, next_road_id=v.edge[3] if v.edge and v.edge[2] > minute else None)
                  for v in self.vans]
        return dict(minute=round(minute, 6), stock=stock, targets=list(self.active_targets(minute)),
                    low_battery=low, in_transit=in_vans + self.rides, in_vans=in_vans, in_rides=self.rides,
                    mean_soc=round(sum(self.eff_soc(s, minute) for s in self.scooters) / max(1, len(self.scooters)), 6),
                    served=self.served, unserved=self.unserved, depot=depot, trucks=trucks,
                    closed_roads=sorted(self.net.closed))

    # ---- events: environment ---------------------------------------------
    def on_close(self, road_id):
        self.closed_count[road_id] = self.closed_count.get(road_id, 0) + 1
        if self.apply_closed():
            self.log('road_closed', f'Road {road_id} closed (both directions)', road_id=road_id)
            self.wake_waiting()
            self.request_decision()

    def on_open(self, road_id):
        self.closed_count[road_id] -= 1
        if self.apply_closed():
            self.log('road_opened', f'Road {road_id} open', road_id=road_id)
            self.wake_waiting()
            self.request_decision()

    def apply_closed(self):
        """Apply the closure counters to the graph. Only an ACTUAL change of the closed set bumps the version,
        forgets the unreachable pairs and wakes anybody (an overlapping interval of an already closed road is a no-op)."""
        closed = frozenset(r for r, k in self.closed_count.items() if k > 0)
        if closed == self.net.closed:
            return False
        self.net.close(closed)
        self.version += 1
        self.blocked.clear()
        return True

    def on_return(self, scooter, zone):
        self.rides -= 1
        scooter.zone, scooter.where = zone, 'zone'
        self.zone_scooters[zone].append(scooter)
        self.restore(zone, scooter)

    def restore(self, zone, scooter):
        """A usable unit physically arrives in the zone (client return, relocation or deployment)."""
        if self.maint[zone] and self.c.battery and self.usable(scooter):
            self.maint[zone] -= 1

    def on_request(self, row):
        _, _, duration, origin, dest, km = row
        c = self.c
        # reservations are planning marks for other vans only: clients keep access until the actual pickup
        free = list(self.zone_scooters[origin])
        if not free:
            self.unserved += 1
            self.empty_blocked += 1
            if self.maint[origin] > 0:      # proxy attribution: a collected low unit was never replaced here
                self.maintenance_blocked += 1
            return
        if c.battery:
            ok = [s for s in free if s.range_km(c.nominal_range_km) >= km + c.reserve_km]
            if not ok:
                self.unserved += 1
                self.energy_blocked += 1
                return
            s = max(ok, key=lambda x: (x.reserved is None, x.range_km(c.nominal_range_km), x.id))
            s.soc = max(0.0, s.soc - km / (c.nominal_range_km * s.health))
        else:
            s = min(free, key=lambda x: (x.reserved is not None, x.id))
        owner, s.reserved = s.reserved, None   # a rented unit leaves any van reservation (the van revalidates on pickup)
        s.km += km
        self.zone_scooters[origin].remove(s)
        s.where, s.zone = 'ride', None
        if owner is not None and owner != -1:
            self.shrink_service(self.vans[owner])
        self.rides += 1
        self.served += 1
        self.customer_trips.append(dict(id=row[0], scooter_id=s.id, departure=self.now,
                                        arrival=self.now + duration, origin=origin, destination=dest,
                                        distance_km=km))
        self.revenue += c.ride_base + c.ride_per_minute * duration
        self.push(self.now + duration, P_RETURN, 'return', s, dest)

    # ---- depot -------------------------------------------------------------
    def depot_enter(self, s):
        s.zone = None
        if self.c.battery and s.soc < 1 - 1e-9:
            s.where = 'queued'
            self.depot_wait.append(s)
            self.start_charges()
        else:
            s.where = 'depot'
            self.depot_ready.append(s)
            self.request_decision()

    def start_charges(self):
        while self.depot_wait and len(self.depot_charging) < self.c.charging_places:
            s = self.depot_wait.popleft()
            s.where, s.charge_from = 'charging', (self.now, s.soc)
            self.depot_charging.append(s)
            self.push(self.now + self.c.charge_minutes * (1 - s.soc), P_CHARGE, 'charged', s)

    def on_charged(self, s):
        _, soc0 = s.charge_from
        self.charging_cost += self.c.charge_cost * (1 - soc0)
        s.soc, s.charge_from = 1.0, None
        self.depot_charging.remove(s)
        s.cycles += 1
        # one-sided even when health_min < health_floor: charging can never raise health
        s.health = min(s.health, max(self.c.health_floor, s.health - self.loss(s)))
        self.charged += 1
        s.where = 'depot'
        self.depot_ready.append(s)
        self.log('charge_complete', f'Scooter {s.id} charged to 100%')
        self.start_charges()
        self.request_decision()

    # ---- vans: legs and services ----------------------------------------------
    def start_leg(self, van, target_node, action, origin, dest, quantity, then, force=False):
        route = self.net.route(van.node, target_node, self.rt(self.now), self.c.speed_kmh)
        if route is None:
            if not force:
                return False
            route = dict(edge_ids=[])   # loaded van: advance() reports the cut and waits for the reopening
        move = dict(id=len(self.moves), truck_id=van.id, departure=round(self.now, 3), arrival=None, origin=origin,
                    destination=dest, action=action, quantity=quantity, distance_km=0.0,
                    path=[self.w.graph['nodes'][van.node]], roads=[], segments=[], completed=False)
        self.moves.append(move)
        van.leg = dict(target=target_node, move=move, then=then, plan=route['edge_ids'], at=0,
                       stamp=(self.version, traffic_level(self.rt(self.now))))
        van.status = 'to_pickup' if action == 'reposition' else action
        van.waiting = False
        self.advance(van)
        return True

    def advance(self, van):
        leg = van.leg
        move = leg['move']
        if van.node == leg['target']:
            move['arrival'] = round(self.now, 3)
            move['completed'] = True
            move['distance_km'] = round(move['distance_km'], 5)
            van.edge = None
            van.leg = None
            leg['then']()
            return
        stamp = (self.version, traffic_level(self.rt(self.now)))
        if stamp != leg['stamp'] or leg['at'] >= len(leg['plan']):
            route = self.net.route(van.node, leg['target'], self.rt(self.now), self.c.speed_kmh)
            if route is None:
                van.edge, van.waiting = None, True
                if van.status != 'blocked':      # a van that is already waiting does not repeat the event
                    self.log('unreachable', f'Van {van.id}: route to destination unavailable', truck_id=van.id)
                leg['stamp'] = None
                if van.job and van.job['kind'] == 'tour':       # re-plan the remaining stops from this very node
                    res = self.tour_recover(van)
                    if res == 'go':
                        kind, pi = van.job['stops'][van.job['k']]
                        zone = van.job['pairs'][pi]['src' if kind == 'pick' else 'dst']
                        leg['target'], move['destination'] = self.w.zone_nodes[zone], zone
                        van.waiting = False
                        self.advance(van)
                    elif res == 'wait':
                        van.status = 'blocked'
                    return
                if move['action'] in ('reposition', 'return') and not van.cargo:
                    self.abort_job(van)
                elif self.divert(van):
                    self.advance(van)
                else:
                    van.status = 'blocked'
                return
            if route['edge_ids'] != leg['plan'][leg['at']:]:
                self.replans += 1
                self.log('replan', f'Van {van.id}: route recalculated', truck_id=van.id)
            leg['plan'], leg['at'], leg['stamp'] = route['edge_ids'], 0, stamp
            van.status = 'to_pickup' if move['action'] == 'reposition' else move['action']
        eid = leg['plan'][leg['at']]
        a, b = self.net.edges[eid]
        data = self.net.graph[a][b]
        minutes = self.net.edge_minutes(eid, self.rt(self.now), self.c.speed_kmh)
        coords = data['coordinates']
        van.edge = (coords, self.now, self.now + minutes, data['road_id'])
        move['path'].extend(coords[1:])
        move['roads'].append(data['road_id'])
        move['segments'].append(dict(departure=round(self.now, 3), arrival=round(self.now + minutes, 3), path=coords))
        self.push(self.now + minutes, P_VAN, 'node', van, b, data['km'], minutes, move)

    def on_node(self, van, node, km, minutes, move):
        van.node = node
        van.km += km
        van.minutes += minutes
        move['distance_km'] += km
        van.leg['at'] += 1
        self.advance(van)

    def wake_waiting(self):
        for van in self.vans:
            if van.waiting and van.leg:
                van.waiting = False
                van.leg['stamp'] = None
                self.advance(van)

    def abort_job(self, van):
        job = van.job
        if job:
            for s in self.scooters:      # every reservation of this van, including tour top-ups
                if s.reserved == van.id:
                    s.reserved = None
            job['ids'] = []
        van.zone = self.nearest_zone(van.node)
        van.job, van.edge, van.leg, van.waiting = None, None, None, False
        van.status = 'idle'
        self.request_decision(self.now + 1)
        self.retry_diversions()     # the peer's incoming quantity is released: a blocked loaded van may use it

    def retry_diversions(self):
        """Blocked loaded single-job vans look for a justified reachable destination again (no event when none).
        Called when incoming/stock/targets may have changed; tours keep their fixed stops and just wait."""
        for van in self.vans:
            if van.waiting and van.status == 'blocked' and van.leg and self.divert(van):
                self.advance(van)

    def incoming_by_zone(self, exclude=None):
        """Units already assigned to arrive per zone (single jobs by destination, tours by their pending drops)."""
        incoming = [0] * self.n
        for v in self.vans:
            if v is exclude or not v.job:
                continue
            if v.job['kind'] == 'tour':
                for kind, pi in v.job['stops'][v.job['k']:]:
                    if kind == 'drop':
                        incoming[v.job['pairs'][pi]['dst']] += v.job['pairs'][pi]['qty']
            elif v.job['kind'] != 'collect':
                incoming[v.job['dst']] += v.job['qty']
        return incoming

    def divert(self, van):
        """A loaded van cannot reach its destination: deliver the same cargo to another reachable zone that
        still has a deficit (fastest one). Units never teleport: the route must exist now. No such zone -> wait.
        Collected (low) units only go to the depot, so they are never diverted."""
        job, leg = van.job, van.leg
        if not job or job['kind'] in ('collect', 'tour') or not van.cargo:   # a tour's stops are fixed: it waits
            return False
        incoming = self.incoming_by_zone(exclude=van)
        targets = self.active_targets(self.now)
        best = None
        for z in range(self.n):
            if z == job['dst']:
                continue
            have = sum(1 for s in self.zone_scooters[z] if s.reserved is None and self.usable(s)) + incoming[z]
            if targets[z] - have <= 0:
                continue
            route = self.net.route(van.node, self.w.zone_nodes[z], self.rt(self.now), self.c.speed_kmh)
            if route is not None and (best is None or (route['minutes'], z) < best[:2]):
                best = (route['minutes'], z)
        if best is None:
            return False
        old, new = job['dst'], best[1]
        job['dst'] = new
        leg['target'], leg['stamp'] = self.w.zone_nodes[new], None
        leg['move']['destination'] = new
        self.log('diverted', f'Van {van.id}: zone {old} unreachable, cargo ({len(van.cargo)}) redirected to zone {new}',
                 truck_id=van.id)
        van.waiting = False
        return True

    def nearest_zone(self, node):
        if node in self.w.zone_nodes:
            return self.w.zone_nodes.index(node)
        x, y = self.w.graph['nodes'][node]
        return min(range(self.n), key=lambda z: (self.w.graph['nodes'][self.w.zone_nodes[z]][0] - x) ** 2 +
                   ((self.w.graph['nodes'][self.w.zone_nodes[z]][1] - y) * 1.4) ** 2)

    def idle_vans(self):
        return [v for v in self.vans if v.job is None and v.leg is None and v.status == 'idle']

    def service(self, van, quantity, callback, pick=None):
        van.status = 'service'
        minutes = self.c.stop_minutes + self.c.handling_minutes * quantity
        van.service = (self.now, self.now + minutes)
        van.service_token += 1
        van.service_pick, van.service_cb = pick, callback
        self.push(self.now + minutes, P_VAN, 'service_done', van, callback, van.service_token)

    def on_service_done(self, van, callback, token=None):
        if token is not None and token != van.service_token:
            return                                       # the service was rescheduled
        van.minutes += van.service[1] - van.service[0]   # counted only once actually elapsed
        van.service = van.service_pick = None
        callback()

    def shrink_service(self, van):
        """A client rented a unit reserved by a van that is loading right now. Work already done stays charged
        (the clock never goes back); the remaining handling is rescheduled for the units that are still there
        (replacements from other free units are taken now). Never extends a service."""
        if not van.service or van.service_pick is None or not van.job:
            return
        c, job = self.c, van.job
        if job['kind'] == 'tour':
            for p in van.service_pick:
                if p['qty'] > 0:
                    self.tour_check_pick(van, p)
            qty = sum(max(0, p['qty']) for p in van.service_pick)
        else:
            ids = [s for s in job['ids'] if s.where == 'zone' and s.zone == job['src'] and s.reserved == van.id]
            if len(ids) < job['qty']:
                pool = [s for s in self.zone_scooters[job['src']] if s.reserved is None and (
                    self.is_low(s) if job['kind'] == 'collect' else self.usable(s))]
                pool.sort(key=lambda s: (s.soc, s.id) if job['kind'] == 'collect' else (-s.soc, s.id))
                extra = pool[:job['qty'] - len(ids)]
                for s in extra:
                    s.reserved = van.id
                ids += extra
            job['ids'] = ids
            qty = len(ids)
        t0, t1 = van.service
        end = max(self.now, t0 + c.stop_minutes + c.handling_minutes * qty)
        if end < t1 - 1e-9:
            van.service = (t0, end)
            van.service_token += 1
            self.push(end, P_VAN, 'service_done', van, van.service_cb, van.service_token)

    def begin_job(self, van, job):
        """Reserve units and start moving. Returns False (nothing reserved) if infeasible."""
        kind, src, q = job['kind'], job['src'], job['qty']
        if kind == 'deploy':
            ids = [s for s in self.depot_ready if s.reserved is None][:q]
        else:
            pool = [s for s in self.zone_scooters[src] if s.reserved is None]
            if kind == 'collect':
                pool = sorted((s for s in pool if self.is_low(s)), key=lambda s: (s.soc, s.id))
            else:
                pool = sorted((s for s in pool if self.usable(s)), key=lambda s: (-s.soc, s.id))
            ids = pool[:q]
        if len(ids) < q:
            return False
        src_node = self.w.zone_nodes[src]
        if self.net.route(van.node, src_node, self.rt(self.now), self.c.speed_kmh) is None:
            self.blocked.add(('node', van.node, src))
            self.log('unreachable', f'Van {van.id}: zone {src} unreachable, job not assigned', truck_id=van.id)
            return False
        if self.net.route(src_node, self.w.zone_nodes[job['dst']], self.rt(self.now), self.c.speed_kmh) is None:
            self.blocked.add(('zone', src, job['dst']))      # the destination is cut off now: no empty drive for it
            self.log('unreachable', f'Van {van.id}: route {src}→{job["dst"]} unavailable, job not assigned',
                     truck_id=van.id)
            return False
        for s in ids:
            s.reserved = van.id
        job['ids'] = ids
        van.job = job
        self.start_leg(van, src_node, 'reposition', van.zone, src, 0, lambda: self.at_source(van))
        return True

    def at_source(self, van):
        van.zone = van.job['src']
        # revalidate quantity and route BEFORE charging service time; clients keep access until the physical pickup
        if self.revalidate(van):
            self.service(van, van.job['qty'], lambda: self.picked(van), pick=True)

    def revalidate(self, van):
        """Check the route to the destination and the units still available at the source.
        Returns False (job released, nothing loaded) if the job cannot proceed; may clamp the quantity."""
        job = van.job
        dst_node = self.w.zone_nodes[job['dst']]
        if self.net.route(van.node, dst_node, self.rt(self.now), self.c.speed_kmh) is None:
            self.blocked.add(('zone', job['src'], job['dst']))
            self.log('unreachable', f'Van {van.id}: route {job["src"]}→{job["dst"]} unavailable', truck_id=van.id)
            self.abort_job(van)
            return False
        if job['kind'] != 'deploy':
            ids = [s for s in job['ids'] if s.where == 'zone' and s.zone == job['src'] and s.reserved == van.id]
            if len(ids) < job['qty']:   # clients rented some units meanwhile: top up, else clamp
                pool = [s for s in self.zone_scooters[job['src']] if s.reserved is None and (
                    self.is_low(s) if job['kind'] == 'collect' else self.usable(s))]
                pool.sort(key=lambda s: (s.soc, s.id) if job['kind'] == 'collect' else (-s.soc, s.id))
                ids += pool[:job['qty'] - len(ids)]
                for s in ids:
                    s.reserved = van.id
            job['ids'] = ids
            if not ids:
                self.log('job_released', f'Van {van.id}: in zone {job["src"]} no scooters available for pickup',
                         truck_id=van.id)
                self.abort_job(van)
                return False
            if len(ids) < job['qty']:
                self.log('job_clamped', f'Van {van.id}: loaded {len(ids)} of {job["qty"]}', truck_id=van.id)
                job['qty'] = len(ids)
        return True

    def picked(self, van):
        job = van.job
        if not self.revalidate(van):   # clients may have rented units during the service
            return
        for s in job['ids']:
            if job['kind'] == 'deploy':
                self.depot_ready.remove(s)
                self.releases.append(dict(minute=round(self.now, 3), id=s.id, soc=s.soc, truck_id=van.id))
            else:
                self.zone_scooters[job['src']].remove(s)
            s.where, s.zone, s.reserved = 'van', None, None
            van.cargo.append(s)
            if job['kind'] == 'collect':
                self.maint[job['src']] += 1
        van.stops.append(dict(minute=round(self.now, 3), zone=job['src'], action='pickup',
                              quantity=job['qty'], job=job['kind']))
        self.start_leg(van, self.w.zone_nodes[job['dst']], job['kind'], job['src'], job['dst'], job['qty'],
                       lambda: self.at_dest(van))

    def at_dest(self, van):
        van.zone = van.job['dst']
        self.service(van, len(van.cargo), lambda: self.dropped(van))

    def dropped(self, van):
        job = van.job
        for s in van.cargo:
            if job['kind'] == 'collect':
                self.depot_enter(s)
            else:
                s.where, s.zone = 'zone', job['dst']
                self.zone_scooters[job['dst']].append(s)
                self.restore(job['dst'], s)
        q = len(van.cargo)
        van.cargo = []
        van.stops.append(dict(minute=round(self.now, 3), zone=job['dst'], action='dropoff',
                              quantity=q, job=job['kind']))
        van.finished_at = self.now
        if job['kind'] == 'collect':
            van.collected += q
            self.collected += q
        else:
            van.delivered += q
            if job['kind'] == 'deploy':
                self.deployed += q
            else:
                self.relocated += q
        van.job, van.status = None, 'idle'
        self.request_decision()


    # ---- multistop outings (task mode, optional) -------------------------------------------
    def reachable(self, origin_node, zone):
        return origin_node == self.w.zone_nodes[zone] or self.net.route(
            origin_node, self.w.zone_nodes[zone], self.rt(self.now), self.c.speed_kmh) is not None

    def tour_pair_block(self, van, p):
        """None if the pair is serviceable by this van now; else the typed key to remember: ('node', van node, src)
        when only the van's position cannot reach the source (other vans may still serve it), ('zone', src, dst)
        when the source itself cannot reach the destination (no van can)."""
        if not self.reachable(self.w.zone_nodes[p['src']], p['dst']):
            return ('zone', p['src'], p['dst'])
        if not self.reachable(van.node, p['src']):
            return ('node', van.node, p['src'])
        return None

    def begin_tour(self, van, tour):
        """Reserve the units of the pickups that are reachable NOW (soft reservations) and start driving.
        A pair whose source or delivery is already cut off under the observed closures is not reserved or loaded:
        it is dropped from the outing and its (src, dst) is remembered until the closed set changes."""
        pairs = [dict(p) for p in tour['pairs']]
        alive = []
        for i, p in enumerate(pairs):
            key = self.tour_pair_block(van, p)
            if key is None:
                alive.append(i)
            else:
                self.blocked.add(key)       # van/node-specific when only THIS van cannot reach the source
                self.log('unreachable', f'Van {van.id}: pair {p["src"]}→{p["dst"]} unreachable, not loaded',
                         truck_id=van.id)
                p['qty'], p['ids'] = 0, []
        stops = [tuple(x) for x in tour['stops'] if x[1] in alive]
        if len(alive) < len(pairs):
            self.request_decision(self.now + 1)     # replan the dropped pairs (another van may serve them)
        if not stops:
            return False
        taken, ok = [], True
        for i in alive:
            p = pairs[i]
            pool = sorted((s for s in self.zone_scooters[p['src']] if s.reserved is None and self.usable(s)),
                          key=lambda s: (-s.soc, s.id))[:p['qty']]
            if len(pool) < p['qty']:
                ok = False
                break
            for s in pool:
                s.reserved = van.id
            p['ids'] = pool
            taken += pool
        if not ok:
            for s in taken:
                s.reserved = None
            return False
        for p in pairs:
            p.setdefault('ids', [])
            p['loaded'] = False
        van.job = dict(kind='tour', pairs=pairs, stops=stops, k=0, ids=taken,
                       src=pairs[alive[0]]['src'], dst=pairs[alive[-1]]['dst'], qty=sum(p['qty'] for p in pairs))
        self.tour_next(van)
        return True

    def tour_valid_stops(self, van):
        """Remaining stops that may be executed now: drops of loaded pairs, pickups that still fit in the van."""
        job, out = van.job, []
        for m in range(job['k'], len(job['stops'])):
            kind, pi = job['stops'][m]
            p = job['pairs'][pi]
            if p['qty'] <= 0:
                continue
            if kind == 'drop' and p['loaded']:
                out.append(m)
            elif kind == 'pick' and not p['loaded'] and self.tour_profile_ok(
                    van, [job['stops'][m]] + job['stops'][job['k']:m] + job['stops'][m + 1:]):
                out.append(m)               # only if the REMAINING order, started with this pickup, never overloads
        return out

    def tour_profile_ok(self, van, order):
        """Simulate the load of the van over `order` from the units actually aboard: a pickup adds its quantity, a drop
        unloads everything aboard destined to that zone (aggregated per destination). True if never above capacity.
        Conservative: it assumes every drop in the order can be reached."""
        job, aboard = van.job, {}
        for s in van.cargo:
            aboard[van.dest[s.id]] = aboard.get(van.dest[s.id], 0) + 1
        load = len(van.cargo)
        for kind, pi in order:
            p = job['pairs'][pi]
            if p['qty'] <= 0 or kind == 'pick' and p['loaded']:
                continue
            if kind == 'pick':
                load += p['qty']
                aboard[p['dst']] = aboard.get(p['dst'], 0) + p['qty']
                if load > self.c.capacity:
                    return False
            else:
                load -= aboard.pop(p['dst'], 0)
        return True

    def tour_postpone_or_clamp_commit(self, van, group):
        """Last line of defence at loading time: never exceed the capacity, clamp the units that do not fit."""
        free = self.c.capacity - len(van.cargo)
        for q in group:
            take = max(0, min(q['qty'], free))
            for s in q['ids'][take:]:
                if s.reserved == van.id:
                    s.reserved = None
            q['ids'], free = q['ids'][:take], free - take
            if take < q['qty']:
                self.log('job_clamped', f'Van {van.id}: loaded within capacity: {take} of {q["qty"]}', truck_id=van.id)
            q['qty'] = take

    def tour_postpone_or_clamp(self, van, group):
        """The pickups of this zone do not fit in the free capacity (ONE shared budget for the whole group).
        First choice: move them (with their drops) to the end of the outing, once, after the drops have freed room;
        otherwise load only what fits: the quantity of the pairs is clamped in order, surplus units are released."""
        job, c = van.job, self.c
        free = c.capacity - len(van.cargo)
        movable = [q for q in group if not q.get('postponed')]
        if movable and any(pi_p['loaded'] for pi_p in job['pairs']):
            for q in movable:
                q['postponed'] = True
                idx = job['pairs'].index(q)
                tail = [x for x in job['stops'][job['k']:] if x[1] == idx]
                job['stops'][job['k']:] = [x for x in job['stops'][job['k']:] if x[1] != idx]
                job['stops'].extend(tail)               # pickup and then its drop, at the end
            self.log('tour_pick_postponed', f'Van {van.id}: pickup in zone {group[0]["src"]} postponed (no capacity)',
                     truck_id=van.id)
            return
        for q in group:
            take = max(0, min(q['qty'], free))
            for s in q['ids'][take:]:
                if s.reserved == van.id:
                    s.reserved = None
            q['ids'], free = q['ids'][:take], free - take
            if take < q['qty']:
                self.log('job_clamped', f'Van {van.id}: loaded within capacity: {take} of {q["qty"]}', truck_id=van.id)
            q['qty'] = take

    def tour_recover(self, van):
        """The next stop of the outing cannot be reached from the node where the van physically stands.
        1) pickups not loaded yet whose source/delivery is cut are cancelled (reservations released);
        2) otherwise the next reachable valid stop is moved to the front of the remaining stops (nearest first);
        3) none reachable: 'abort' when the van is empty, else 'wait' (cargo is never dumped or teleported).
        Returns 'go' (job['stops'][k] is now the target), 'abort' or 'wait'."""
        job = van.job
        for p in job['pairs']:
            key = self.tour_pair_block(van, p) if p['qty'] > 0 and not p['loaded'] else None
            if key is not None:
                for s in p['ids']:
                    if s.reserved == van.id:
                        s.reserved = None
                self.blocked.add(key)
                self.log('tour_pair_cancelled', f'Van {van.id}: pair {p["src"]}→{p["dst"]} cancelled (unreachable)',
                         truck_id=van.id)
                p['qty'], p['ids'] = 0, []
        best = None
        for m in self.tour_valid_stops(van):
            kind, pi = job['stops'][m]
            zone = job['pairs'][pi]['src' if kind == 'pick' else 'dst']
            if van.node == self.w.zone_nodes[zone]:
                best = (0.0, m)
                break
            route = self.net.route(van.node, self.w.zone_nodes[zone], self.rt(self.now), self.c.speed_kmh)
            if route is not None and (best is None or (route['minutes'], m) < best):
                best = (route['minutes'], m)
        if best is not None:
            job['stops'].insert(job['k'], job['stops'].pop(best[1]))
            return 'go'
        if not van.cargo:
            self.abort_job(van)
            return 'abort'
        return 'wait'

    def tour_next(self, van):
        job = van.job
        while job['k'] < len(job['stops']):
            kind, pi = job['stops'][job['k']]
            p = job['pairs'][pi]
            if p['qty'] <= 0:               # pair cancelled by revalidation
                job['k'] += 1
                continue
            zone = p['src'] if kind == 'pick' else p['dst']
            if not self.reachable(van.node, zone):
                res = self.tour_recover(van)
                if res == 'abort':
                    return
                if res == 'wait':
                    self.tour_wait(van)
                    return
                continue                    # re-read the (reordered) next stop
            if van.node == self.w.zone_nodes[zone]:
                self.tour_arrive(van)
                return
            self.start_leg(van, self.w.zone_nodes[zone], 'relocate' if van.cargo else 'reposition', van.zone, zone,
                           len(van.cargo), lambda: self.tour_arrive(van), force=True)
            return
        van.job, van.status = None, 'idle'
        self.request_decision()

    def tour_wait(self, van):
        """Loaded and nothing reachable: wait at this node; a reopening wakes the van through the leg below."""
        job = van.job
        kind, pi = job['stops'][job['k']]
        zone = job['pairs'][pi]['src' if kind == 'pick' else 'dst']
        self.start_leg(van, self.w.zone_nodes[zone], 'relocate', van.zone, zone, len(van.cargo),
                       lambda: self.tour_arrive(van), force=True)

    def tour_arrive(self, van):
        job = van.job
        kind, pi = job['stops'][job['k']]
        p = job['pairs'][pi]
        if kind == 'pick':
            van.zone = p['src']
            group = []                      # consecutive pickups in the same zone share one stop
            for k2, pj in job['stops'][job['k']:]:
                if k2 != 'pick' or job['pairs'][pj]['src'] != p['src']:
                    break
                group.append(job['pairs'][pj])
            live = [q for q in group if self.tour_check_pick(van, q)]
            if not live:
                job['k'] += len(group)
                self.tour_next(van)
                return
            if sum(q['qty'] for q in live) > self.c.capacity - len(van.cargo):    # one shared budget, before the service
                before = list(job['stops'])
                self.tour_postpone_or_clamp(van, live)
                if job['stops'] != before:
                    self.tour_next(van)             # postponed: the next stop of the (re-ordered) outing
                    return
                live = [q for q in live if q['qty'] > 0]
                if not live:
                    job['k'] += len(group)
                    self.tour_next(van)
                    return
            self.service(van, sum(q['qty'] for q in live), lambda: self.tour_picked(van, group), pick=live)
        else:
            van.zone = p['dst']
            units = [s for s in van.cargo if van.dest.get(s.id) == p['dst']]
            if not units:
                job['k'] += 1
                self.tour_next(van)
                return
            self.service(van, len(units), lambda: self.tour_dropped(van, p))

    def tour_check_pick(self, van, p):
        """Revalidate the units of a pickup (clients may have taken some): top up, clamp or cancel the pair."""
        ids = [s for s in p['ids'] if s.where == 'zone' and s.zone == p['src'] and s.reserved == van.id]
        if len(ids) < p['qty']:
            pool = sorted((s for s in self.zone_scooters[p['src']] if s.reserved is None and self.usable(s)),
                          key=lambda s: (-s.soc, s.id))
            extra = pool[:p['qty'] - len(ids)]
            for s in extra:
                s.reserved = van.id
            ids += extra
        p['ids'] = ids
        if not ids:
            self.log('job_released', f'Van {van.id}: in zone {p["src"]} no scooters available for pickup', truck_id=van.id)
            p['qty'] = 0
            return False
        if len(ids) < p['qty']:
            self.log('job_clamped', f'Van {van.id}: loaded {len(ids)} of {p["qty"]}', truck_id=van.id)
            p['qty'] = len(ids)
        return True

    def tour_picked(self, van, group):
        total = 0
        live = [p for p in group if p['qty'] > 0 and self.tour_check_pick(van, p)]   # revalidate after the service
        if sum(p['qty'] for p in live) > self.c.capacity - len(van.cargo):           # capacity at the physical commit
            self.tour_postpone_or_clamp_commit(van, live)
        for p in live:
            if p['qty'] <= 0:
                continue
            for s in p['ids']:
                self.zone_scooters[p['src']].remove(s)
                s.where, s.zone, s.reserved = 'van', None, None
                van.cargo.append(s)
                van.dest[s.id] = p['dst']
            total += len(p['ids'])
            p['loaded'] = True
        if len(van.cargo) > self.c.capacity:
            self.violations += 1
        if total:
            van.stops.append(dict(minute=round(self.now, 3), zone=group[0]['src'], action='pickup', quantity=total,
                                  job='relocate'))
        van.job['k'] += len(group)
        self.tour_next(van)

    def tour_dropped(self, van, p):
        units = [s for s in van.cargo if van.dest.get(s.id) == p['dst']]
        for s in units:
            s.where, s.zone = 'zone', p['dst']
            self.zone_scooters[p['dst']].append(s)
            del van.dest[s.id]
        van.cargo = [s for s in van.cargo if s not in units]
        van.stops.append(dict(minute=round(self.now, 3), zone=p['dst'], action='dropoff', quantity=len(units),
                              job='relocate'))
        van.finished_at = self.now
        van.delivered += len(units)
        self.relocated += len(units)
        van.job['k'] += 1
        self.tour_next(van)

    def plan_tours(self, idle, surplus, deficit):
        """Insertion planner for multistop outings. The order of candidate (src, dst) pairs is the decision
        variable (greedy: priority order, SA: swap/insert neighbourhood); each pair is inserted, with its
        pickup before its drop, at the cheapest feasible position of a van's outing (capacity at every stop,
        time before the horizon). The same decoder serves greedy and SA."""
        c, n, dist = self.c, self.n, self.w.distances
        limit = self.w.horizon - self.now
        vans = {v.id: v for v in idle}
        mult = c.van_cost_multiplier
        svc = c.stop_minutes

        def priority_pairs():
            pairs = [(s, d) for s in range(n) if surplus[s] for d in range(n)
                     if deficit[d] and s != d and dist[s][d] is not None]
            anchor = idle[0].zone
            pairs.sort(key=lambda p: (-max(1, min(surplus[p[0]], deficit[p[1]], c.capacity)) /
                                      ((dist[anchor][p[0]] if dist[anchor][p[0]] is not None else 1e9) + dist[p[0]][p[1]] + 0.5), p))
            return pairs

        def decode(order):
            sur, dfc = list(surplus), list(deficit)
            tours = {v: dict(stops=[], pairs=[], km=0.0, serv=0.0) for v in vans}
            for s, d in order:
                q = min(sur[s], dfc[d], c.capacity)
                if q <= 0 or ('zone', s, d) in self.blocked:
                    continue
                best = None
                for v, t in tours.items():
                    if len(t['pairs']) >= c.tour_pairs:
                        continue
                    stops, zones = t['stops'], [vans[v].zone] + [t['pairs'][pi]['src' if k == 'pick' else 'dst']
                                                                 for k, pi in t['stops']]
                    m = len(stops)
                    load, loads = 0, []
                    for k, pi in stops:
                        load += t['pairs'][pi]['qty'] if k == 'pick' else -t['pairs'][pi]['qty']
                        loads.append(load)
                    for i in range(m + 1):          # pickup goes before stop i
                        prev = zones[i]
                        origin = vans[v].node if i == 0 else self.w.zone_nodes[prev]
                        if ('node', origin, s) in self.blocked or dist[prev][s] is None:
                            continue
                        nxt = zones[i + 1] if i < m else None
                        peak = loads[i - 1] if i else 0
                        for j in range(i, m + 1):    # drop goes before stop j (after the pickup)
                            if j > i:
                                peak = max(peak, loads[j - 1])
                            if peak + q > c.capacity:
                                break
                            if j == i:
                                legs = [dist[prev][s], dist[s][d]] + ([dist[d][nxt]] if nxt is not None else [])
                                old = [dist[prev][nxt]] if nxt is not None else []
                            else:
                                z = zones[j]
                                after = zones[j + 1] if j < m else None
                                legs = [dist[prev][s], dist[s][nxt], dist[z][d]] + ([dist[d][after]] if after is not None else [])
                                old = [dist[prev][nxt]] + ([dist[z][after]] if after is not None else [])
                            if None in legs or None in old:
                                continue
                            dk = sum(legs) - sum(old)
                            extra = 2 * svc + 2 * c.handling_minutes * q
                            total = self.minutes_for(max(0.0, t['km'] + dk)) + t['serv'] + extra
                            dt = total - (self.minutes_for(t['km']) + t['serv'])
                            if total <= limit and (best is None or (dt, total) < best[:2]):
                                best = (dt, total, v, i, j, dk)
                if best is None:
                    continue
                _, _, v, i, j, dk = best
                t = tours[v]
                pi = len(t['pairs'])
                t['pairs'].append(dict(src=s, dst=d, qty=q))
                t['stops'].insert(i, ('pick', pi))
                t['stops'].insert(j + 1, ('drop', pi))
                t['km'] += dk
                t['serv'] += 2 * svc + 2 * c.handling_minutes * q
                sur[s] -= q
                dfc[d] -= q
            score, longest, units = 0.0, 0.0, 0
            for v, t in tours.items():
                if not t['pairs']:
                    continue
                mins = self.minutes_for(t['km']) + t['serv']
                longest = max(longest, mins)
                u = sum(p['qty'] for p in t['pairs'])
                units += u
                score += u * self.unit_value - mult * (c.van_km_cost * t['km'] + c.van_minute_cost * mins)
            return tours, score - c.makespan_weight * longest, units

        pairs = priority_pairs()
        order = []
        for s, d in pairs[:c.max_candidates]:
            copies = math.ceil(min(surplus[s], deficit[d]) / c.capacity)
            order.extend([(s, d)] * min(copies, len(idle) * c.tour_pairs))
        order = order[:c.max_candidates]
        best_tours, best_score, units = decode(order)
        if c.method == 'sa' and len(order) > 1 and best_score > 0:
            rng = random.Random(f'{c.seed}:{self.epoch}')
            scale = abs(best_score - units * self.unit_value)
            current, score, temperature = order[:], best_score, max(1.0, scale * 0.05)
            for _ in range(c.iterations):
                cand = current[:]
                i, j = rng.sample(range(len(cand)), 2)
                if rng.random() < 0.5:
                    cand[i], cand[j] = cand[j], cand[i]
                else:
                    cand.insert(j, cand.pop(i))
                tours, cand_score, cu = decode(cand)
                if cand_score >= score or rng.random() < math.exp(max(-700, (cand_score - score) / temperature)):
                    current, score = cand, cand_score
                if cand_score > best_score:
                    best_tours, best_score = tours, cand_score
                temperature = cool(temperature)
        if best_score <= 0:
            return {}
        return {v: [dict(kind='tour', pairs=t['pairs'], stops=t['stops'])] for v, t in best_tours.items() if t['pairs']}

    # ---- planning ------------------------------------------------------------------
    def on_decide(self):
        self.decide_times.discard(self.now)
        self.targets = self.active_targets(self.now)
        if self.c.method != 'none':
            self.retry_diversions()     # deficits may have appeared (rentals, new targets) while a van was waiting
        idle = self.idle_vans()
        if self.c.method == 'none' or not idle:
            return
        self.epoch += 1
        plan = self.plan(idle)
        for van in idle:
            jobs = plan.get(van.id, [])
            if jobs:
                job = jobs[0]
                if not (self.begin_tour(van, job) if job['kind'] == 'tour' else self.begin_job(van, dict(job))):
                    self.request_decision(self.now + 1)  # try another candidate shortly
            elif self.return_enabled and self.w.horizon - self.now <= self.c.return_window:
                self.maybe_return(van)

    def maybe_return(self, van):
        """Soft return: go to the depot only if the terminal-penalty saving exceeds the actual cost.

        Leaving the van here costs return_weight * C at the horizon; driving now costs C. The delta
        (return_weight - 1) * C must be positive, and the van must be able to arrive before the horizon.
        Never forced: with return_weight <= 1 or no time left the van simply stays."""
        c, w = self.c, self.w
        depot_node = w.zone_nodes[w.depot]
        if van.node == depot_node:
            return
        route = self.net.route(van.node, depot_node, self.rt(self.now), c.speed_kmh)
        if route is None or self.now + route['minutes'] > w.horizon:
            return
        cost = c.van_cost_multiplier * (c.van_km_cost * route['distance_km'] + c.van_minute_cost * route['minutes'])
        if (c.return_weight - 1) * cost <= 0:
            return
        origin = van.zone
        self.start_leg(van, depot_node, 'return', origin, w.depot, 0, lambda: self.at_depot(van))

    def at_depot(self, van):
        van.zone, van.status = self.w.depot, 'idle'
        van.stops.append(dict(minute=round(self.now, 3), zone=self.w.depot, action='return', quantity=0, job='return'))
        self.request_decision()

    def active_forecast(self, minute):
        if not self.w.forecast_schedule:
            return None
        out = self.w.forecast_schedule[0][1]
        for t, values in self.w.forecast_schedule:
            if t <= minute:
                out = values
        return out

    def gain(self, kind, s, d, q, st, forecast):
        """Planning benefit of a job. With a training forecast it is bounded by expected rides
        (marginal served rides); without it a flat per-unit value is used (task mode and legacy targets).
        Collecting has value only for charging/redeployment demand (`need`), never for emptying a zone."""
        if forecast is None:
            return self.unit_value * (min(q, st['need']) if kind == 'collect' else q)
        # By default every unserved customer has the same penalty, irrespective of battery cause.
        uv = self.unit_value + (self.c.empty_penalty if self.c.mode == 'operations' else 0)

        def served(have, expected):
            return min(have, expected)
        if kind == 'collect':
            return self.unit_value * min(q, st['need'])
        h = st['have']
        value = uv * (served(h[d] + q, forecast[d]) - served(h[d], forecast[d]))
        if kind == 'relocate':
            value -= uv * (served(h[s], forecast[s]) - served(h[s] - q, forecast[s]))
        if self.c.mode == 'operations' and self.c.battery and self.c.energy_penalty != self.c.empty_penalty:
            # The final objective penalises energy/maintenance refusals as well as lost revenue.
            # Approximate their marginal reduction with the same training-only demand window.
            # Removing a flat unit is deliberately NOT credited: collect returns above.
            maintenance = st.get('maintenance', self.maint)

            def risk(z, available, replacements=0):
                energy_limited = st['low'][z] > 0 or maintenance[z] > replacements
                return max(0.0, forecast[z] - max(0, available)) if energy_limited else 0.0

            avoided = risk(d, h[d]) - risk(d, h[d] + q, q)
            if kind == 'relocate':
                avoided -= risk(s, h[s] - q) - risk(s, h[s])
            value += (self.c.energy_penalty - self.c.empty_penalty) * avoided
        return value

    def minutes_for(self, km):
        level = traffic_level(self.rt(self.now))
        return km / self.c.speed_kmh * 60 * (1 + 0.65 * (level - 1))

    def plan(self, idle):
        c, n = self.c, self.n
        targets = self.targets
        incoming = self.incoming_by_zone()
        surplus, deficit, low = [0] * n, [0] * n, [0] * n
        for z in range(n):
            free = [s for s in self.zone_scooters[z] if s.reserved is None]
            ok = sum(1 for s in free if self.usable(s))
            low[z] = len(free) - ok
            surplus[z] = max(0, min(ok, ok + incoming[z] - targets[z]))
            deficit[z] = max(0, targets[z] - ok - incoming[z])
        have = [0] * n
        for z in range(n):
            have[z] = sum(1 for s in self.zone_scooters[z] if s.reserved is None and self.usable(s)) + incoming[z]
        forecast = self.active_forecast(self.now)
        if c.mode == 'operations' and forecast is not None:
            # Rounding a forecast below 0.25 to zero must not erase a costly energy-service gap.
            # A scooter is indivisible; the gain still uses fractional expected demand, not ceil().
            for z in range(n):
                if c.empty_penalty > 0 or (c.battery and (low[z] or self.maint[z])):
                    deficit[z] = max(deficit[z], math.ceil(max(0, forecast[z] - have[z])))
        ready = sum(1 for s in self.depot_ready if s.reserved is None)
        pipeline = ready + len(self.depot_charging) + len(self.depot_wait) + sum(
            v.job['qty'] for v in self.vans if v.job and v.job['kind'] == 'collect')
        need = max(0, sum(deficit) - sum(surplus) - pipeline) if c.battery else 0
        limit = self.w.horizon - self.now
        if c.mode == 'operations':
            limit = min(limit, c.plan_minutes)
        depot, dist = self.w.depot, self.w.distances
        if c.multistop:
            return self.plan_tours(idle, surplus, deficit)
        pairs = [('relocate', s, d) for s in range(n) if surplus[s] for d in range(n) if deficit[d] and s != d]
        if ready:
            pairs += [('deploy', depot, d) for d in range(n) if deficit[d]]
        if need:
            # collect only if the unit can be charged AND redeployed to a deficit zone before the horizon
            ride = [dist[depot][d] for d in range(n) if deficit[d] and dist[depot][d] is not None]
            back = self.minutes_for(min(ride)) + 2 * c.stop_minutes if ride else math.inf
            for s_ in range(n):
                lows = [x.soc for x in self.zone_scooters[s_] if x.reserved is None and self.is_low(x)]
                if lows and dist[s_][depot] is not None:
                    charge = c.charge_minutes * (1 - sum(lows) / len(lows))
                    if self.now + self.minutes_for(dist[s_][depot]) + charge + back <= self.w.horizon:
                        pairs.append(('collect', s_, depot))
        pairs = [p for p in pairs if dist[p[1]][p[2]] is not None]
        state = dict(surplus=surplus, deficit=deficit, low=low, ready=ready, need=need,
                     maintenance=list(self.maint))
        vans = {v.id: v for v in idle}

        def room(kind, s, d, st):
            if kind == 'relocate':
                return min(st['surplus'][s], st['deficit'][d])
            if kind == 'deploy':
                return min(st['ready'], st['deficit'][d])
            return min(st['low'][s], st['need'])

        def take(kind, s, d, q, st):
            if kind == 'relocate':
                st['surplus'][s] -= q
                st['deficit'][d] -= q
            elif kind == 'deploy':
                st['ready'] -= q
                st['deficit'][d] -= q
            else:
                st['low'][s] -= q
                st['need'] = max(0, st['need'] - q)
                st['maintenance'][s] += q
            if kind != 'collect':
                st['maintenance'][d] = max(0, st['maintenance'][d] - q)

        def terminal(zone):
            km = dist[zone][depot]
            if km is None:
                return 0.0
            return c.return_weight * c.van_cost_multiplier * (
                c.van_km_cost * km + c.van_minute_cost * self.minutes_for(km))

        def decode(order):
            st = dict(surplus=list(surplus), deficit=list(deficit), low=list(low), ready=ready, need=need,
                      have=list(have), maintenance=list(self.maint))
            free = {v: 0.0 for v in vans}
            pos = {v: vans[v].zone for v in vans}
            count = {v: 0 for v in vans}
            plan, score = {v: [] for v in vans}, 0.0
            for kind, s, d in order:
                q = min(room(kind, s, d, st), c.capacity)
                if q <= 0:
                    continue
                best = None
                for v in vans:
                    first = dist[pos[v]][s]
                    origin_node = vans[v].node if count[v] == 0 else self.w.zone_nodes[pos[v]]
                    if count[v] >= c.max_jobs_per_van or first is None or ('node', origin_node, s) in self.blocked \
                            or ('zone', s, d) in self.blocked:
                        continue
                    km = first + dist[s][d]
                    work = self.minutes_for(km) + 2 * c.stop_minutes + 2 * c.handling_minutes * q
                    if free[v] + work <= limit and (best is None or free[v] + work < best[0]):
                        best = (free[v] + work, v, km, work)
                if best is None:
                    continue
                finish, v, km, work = best
                cost = c.van_cost_multiplier * (c.van_km_cost * km + c.van_minute_cost * work)
                net = self.gain(kind, s, d, q, st, forecast) - cost
                if c.mode == 'operations':
                    # Use the complete marginal score before rejecting/accepting the job.
                    net -= terminal(d) - terminal(pos[v])
                if net <= 0:           # uneconomic job: leave it out (empty plan stays possible)
                    continue
                take(kind, s, d, q, st)
                if kind != 'collect':
                    st['have'][d] += q
                    if kind == 'relocate':
                        st['have'][s] -= q
                free[v], pos[v] = finish, d
                count[v] += 1
                plan[v].append(dict(kind=kind, src=s, dst=d, qty=q))
                score += net
            if c.mode == 'task':
                score -= c.makespan_weight * max(free.values())
            return plan, score

        anchor = idle[0].zone

        def priority(p):
            q = max(1, min(room(p[0], p[1], p[2], state), c.capacity))
            km = (dist[anchor][p[1]] if dist[anchor][p[1]] is not None else 1e9) + dist[p[1]][p[2]]
            return (-q / (km + 0.5), km, p)

        pairs.sort(key=priority)
        order = []
        for p in pairs[:c.max_candidates]:
            copies = math.ceil(room(p[0], p[1], p[2], state) / c.capacity)
            order.extend([p] * min(copies, len(idle) * c.max_jobs_per_van))
        order = order[:c.max_candidates]
        best_plan, best_score = decode(order)
        if c.method == 'sa' and len(order) > 1 and best_score > 0:
            rng = random.Random(f'{c.seed}:{self.epoch}')
            # temperature follows the cost scale: in task mode the unit reward is a lexicographic constant
            units = sum(j['qty'] for jobs in best_plan.values() for j in jobs)
            scale = abs(best_score - units * self.unit_value) if c.mode == 'task' else abs(best_score)
            current, score, temperature = order[:], best_score, max(1.0, scale * 0.05)
            for _ in range(c.iterations):
                cand = current[:]
                i, j = rng.sample(range(len(cand)), 2)
                if rng.random() < 0.5:
                    cand[i], cand[j] = cand[j], cand[i]
                else:
                    cand.insert(j, cand.pop(i))
                plan, cand_score = decode(cand)
                if cand_score >= score or rng.random() < math.exp(max(-700, (cand_score - score) / temperature)):
                    current, score = cand, cand_score
                if cand_score > best_score:
                    best_plan, best_score = plan, cand_score
                temperature = cool(temperature)
        return best_plan if best_score > 0 else {}

    # ---- result ----------------------------------------------------------------------
    def remaining(self):
        return sum(max(0, self.targets[z] - sum(1 for s in self.zone_scooters[z] if self.usable(s)))
                   for z in range(self.n))

    def finish(self):
        c, w = self.c, self.w
        horizon = w.horizon
        self.targets = self.active_targets(horizon)
        for van in self.vans:  # partial progress of an unfinished edge
            if van.edge and van.edge[2] > horizon > van.edge[1]:
                _, t0, t1, _ = van.edge
                a, b = self.net.edges[van.leg['plan'][van.leg['at']]]
                km = self.net.graph[a][b]['km'] * (horizon - t0) / (t1 - t0)
                van.km += km
                van.minutes += horizon - t0
                van.leg['move']['distance_km'] += km
        for van in self.vans:
            if van.service and van.service[0] < horizon:
                van.minutes += min(horizon, van.service[1]) - van.service[0]
        for s in self.depot_charging:
            started, soc0 = s.charge_from
            span = c.charge_minutes * (1 - soc0)
            self.charging_cost += c.charge_cost * (1 - soc0) * (min(1, (horizon - started) / span) if span else 1)
        remaining = self.remaining()
        distance = sum(v.km for v in self.vans)
        minutes = sum(v.minutes for v in self.vans)
        van_cost = c.van_cost_multiplier * (c.van_km_cost * distance + c.van_minute_cost * minutes)
        profit = self.revenue - van_cost - self.charging_cost
        penalty = c.energy_penalty * (self.energy_blocked + self.maintenance_blocked)
        empty_penalty = c.empty_penalty * (self.empty_blocked - self.maintenance_blocked)
        service_penalty = penalty + empty_penalty
        ret = 0.0
        if c.method != 'none':
            for v in self.vans:
                route = self.net.route(v.node, w.zone_nodes[w.depot], self.rt(horizon), c.speed_kmh)
                km = route['distance_km'] if route else (w.distances[v.zone][w.depot] or 0)
                mins = route['minutes'] if route else self.minutes_for(km)
                ret += c.return_weight * c.van_cost_multiplier * (c.van_km_cost * km + c.van_minute_cost * mins)
        task = c.mode == 'task'
        completed = (remaining == 0 and not any(v.cargo for v in self.vans)) if task else None
        done_at = [v.finished_at for v in self.vans if v.finished_at is not None]
        makespan = (max(done_at) if done_at else 0.0) if completed else None
        last = self.snapshot(horizon)
        if self.frames and self.frames[-1]['minute'] == last['minute']:
            self.frames[-1] = last
        else:
            self.frames.append(last)
        requests = self.served + self.unserved

        def r(x):
            return round(x, 4)
        metrics = dict(requests=requests, served=self.served, unserved=self.unserved,
                       service_rate=r(self.served / requests) if requests else None,
                       empty_blocked=self.empty_blocked, energy_blocked=self.energy_blocked,
                       maintenance_blocked=self.maintenance_blocked,
                       initial_scooters=self.total, relocated=self.relocated, collected=self.collected,
                       deployed=self.deployed, charged=self.charged, distance_km=r(distance),
                       vehicle_minutes=r(minutes), constraint_violations=self.violations,
                       remaining_imbalance=remaining, completed=completed,
                       makespan_minutes=r(makespan) if makespan is not None else None, replans=self.replans,
                       revenue=r(self.revenue), van_cost=r(van_cost), charging_cost=r(self.charging_cost),
                       operating_profit=r(profit), energy_penalty=r(penalty), empty_penalty=r(empty_penalty),
                       service_penalty=r(service_penalty), terminal_return_cost=r(ret),
                       objective=r(profit - service_penalty - ret))
        sheets = [dict(truck_id=v.id, distance_km=r(v.km), vehicle_minutes=r(v.minutes), delivered=v.delivered,
                       collected=v.collected, finished_at=r(v.finished_at) if v.finished_at is not None else None,
                       stops=v.stops) for v in self.vans]
        return dict(metrics=metrics, frames=self.frames, moves=self.moves, customer_trips=self.customer_trips,
                    route_sheets=sheets, events=self.events,
                    initial_scooters=self.initial_audit, final_scooters=[self.audit(s, horizon) for s in self.scooters],
                    depot_releases=self.releases)


def interpolate(coords, fraction):
    lengths = [math.hypot(b[0] - a[0], (b[1] - a[1]) * 1.4) for a, b in zip(coords, coords[1:])]
    target = sum(lengths) * fraction
    for (a, b), length in zip(zip(coords, coords[1:]), lengths):
        if target <= length or length == 0:
            k = target / length if length else 0
            return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]
        target -= length
    return list(coords[-1])


def run_dispatch(world, config, closures=None):
    return Sim(world, config, list(closures or [])).run()


# ---- scenario construction from the prepared bundle ---------------------------------
PERIODS = {'full_day': (7, 31), 'morning': (7, 10), 'daytime': (10, 17), 'evening': (17, 22), 'night': (22, 7)}
NEXT = {'morning': 'daytime', 'daytime': 'evening', 'evening': 'night', 'night': 'morning'}
RESERVE = 15  # fully charged depot units, part of the fleet


def period_hours(start, end):
    span = end - start
    return span if span > 0 else span % 24


def hours(start, end):
    return [h % 24 for h in range(start, start + period_hours(start, end))]


def weights(bundle, kind, clock_hours):
    rows = bundle['profiles']['weekday'][kind]
    day = [sum(rows[h][z] for h in range(24)) / 24 for z in range(len(rows[0]))]
    window = [sum(rows[h][z] for h in clock_hours) / len(clock_hours) for z in range(len(day))]
    # 2% of the daily mean keeps zones from becoming impossible; training weeks only
    return [w + 0.02 * d for w, d in zip(window, day)]


def make_world(bundle, date, mode='task', period='morning', fleet_size=175, days=1, environment_seed=2026,
               reserve=RESERVE, battery=False, target_model='forecast'):
    """Build a deterministic World. Targets use training profiles only."""
    dates = bundle['dates']
    index = dates.index(date)
    base = dict(graph=bundle['graph'], zone_nodes=bundle['zone_nodes'], distances=bundle['distances'],
                depot=bundle['depot'])
    if mode == 'task':
        start, end = PERIODS[period]
        span = period_hours(start, end)
        rng = random.Random(f'{environment_seed}:{date}:{period}:stock')
        zones = list(range(len(bundle['zone_nodes'])))
        returns = weights(bundle, 'returns', hours(start, start + 3) if period == 'full_day' else hours(start, end))
        initial = [0] * len(zones)
        for z in rng.choices(zones, weights=returns, k=fleet_size):
            initial[z] += 1
        if period == 'full_day':
            target_schedule = []
            offset = 0
            for slot in ('morning', 'daytime', 'evening', 'night'):
                following = NEXT[slot]
                nxt = hours(*PERIODS[following])
                target_schedule.append((offset, largest_remainder(weights(bundle, 'pickups', nxt), fleet_size)))
                offset += period_hours(*PERIODS[slot]) * 60
        else:
            following = NEXT[period]
            nxt = hours(*PERIODS[following])
            targets = largest_remainder(weights(bundle, 'pickups', nxt), fleet_size)
            target_schedule = [(0, targets)]
        return World(initial=initial, target_schedule=target_schedule, horizon=span * 60, start_hour=start,
                     requests=[], **base)
    city = fleet_size - reserve
    initial = largest_remainder(bundle['initial'], city)
    schedule, forecast = [], []
    scale = fleet_size / bundle['manifest']['source_initial']
    rows = bundle['profiles']['weekday']['pickups']
    for k in range(24 * days):
        h = (7 + k) % 24
        window = hours(h + 1, h + 3)
        # expected pickups of the next two hours at fleet scale (training profile only)
        expected = [scale * sum(rows[x][z] for x in window) for z in range(len(rows[0]))]
        forecast.append((k * 60, expected))
        if target_model == 'forecast':   # rounded expectation plus a 0.25 safety buffer, no fleet-sum constraint
            schedule.append((k * 60, [int(e + 0.75) for e in expected]))
        elif target_model == 'fleet':    # legacy: spread the whole city fleet by expected demand every hour
            schedule.append((k * 60, largest_remainder(weights(bundle, 'pickups', window), city)))
        else:
            raise ValueError('Unknown target model')
    rng = random.Random(f'{environment_seed}:requests')
    keep = fleet_size / bundle['manifest']['source_initial']
    low, high = index * 1440, (index + days) * 1440
    requests = [[r[0], r[1] - low, r[2], r[3], r[4], r[5]] for r in bundle['requests']
                if low <= r[1] < high and rng.random() < keep]
    return World(initial=initial, target_schedule=schedule, horizon=1440 * days, requests=requests,
                 depot_stock=reserve, start_hour=7,
                 forecast_schedule=forecast if target_model == 'forecast' else None, **base)
