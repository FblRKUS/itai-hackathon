"""Benchmark-mode planners (none / greedy / SA) for the shared scooter benchmark v2.

Source: Egor's benchmarks_v2 archive + uniform rules (vendor/shared_benchmark/NOTICE.md,
docs/shared-benchmark.md). Quality is measured ONLY by the UNMODIFIED official `evaluate`
(vendor/shared_benchmark/benchmark.py); primary solutions carry explicit `edge_ids` on
EVERY stop (our own router; the evaluator's auto-router is never our routing).

This is an explicit adapter, not backend/dispatch.py. v2 semantics replicated by our
own event-driven decoder: directed edges with exact per-period minutes, each truck at its
own start node, parallel trucks, instant pickup/drop (capacity 10), permanent edge
closures applied before any new entry, a truck already on an edge finishes it and then
replans from the next node with the closed set KNOWN at that minute (future events are
not anticipated), hard deadline on every arrival, no return to base.

Decoder: a genome is an ordered list of trip tokens (src, dst, max_qty, preferred truck).
A token becomes one pickup/drop trip on a truck; reservations (pickups only from initial
surplus, drops only into initial need) make shared stock conflict-free, so every truck's
timeline is independent. Remaining deficits are repaired by the greedy rule. Greedy =
repair only; SA mutates a genome started from the greedy plan, same decoder/objective.
"""

import bisect
import gzip
import hashlib
from heapq import heappop, heappush
import json
import math
from pathlib import Path
import random
import time
import types

from backend.dispatch import cool

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / 'vendor' / 'shared_benchmark'
DATA = ROOT / 'data' / 'processed' / 'shared-benchmark'
PACK = DATA / 'cases.jsonl.gz'
MANIFEST = DATA / 'manifest.json'
EPS = 1e-9  # same tolerance as the official evaluator
METHODS = ('none', 'greedy', 'sa')
BASELINES = ('official_greedy_adapted', 'official_greedy_auto')

_OFFICIAL = None


def official():
    """Load vendor/benchmark.py unchanged (hash-checked, no bytecode written)."""
    global _OFFICIAL
    if _OFFICIAL is None:
        path = VENDOR / 'benchmark.py'
        source = path.read_bytes()
        expected = json.loads(MANIFEST.read_text(encoding='utf-8'))['source_files']['benchmark.py']['sha256']
        if hashlib.sha256(source).hexdigest() != expected:
            raise RuntimeError('vendored official evaluator was modified (hash mismatch)')
        module = types.ModuleType('shared_benchmark_official')
        module.__file__ = str(path)
        exec(compile(source, str(path), 'exec'), module.__dict__)
        _OFFICIAL = module
    return _OFFICIAL


# ---------------------------------------------------------------- case loading
def canonical(case):
    return json.dumps(case, ensure_ascii=False, separators=(',', ':'))


def load_pack(path=PACK):
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def load_cases(source=None):
    """Default pack, one case .json, a .jsonl(.gz) pack, or a directory of *.json."""
    if source is None:
        cases = load_pack()
    else:
        path = Path(source)
        if path.is_dir():
            cases = [official().read_json(p) for p in sorted(path.glob('*.json'))]
        elif path.suffix in ('.gz', '.jsonl'):
            cases = load_pack(path)
        else:
            cases = [official().read_json(path)]
    if not cases:
        raise ValueError(f'no cases in {source}')
    for case in cases:
        official().validate_case(case)
    return cases


# --------------------------------------------------------------------- graph
class Graph:
    """Read-only road graph + known-closure timeline for one case."""

    def __init__(self, case):
        self.period = case['period']
        self.deadline = case['deadline_minutes']
        self.edges = {e['id']: e for e in case['edges']}
        self.minutes = {i: e['travel_minutes'][self.period] for i, e in self.edges.items()}
        self.out = {n['id']: [] for n in case['nodes']}
        for e in case['edges']:
            self.out[e['from']].append(e)
        events = sorted(case['events'], key=lambda ev: ev['at_minute'])
        self.times = [ev['at_minute'] for ev in events]
        self.sets = [frozenset()]
        for ev in events:
            self.sets.append(self.sets[-1].union(ev['edge_ids']))
        self._trees = {}

    def closed_at(self, minute):
        """Edges closed for an entry at `minute` (event applied before entries)."""
        return self.sets[bisect.bisect_right(self.times, minute + EPS)]

    def tree(self, source, closed):
        key = (source, closed)
        if key not in self._trees:
            best, parent, queue = {source: (0.0, 0.0)}, {}, [(0.0, 0.0, source)]
            while queue:
                minutes, km, node = heappop(queue)
                if (minutes, km) != best[node]:
                    continue
                for e in self.out[node]:
                    if e['id'] in closed:
                        continue
                    cost = (minutes + self.minutes[e['id']], km + e['distance_km'])
                    if cost < best.get(e['to'], (math.inf, math.inf)):
                        best[e['to']] = cost
                        parent[e['to']] = e
                        heappush(queue, (*cost, e['to']))
            self._trees[key] = (best, parent)
        return self._trees[key]

    def path(self, source, target, closed):
        """Fastest path by (minutes, km), as in the official router; None if cut off."""
        best, parent = self.tree(source, closed)
        if target not in best:
            return None
        route, node = [], target
        while node != source:
            route.append(parent[node]['id'])
            node = parent[node]['from']
        return tuple(reversed(route))

    def shortest_km(self, source):
        """Static shortest distance (km) ignoring closures (closures only lengthen it)."""
        if ('km', source) not in self._trees:
            best, queue = {source: 0.0}, [(0.0, source)]
            while queue:
                km, node = heappop(queue)
                if km != best[node]:
                    continue
                for e in self.out[node]:
                    if km + e['distance_km'] < best.get(e['to'], math.inf):
                        best[e['to']] = km + e['distance_km']
                        heappush(queue, (best[e['to']], e['to']))
            self._trees[('km', source)] = best
        return self._trees[('km', source)]

    def leg(self, node, minute, km, target):
        """Own router: drive to `target`, replanning on the closed set known at each node.

        Returns (edge_ids, node, minute, km) or None (cut off / deadline missed). Every
        entry is checked at its real departure minute; an edge entered before its closure
        is finished. Float sums follow the official evaluator's order."""
        ids = []
        while node != target:
            plan = self.path(node, target, self.closed_at(minute))
            if plan is None:
                return None
            for eid in plan:
                if eid in self.closed_at(minute):
                    break  # closed since planning: replan from here
                arrival = minute + self.minutes[eid]
                if arrival > self.deadline + EPS:
                    return None
                ids.append(eid)
                minute, node = arrival, self.edges[eid]['to']
                km += self.edges[eid]['distance_km']
        return ids, node, minute, km


# ------------------------------------------------------------------ bounds
def lower_bounds(case):
    """Valid but loose bounds (no optimality claim): unmet >= 0, and distance >= the
    loaded-km bound: every moved scooter travels at least to its nearest counterpart on
    the static graph and a truck carries <= capacity, so
    km >= max(sum_surplus q*d_nearest_deficit, sum_deficit q*d_nearest_surplus) / capacity."""
    g = Graph(case)
    node = {s['id']: s['node_id'] for s in case['stations']}
    sur = [(node[s['id']], s['available'] - s['target']) for s in case['stations'] if s['available'] > s['target']]
    need = [(node[s['id']], s['target'] - s['available']) for s in case['stations'] if s['available'] < s['target']]
    cap = max((t['capacity'] for t in case['trucks']), default=1)
    out = {}
    for name, a, b in (('s', sur, need), ('d', need, sur)):
        total = 0.0
        for n, q in a:
            dist = g.shortest_km(n)
            total += q * min((dist.get(m, math.inf) for m, _ in b), default=0.0)
        out[name] = total / cap
    return {'lb_distance_km': max(out.values()) if sur else 0.0}


# ------------------------------------------------------------------ decoder
class Fleet:
    def __init__(self, case, graph):
        self.g = graph
        self.cap = {t['id']: t['capacity'] for t in case['trucks']}
        self.truck_ids = [t['id'] for t in case['trucks']]
        self.start = {t['id']: t['start_node_id'] for t in case['trucks']}
        self.node = {s['id']: s['node_id'] for s in case['stations']}
        self.surplus0 = {s['id']: s['available'] - s['target'] for s in case['stations'] if s['available'] > s['target']}
        self.need0 = {s['id']: s['target'] - s['available'] for s in case['stations'] if s['available'] < s['target']}
        self.case = case


def decode(fleet, tokens, repair=True):
    """Place tokens (src, dst, q, pref) in order, then repair deficits greedily.

    Returns dict(stops=per truck stop lists, placements=tokens actually used,
    unmet, km, makespan, key). Never mutates inputs."""
    g = fleet.g
    surplus, need = dict(fleet.surplus0), dict(fleet.need0)
    state = {tid: [fleet.start[tid], 0.0, 0.0, []] for tid in fleet.truck_ids}  # node,min,km,stops
    placements = []

    def trial(tid, src, dst, n):
        node, minute, km, _ = state[tid]
        first = g.leg(node, minute, km, fleet.node[src])
        if first is None:
            return None
        second = g.leg(first[1], first[2], first[3], fleet.node[dst])
        return None if second is None else (first, second, n)

    def commit(tid, src, dst, plan):
        first, second, n = plan
        stops = state[tid][3]
        stops.append({'station_id': src, 'pickup': n, 'edge_ids': first[0]})
        stops.append({'station_id': dst, 'drop': n, 'edge_ids': second[0]})
        state[tid][:3] = [second[1], second[2], second[3]]
        surplus[src] -= n
        need[dst] -= n
        placements.append((src, dst, n, tid))

    for src, dst, q, pref in tokens:
        n = min(q, surplus.get(src, 0), need.get(dst, 0), max(fleet.cap.values()))
        if n <= 0:
            continue
        best = None
        if pref in state:  # an honoured preference wins outright
            plan = trial(pref, src, dst, min(n, fleet.cap[pref]))
            best = (pref, plan) if plan else None
        if best is None:
            for tid in fleet.truck_ids:
                plan = trial(tid, src, dst, min(n, fleet.cap[tid]))
                if plan:
                    key = (plan[1][2], plan[1][3] - state[tid][2], tid)
                    if best is None or key < best[2]:
                        best = (tid, plan, key)
        if best:
            commit(best[0], src, dst, best[1])
    if repair:
        while True:
            open_need = sorted((d for d, v in need.items() if v > 0), key=lambda d: (-need[d], d))
            progressed = False
            for dst in open_need:
                best = None
                for src in sorted(s for s, v in surplus.items() if v > 0):
                    for tid in fleet.truck_ids:
                        n = min(need[dst], surplus[src], fleet.cap[tid])
                        plan = trial(tid, src, dst, n)
                        if plan is None:
                            continue
                        added = plan[1][3] - state[tid][2]
                        key = (added / n, plan[1][2], tid, src)
                        if best is None or key < best[0]:
                            best = (key, tid, src, plan)
                if best:
                    commit(best[1], src=best[2], dst=dst, plan=best[3])
                    progressed = True
                    break
            if not progressed:
                break
    unmet = sum(v for v in need.values() if v > 0)
    km = sum(state[t][2] for t in fleet.truck_ids)
    makespan = max((state[t][1] for t in fleet.truck_ids), default=0.0)
    return {'stops': {t: state[t][3] for t in fleet.truck_ids}, 'placements': placements,
            'unmet': unmet, 'km': km, 'makespan': makespan, 'key': (unmet, km, makespan)}


def objective(result):
    """Scalar form of the documented lexicographic key (unmet, distance, makespan).

    Weights keep the order for SA deltas: 1 unmet scooter >> 1 km >> 1 minute."""
    unmet, km, makespan = result['key']
    return unmet * 1e7 + km * 1e3 + makespan


def to_solution(fleet, result):
    return {'routes': [{'truck_id': t, 'stops': result['stops'][t]} for t in fleet.truck_ids]}


# ----------------------------------------------------------------------- SA
def random_token(fleet, rng):
    if not fleet.surplus0 or not fleet.need0:
        return None
    src = rng.choice(sorted(fleet.surplus0))
    sinks = sorted(fleet.need0)
    if rng.random() < 0.5:
        dist = fleet.g.shortest_km(fleet.node[src])
        sinks = sorted(sinks, key=lambda d: (dist.get(fleet.node[d], math.inf), d))[:4]
    pref = rng.choice([None] + fleet.truck_ids)
    return (src, rng.choice(sinks), rng.choice([10, 10, 10, rng.randint(1, 10)]), pref)


def mutate(fleet, tokens, rng):
    new = list(tokens)
    kind = rng.randrange(7)
    if kind == 0 and len(new) >= 2:
        i, j = rng.sample(range(len(new)), 2)
        new[i], new[j] = new[j], new[i]
    elif kind == 1 and len(new) >= 2:
        new.insert(rng.randrange(len(new)), new.pop(rng.randrange(len(new))))
    elif kind == 2 and new:
        token = random_token(fleet, rng)
        if token:
            new[rng.randrange(len(new))] = token
    elif kind == 3:
        token = random_token(fleet, rng)
        if token:
            new.insert(rng.randint(0, len(new)), token)
    elif kind == 4 and new:
        del new[rng.randrange(len(new))]
    elif kind == 5 and new:
        i = rng.randrange(len(new))
        s, d, q, p = new[i]
        new[i] = (s, d, max(1, min(10, q + rng.choice((-3, -1, 1, 3)))), p)
    elif kind == 6 and new:
        i = rng.randrange(len(new))
        s, d, q, _ = new[i]
        new[i] = (s, d, q, rng.choice([None] + fleet.truck_ids))
    return new


def anneal(fleet, start_tokens, seed, iterations=150, moves=10):
    """Course SA (cool() shared with backend.dispatch) on trip-token genomes.

    Budget: iterations temperature steps x moves proposals. Local RNG only."""
    rng = random.Random(f'shared-benchmark-v2-sa:{seed}:{fleet.case["id"]}')
    current = list(start_tokens)
    cur = decode(fleet, current)
    best, best_res = list(current), cur
    temperature = max(10.0, 0.03 * objective(cur))
    accepted = updates = 0
    for _ in range(iterations):
        for _ in range(moves):
            cand = mutate(fleet, current, rng)
            res = decode(fleet, cand)
            delta = objective(res) - objective(cur)
            if delta <= 0 or rng.random() < math.exp(-delta / temperature):
                current, cur = cand, res
                accepted += 1
                if res['key'] < best_res['key']:
                    best, best_res = list(cand), res
                    updates += 1
        temperature = cool(temperature)
    return best_res, {'sa_proposals': iterations * moves, 'sa_accepted': accepted, 'sa_best_updates': updates}


# ---------------------------------------------------------------- evaluation
def check_explicit(case, solution):
    """Our primary gate (independent of the official permissive schema): every truck has
    exactly one route and EVERY stop of every route carries an `edge_ids` list."""
    ids = [r.get('truck_id') for r in solution.get('routes', [])]
    if sorted(ids) != sorted(t['id'] for t in case['trucks']):
        raise ValueError('every truck needs exactly one route')
    for route in solution['routes']:
        for stop in route['stops']:
            if not isinstance(stop.get('edge_ids'), list):
                raise ValueError(f"{route['truck_id']}: stop {stop.get('station_id')} lacks explicit edge_ids")


def evaluate_safe(case, solution, explicit=True):
    """Official evaluate (+ our explicit gate). Returns (metrics|None, error|None)."""
    try:
        if explicit:
            check_explicit(case, solution)
        metrics = official().evaluate(case, solution)
        if explicit and metrics['reroute_count']:
            raise ValueError('official router rerouted an explicit path (should be impossible)')
        return metrics, None
    except (ValueError, KeyError, TypeError) as error:
        return None, str(error)


def rank(metrics):
    """Selection key: complete first, then unmet, distance, makespan (documented)."""
    return (not metrics['complete'], metrics['unmet_target'], metrics['distance_km'], metrics['makespan_minutes'])


def choose(case, candidates, explicit=True):
    """Best officially VALID candidate by rank(); ties keep the earlier label. Invalid
    candidates are listed in notes, never scored or compared."""
    started = time.perf_counter()
    best, notes = None, []
    for label, solution in candidates:
        metrics, error = evaluate_safe(case, solution, explicit)
        if error:
            notes.append(f'{label}: invalid ({error})')
        elif best is None or rank(metrics) < rank(best[2]):
            best = (label, solution, metrics)
    eval_ms = (time.perf_counter() - started) * 1000
    return (*best, notes, eval_ms) if best else (None, None, None, notes, eval_ms)


def empty_solution(case):
    return {'routes': [{'truck_id': t['id'], 'stops': []} for t in case['trucks']]}


def expand_official_plan(case, plan):
    """Adapted baseline: keep the official greedy's stop plan, route legs with OUR router."""
    graph = Graph(case)
    node = {s['id']: s['node_id'] for s in case['stations']}
    start = {t['id']: t['start_node_id'] for t in case['trucks']}
    by_truck = {r['truck_id']: r['stops'] for r in plan['routes']}
    routes = []
    for t in case['trucks']:
        here, minute, km, stops = start[t['id']], 0.0, 0.0, []
        for stop in by_truck.get(t['id'], []):
            leg = graph.leg(here, minute, km, node[stop['station_id']])
            if leg is None:
                raise ValueError(f"{t['id']}: leg to {stop['station_id']} impossible for our router")
            here, minute, km = leg[1], leg[2], leg[3]
            stops.append({**stop, 'edge_ids': leg[0]})
        routes.append({'truck_id': t['id'], 'stops': stops})
    return {'routes': routes}


def solve(case, method, seed=2026, iterations=150, moves=10):
    """Return info with candidate fallbacks. Does not mutate `case`."""
    fleet = Fleet(case, Graph(case))
    if method == 'none':
        return {'candidates': [('none', empty_solution(case))]}
    greedy_res = decode(fleet, [])
    greedy_solution = to_solution(fleet, greedy_res)
    if method == 'greedy':
        return {'candidates': [('greedy', greedy_solution), ('empty', empty_solution(case))]}
    if method == 'sa':
        start = [(s, d, n, t) for s, d, n, t in greedy_res['placements']]
        best_res, stats = anneal(fleet, start, seed, iterations, moves)
        return {'candidates': [('sa', to_solution(fleet, best_res)), ('greedy', greedy_solution),
                               ('empty', empty_solution(case))], **stats}
    raise ValueError(f'unknown method {method}')


def run_method(case, method, seed=2026, iterations=150, moves=10):
    """One result row + exported solution. Planning and evaluation time kept separate."""
    started = time.perf_counter()
    explicit = method != 'official_greedy_auto'
    if method == 'official_greedy_auto':
        info = {'candidates': [(method, official().greedy(case))]}
    elif method == 'official_greedy_adapted':
        info = {'candidates': [(method, expand_official_plan(case, official().greedy(case)))]}
    else:
        info = solve(case, method, seed, iterations, moves)
    solve_ms = (time.perf_counter() - started) * 1000
    label, chosen, metrics, notes, eval_ms = choose(case, info['candidates'], explicit)
    row = {'case_id': case['id'], 'difficulty': case['difficulty'], 'period': case['period'],
           'method': method, 'routing_mode': 'explicit_edge_ids' if explicit else 'auto_official_router',
           'seed': seed if method == 'sa' else '', 'deadline_minutes': case['deadline_minutes'],
           'status': 'valid' if metrics else 'invalid', 'selected': label or '',
           'notes': '; '.join(notes), **lower_bounds(case)}
    if metrics:
        row.update({k: metrics[k] for k in ('complete', 'unmet_target', 'target_coverage', 'makespan_minutes',
                                            'distance_km', 'vehicle_minutes', 'reroute_count')})
    row.update({k: v for k, v in info.items() if k.startswith('sa_')})
    row.update(solve_ms=solve_ms, eval_ms=eval_ms)
    return row, chosen
