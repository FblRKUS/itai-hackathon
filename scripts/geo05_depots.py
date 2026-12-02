"""GEO-05: Isolated multi-depot experiment (1 depot vs 2 depots) on the post-OPT-03 model.

Does not modify production bundle, API/UI defaults, or backend/dispatch.py.
Selects model depot locations strictly from training weekday profiles (3-9 June 2024),
industrial land-use share (>= 0.1), and the directed road graph distances.
"""

from collections import deque
from itertools import combinations
import math
import random

from backend.dispatch import P_CHARGE, Sim, Van, cool, validate


def select_model_depots(bundle, min_industrial_share=0.1):
    """Select optimal 1-depot and 2-depot locations using training profiles and directed graph only."""
    zones = bundle['zones']
    dist = bundle['distances']
    n = len(zones)
    pickups = [sum(row[z] for row in bundle['profiles']['weekday']['pickups']) for z in range(n)]
    returns = [sum(row[z] for row in bundle['profiles']['weekday']['returns']) for z in range(n)]
    total_w = sum(pickups)
    candidates = [z for z in range(n) if zones[z]['properties']['industrial_share'] >= min_industrial_share]
    if len(candidates) < 2:
        raise ValueError('Need at least 2 industrial candidates')

    def rt_dist(d, z):
        a, b = dist[d][z], dist[z][d]
        return (a + b) if (a is not None and b is not None) else math.inf

    single = sorted(
        (sum(pickups[z] * rt_dist(d, z) for z in range(n)) / total_w, d)
        for d in candidates
    )
    pairs = sorted(
        (sum(pickups[z] * min(rt_dist(d1, z), rt_dist(d2, z)) for z in range(n)) / total_w, d1, d2)
        for d1, d2 in combinations(candidates, 2)
    )

    best1_km, best1 = single[0]
    best2_km, d1, d2 = pairs[0]
    w1 = sum(pickups[z] for z in range(n) if rt_dist(d1, z) <= rt_dist(d2, z))
    w2 = total_w - w1
    # Check robustness under returns and total activity weights
    total_ret = sum(returns)
    best2_ret = min(
        (sum(returns[z] * min(rt_dist(a, z), rt_dist(b, z)) for z in range(n)) / total_ret, a, b)
        for a, b in combinations(candidates, 2)
    )
    both = [p + r for p, r in zip(pickups, returns)]
    total_both = sum(both)
    best2_both = min(
        (sum(both[z] * min(rt_dist(a, z), rt_dist(b, z)) for z in range(n)) / total_both, a, b)
        for a, b in combinations(candidates, 2)
    )

    def zone_info(z):
        props = zones[z]['properties']
        return dict(
            zone=z,
            name=props['name'],
            industrial_share=round(props['industrial_share'], 4),
            service_point=props['service_point'],
            zone_node=bundle['zone_nodes'][z],
        )

    return dict(
        candidates_count=len(candidates),
        min_industrial_share=min_industrial_share,
        one_depot=dict(
            depot=zone_info(best1),
            weighted_round_trip_km=round(best1_km, 4),
        ),
        two_depots=dict(
            depots=[zone_info(d1), zone_info(d2)],
            weighted_round_trip_km=round(best2_km, 4),
            delta_km=round(best2_km - best1_km, 4),
            delta_pct=round((best2_km / best1_km - 1) * 100, 2),
            demand_share_pct=[round(w1 / total_w * 100, 2), round(w2 / total_w * 100, 2)],
            returns_opt_pair=[best2_ret[1], best2_ret[2]],
            returns_opt_km=round(best2_ret[0], 4),
            activity_opt_pair=[best2_both[1], best2_both[2]],
            activity_opt_km=round(best2_both[0], 4),
        ),
        top5_single=[dict(zone=d, name=zones[d]['properties']['name'], weighted_rt_km=round(km, 4))
                     for km, d in single[:5]],
        top5_pairs=[dict(zones=[a, b],
                         names=[zones[a]['properties']['name'], zones[b]['properties']['name']],
                         weighted_rt_km=round(km, 4))
                    for km, a, b in pairs[:5]],
    )


class MultiDepotSim(Sim):
    """Event simulator supporting 1 or more depots with separate inventories, chargers, and queues.

    When depots=(world.depot,) and charging_places_per_depot=(config.charging_places,),
    reserves_per_depot=(world.depot_stock,), van_start_depots=(world.depot,)*vehicles,
    behavior is identical to backend.dispatch.Sim.
    """

    def __init__(self, world, config, closures=None, *, depots=None, charging_places_per_depot=None,
                 reserves_per_depot=None, van_start_depots=None):
        depots = tuple(depots) if depots is not None else (world.depot,)
        if not depots or len(set(depots)) != len(depots):
            raise ValueError('Depots must be non-empty and distinct')
        if any(not 0 <= d < len(world.initial) for d in depots):
            raise ValueError('Depot index out of range')
        if charging_places_per_depot is None:
            if len(depots) == 1:
                charging_places_per_depot = (config.charging_places,)
            else:
                raise ValueError('charging_places_per_depot required for multiple depots')
        charging_places_per_depot = tuple(charging_places_per_depot)
        if len(charging_places_per_depot) != len(depots) or any(c < 1 for c in charging_places_per_depot):
            raise ValueError('Invalid charging_places_per_depot')
        if sum(charging_places_per_depot) != config.charging_places:
            raise ValueError('Total charging places must equal config.charging_places')

        if reserves_per_depot is None:
            if len(depots) == 1:
                reserves_per_depot = (world.depot_stock,)
            else:
                raise ValueError('reserves_per_depot required for multiple depots')
        reserves_per_depot = tuple(reserves_per_depot)
        if len(reserves_per_depot) != len(depots) or any(r < 0 for r in reserves_per_depot):
            raise ValueError('Invalid reserves_per_depot')
        if sum(reserves_per_depot) != world.depot_stock:
            raise ValueError('Total depot reserves must equal world.depot_stock')

        if van_start_depots is None:
            van_start_depots = tuple(depots[0] for _ in range(config.vehicles))
        else:
            van_start_depots = tuple(van_start_depots)
        if len(van_start_depots) != config.vehicles or any(d not in depots for d in van_start_depots):
            raise ValueError('Invalid van_start_depots')

        self.depots = depots
        self.depot_set = set(depots)
        self.charging_places_by = dict(zip(depots, charging_places_per_depot))
        self.reserves_by = dict(zip(depots, reserves_per_depot))
        self.van_start_depots = van_start_depots
        self._scooter_depot = {}
        self._queue_entered = {}
        self.depot_wait_by = {d: deque() for d in depots}
        self.depot_charging_by = {d: [] for d in depots}
        self.depot_ready_by = {d: [] for d in depots}
        self.depot_stats = {
            d: dict(
                initial_reserve=self.reserves_by[d],
                charging_places=self.charging_places_by[d],
                collected=0,
                deployed=0,
                charged=0,
                queue_entries=0,
                wait_minutes=0.0,
                max_wait_minutes=0.0,
                max_queue=0,
                max_charging=0,
                charging_area=0.0,
                queue_area=0.0,
                last_t=0.0,
                non_full_releases=0,
            )
            for d in depots
        }
        super().__init__(world, config, closures)
        # Re-bind depot_ready_by and vans after super().__init__
        self.depot_ready_by = {d: [] for d in depots}
        for s in self.scooters:
            if s.where == 'depot':
                d = self._scooter_depot[s.id]
                self.depot_ready_by[d].append(s)
        self._sync_depot_lists()
        self.vans = [Van(i, world.zone_nodes[d], d) for i, d in enumerate(self.van_start_depots)]

    def build_scooters(self):
        rng = random.Random(f'{self.c.environment_seed}:init')
        for z, count in enumerate(self.w.initial):
            for _ in range(int(count)):
                self.add_scooter(rng, z, 'zone')
        for d in self.depots:
            for _ in range(self.reserves_by[d]):
                self.add_scooter(rng, d, 'depot', full=True)
                self._scooter_depot[self.scooters[-1].id] = d

    def _accumulate_depot_area(self, d):
        st = self.depot_stats[d]
        dt = self.now - st['last_t']
        if dt > 0:
            st['charging_area'] += len(self.depot_charging_by[d]) * dt
            st['queue_area'] += len(self.depot_wait_by[d]) * dt
            st['last_t'] = self.now
        st['max_charging'] = max(st['max_charging'], len(self.depot_charging_by[d]))
        st['max_queue'] = max(st['max_queue'], len(self.depot_wait_by[d]))

    def _sync_depot_lists(self):
        self.depot_wait = deque(s for d in self.depots for s in self.depot_wait_by[d])
        self.depot_charging = [s for d in self.depots for s in self.depot_charging_by[d]]
        self.depot_ready = [s for d in self.depots for s in self.depot_ready_by[d]]

    # ---- depot operations --------------------------------------------------
    def depot_enter(self, s, depot=None):
        d = self.depots[0] if depot is None else depot
        s.zone = None
        self._scooter_depot[s.id] = d
        self._accumulate_depot_area(d)
        if self.c.battery and s.soc < 1 - 1e-9:
            s.where = 'queued'
            self.depot_wait_by[d].append(s)
            self._queue_entered[s.id] = self.now
            self.depot_stats[d]['queue_entries'] += 1
            self.start_charges(d)
        else:
            s.where = 'depot'
            self.depot_ready_by[d].append(s)
            self._sync_depot_lists()
            self.request_decision()

    def start_charges(self, depot=None):
        targets = self.depots if depot is None else (depot,)
        for d in targets:
            self._accumulate_depot_area(d)
            cap = self.charging_places_by[d]
            while self.depot_wait_by[d] and len(self.depot_charging_by[d]) < cap:
                s = self.depot_wait_by[d].popleft()
                entered = self._queue_entered.pop(s.id, self.now)
                wait_m = self.now - entered
                self.depot_stats[d]['wait_minutes'] += wait_m
                self.depot_stats[d]['max_wait_minutes'] = max(self.depot_stats[d]['max_wait_minutes'], wait_m)
                s.where, s.charge_from = 'charging', (self.now, s.soc)
                self.depot_charging_by[d].append(s)
                self.push(self.now + self.c.charge_minutes * (1 - s.soc), P_CHARGE, 'charged', s)
            self._accumulate_depot_area(d)
        self._sync_depot_lists()

    def on_charged(self, s):
        d = self._scooter_depot[s.id]
        self._accumulate_depot_area(d)
        _, soc0 = s.charge_from
        self.charging_cost += self.c.charge_cost * (1 - soc0)
        s.soc, s.charge_from = 1.0, None
        self.depot_charging_by[d].remove(s)
        s.cycles += 1
        s.health = min(s.health, max(self.c.health_floor, s.health - self.loss(s)))
        self.charged += 1
        self.depot_stats[d]['charged'] += 1
        s.where = 'depot'
        self.depot_ready_by[d].append(s)
        self.log('charge_complete', f'Самокат {s.id} заряжен до 100% (депо {d})')
        self.start_charges(d)
        self.request_decision()

    # ---- vans: pickup / dropoff / return -----------------------------------
    def begin_job(self, van, job):
        kind, src, q = job['kind'], job['src'], job['qty']
        if kind == 'deploy':
            ids = [s for s in self.depot_ready_by[src] if s.reserved is None][:q]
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
            self.log('unreachable', f'Фургон {van.id}: район {src} недостижим, задание не назначено', truck_id=van.id)
            return False
        if self.net.route(src_node, self.w.zone_nodes[job['dst']], self.rt(self.now), self.c.speed_kmh) is None:
            self.blocked.add(('zone', src, job['dst']))
            self.log('unreachable', f'Фургон {van.id}: путь {src}→{job["dst"]} недоступен, задание не назначено',
                     truck_id=van.id)
            return False
        for s in ids:
            s.reserved = van.id
        job['ids'] = ids
        van.job = job
        self.start_leg(van, src_node, 'reposition', van.zone, src, 0, lambda: self.at_source(van))
        return True

    def picked(self, van):
        job = van.job
        if not self.revalidate(van):
            return
        for s in job['ids']:
            if job['kind'] == 'deploy':
                d = job['src']
                self.depot_ready_by[d].remove(s)
                if s.soc < 1 - 1e-9:
                    self.depot_stats[d]['non_full_releases'] += 1
                self.depot_stats[d]['deployed'] += 1
                self.releases.append(dict(minute=round(self.now, 3), id=s.id, soc=s.soc, truck_id=van.id, depot=d))
            else:
                self.zone_scooters[job['src']].remove(s)
            s.where, s.zone, s.reserved = 'van', None, None
            van.cargo.append(s)
            if job['kind'] == 'collect':
                self.maint[job['src']] += 1
        if job['kind'] == 'deploy':
            self._sync_depot_lists()
        van.stops.append(dict(minute=round(self.now, 3), zone=job['src'], action='pickup',
                              quantity=job['qty'], job=job['kind']))
        self.start_leg(van, self.w.zone_nodes[job['dst']], job['kind'], job['src'], job['dst'], job['qty'],
                       lambda: self.at_dest(van))

    def dropped(self, van):
        job = van.job
        for s in van.cargo:
            if job['kind'] == 'collect':
                self.depot_enter(s, depot=job['dst'])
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
            self.depot_stats[job['dst']]['collected'] += q
        else:
            van.delivered += q
            if job['kind'] == 'deploy':
                self.deployed += q
            else:
                self.relocated += q
        van.job = None
        van.status = 'idle'
        self.request_decision()

    def maybe_return(self, van):
        c, w = self.c, self.w
        if any(van.node == w.zone_nodes[d] for d in self.depots):
            return
        best = None
        for d in self.depots:
            depot_node = w.zone_nodes[d]
            route = self.net.route(van.node, depot_node, self.rt(self.now), c.speed_kmh)
            if route is None or self.now + route['minutes'] > w.horizon:
                continue
            cost = c.van_cost_multiplier * (c.van_km_cost * route['distance_km'] + c.van_minute_cost * route['minutes'])
            if best is None or cost < best[0]:
                best = (cost, d, depot_node)
        if best is None:
            return
        cost, d, depot_node = best
        if (c.return_weight - 1) * cost <= 0:
            return
        origin = van.zone
        self.start_leg(van, depot_node, 'return', origin, d, 0, lambda: self.at_depot(van, d))

    def at_depot(self, van, depot=None):
        d = self.depots[0] if depot is None else depot
        van.zone, van.status = d, 'idle'
        van.stops.append(dict(minute=round(self.now, 3), zone=d, action='return', quantity=0, job='return'))
        self.request_decision()

    # ---- planning ----------------------------------------------------------
    def plan(self, idle):
        if len(self.depots) == 1:
            return super().plan(idle)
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
            for z in range(n):
                if c.empty_penalty > 0 or (c.battery and (low[z] or self.maint[z])):
                    deficit[z] = max(deficit[z], math.ceil(max(0, forecast[z] - have[z])))
        ready_by = {d: sum(1 for s in self.depot_ready_by[d] if s.reserved is None) for d in self.depots}
        pipeline = sum(ready_by.values()) + len(self.depot_charging) + len(self.depot_wait) + sum(
            v.job['qty'] for v in self.vans if v.job and v.job['kind'] == 'collect')
        need = max(0, sum(deficit) - sum(surplus) - pipeline) if c.battery else 0
        limit = self.w.horizon - self.now
        if c.mode == 'operations':
            limit = min(limit, c.plan_minutes)
        dist = self.w.distances
        pairs = [('relocate', s, d) for s in range(n) if surplus[s] for d in range(n) if deficit[d] and s != d]
        for depot in self.depots:
            if ready_by[depot]:
                pairs += [('deploy', depot, d) for d in range(n) if deficit[d]]
            if need:
                ride = [dist[depot][d] for d in range(n) if deficit[d] and dist[depot][d] is not None]
                back = self.minutes_for(min(ride)) + 2 * c.stop_minutes if ride else math.inf
                for s_ in range(n):
                    lows = [x.soc for x in self.zone_scooters[s_] if x.reserved is None and self.is_low(x)]
                    if lows and dist[s_][depot] is not None:
                        charge = c.charge_minutes * (1 - sum(lows) / len(lows))
                        if self.now + self.minutes_for(dist[s_][depot]) + charge + back <= self.w.horizon:
                            pairs.append(('collect', s_, depot))
        pairs = [p for p in pairs if dist[p[1]][p[2]] is not None]
        state = dict(surplus=surplus, deficit=deficit, low=low, ready_by=ready_by, need=need,
                     maintenance=list(self.maint))
        vans = {v.id: v for v in idle}

        def room(kind, s, d, st):
            if kind == 'relocate':
                return min(st['surplus'][s], st['deficit'][d])
            if kind == 'deploy':
                return min(st['ready_by'][s], st['deficit'][d])
            return min(st['low'][s], st['need'])

        def take(kind, s, d, q, st):
            if kind == 'relocate':
                st['surplus'][s] -= q
                st['deficit'][d] -= q
            elif kind == 'deploy':
                st['ready_by'][s] -= q
                st['deficit'][d] -= q
            else:
                st['low'][s] -= q
                st['need'] = max(0, st['need'] - q)
                st['maintenance'][s] += q
            if kind != 'collect':
                st['maintenance'][d] = max(0, st['maintenance'][d] - q)

        def terminal(zone):
            best_km = None
            for depot in self.depots:
                km = dist[zone][depot]
                if km is not None and (best_km is None or km < best_km):
                    best_km = km
            if best_km is None:
                return 0.0
            return c.return_weight * c.van_cost_multiplier * (
                c.van_km_cost * best_km + c.van_minute_cost * self.minutes_for(best_km))

        def decode(order):
            st = dict(surplus=list(surplus), deficit=list(deficit), low=list(low),
                      ready_by=dict(ready_by), need=need, have=list(have), maintenance=list(self.maint))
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
                    net -= terminal(d) - terminal(pos[v])
                if net <= 0:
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

    def finish(self):
        out = super().finish()
        c, w = self.c, self.w
        horizon = w.horizon
        for d in self.depots:
            self._accumulate_depot_area(d)
        # Recompute terminal_return_cost to nearest depot when multiple depots exist
        if len(self.depots) > 1 and c.method != 'none':
            ret = 0.0
            for v in self.vans:
                best_cost = None
                for d in self.depots:
                    route = self.net.route(v.node, w.zone_nodes[d], self.rt(horizon), c.speed_kmh)
                    km = route['distance_km'] if route else (w.distances[v.zone][d] or 0)
                    mins = route['minutes'] if route else self.minutes_for(km)
                    cost = c.return_weight * c.van_cost_multiplier * (c.van_km_cost * km + c.van_minute_cost * mins)
                    if best_cost is None or cost < best_cost:
                        best_cost = cost
                ret += best_cost or 0.0
            m = out['metrics']
            m['terminal_return_cost'] = round(ret, 4)
            m['objective'] = round(m['operating_profit'] - m['service_penalty'] - ret, 4)

        depot_metrics = {}
        for d in self.depots:
            st = self.depot_stats[d]
            # Include still-queued wait time at horizon for complete queue wait accounting
            still_wait = sum(horizon - self._queue_entered[s.id] for s in self.depot_wait_by[d] if s.id in self._queue_entered)
            total_wait = st['wait_minutes'] + still_wait
            entries = st['queue_entries']
            depot_metrics[d] = dict(
                initial_reserve=st['initial_reserve'],
                charging_places=st['charging_places'],
                collected=st['collected'],
                deployed=st['deployed'],
                charged=st['charged'],
                avg_charging=round(st['charging_area'] / horizon, 4),
                max_charging=st['max_charging'],
                charger_utilization=round(st['charging_area'] / (horizon * st['charging_places']), 4),
                avg_queue=round(st['queue_area'] / horizon, 4),
                max_queue=st['max_queue'],
                queue_entries=entries,
                total_wait_minutes=round(total_wait, 2),
                mean_wait_minutes=round(total_wait / entries, 2) if entries else 0.0,
                max_wait_minutes=round(max(st['max_wait_minutes'],
                                           max((horizon - self._queue_entered[s.id] for s in self.depot_wait_by[d]
                                                if s.id in self._queue_entered), default=0.0)), 2),
                final_ready=len(self.depot_ready_by[d]),
                final_charging=len(self.depot_charging_by[d]),
                final_queued=len(self.depot_wait_by[d]),
                non_full_releases=st['non_full_releases'],
            )
        out['depot_metrics'] = depot_metrics
        return out


def run_multi_depot(world, config, closures=None, *, depots=None, charging_places_per_depot=None,
                    reserves_per_depot=None, van_start_depots=None):
    """Run MultiDepotSim with explicit per-depot resource allocation."""
    validate(world, config)
    return MultiDepotSim(
        world, config, list(closures or []),
        depots=depots,
        charging_places_per_depot=charging_places_per_depot,
        reserves_per_depot=reserves_per_depot,
        van_start_depots=van_start_depots,
    ).run()
