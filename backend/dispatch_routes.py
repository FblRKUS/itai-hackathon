"""Independent checker of a finished dispatch result against the physical rules (no planner code is used)."""
import math

from backend.routing import traffic_level


def closure_errors(result, closures):
    """Validate before reconstructing intervals or comparing edge entry times."""
    def finite(x):
        return type(x) in (int, float) and math.isfinite(x) and x >= 0

    for c in closures or ():
        if (not isinstance(c, dict) or not isinstance(c.get('road_id'), str)
                or not finite(c.get('minute')) or not finite(c.get('duration'))
                or c['duration'] <= 0 or not math.isfinite(c['minute'] + c['duration'])):
            return ['invalid closure: road_id and finite non-negative minute / positive duration required']
    for e in result.get('events', []):
        if e.get('kind') in ('road_closed', 'road_opened'):
            if not isinstance(e.get('road_id'), str) or not finite(e.get('minute')):
                return ['invalid closure event: road_id and finite non-negative minute required']
    return []


def verify_trace(world, config, result, tol=1e-3, closures=None):
    """Task-mode traces only (no client rentals or batteries: stock is replayed from the stop ledger).

    Replay route sheets / moves / frames of a task-mode result and return a list of violations (empty = ok).

    Checked: vans start empty at the depot; load stays within 0..capacity at EVERY stop; pickups and drops of
    each van are chronological; every move starts where the previous one ended, never before it ended; per-van
    and total distance equal the sum of its moves (partial legs included, no virtual return); units picked up =
    units dropped + units still aboard; stock is conserved in the last frame; makespan is the last drop of a
    completed run and None otherwise. Edge level (verify_edges): every segment is a real directed edge leaving the node
    where the van stands, driven in the edge time at its departure traffic level, never entered while its road is closed
    (recovered from the event log, plus the optional `closures` argument), stops last at least one stop and happen at the zone node, per-zone stock replayed from
    the stop ledger equals the last frame, remaining_imbalance / completed / makespan claims are recomputed."""
    m = result['metrics']
    if config.mode != 'task' or config.battery or m.get('requests', 0) or world.requests or world.depot_stock:
        return ['unsupported: the checker certifies task-mode traces without clients, batteries or a depot stock']
    bad, depot = [], world.zone_nodes[world.depot]
    ids = [x.get('truck_id') for x in result['route_sheets']]
    n_trucks = len(result['frames'][-1]['trucks'])
    if (any(type(i) is not int or not 0 <= i < n_trucks for i in ids)
            or len(set(ids)) != len(ids) or len(ids) != n_trucks or n_trucks != config.vehicles):
        return [f'invalid truck ids in the route sheets: {ids} (frames have {n_trucks} trucks)']
    if any(type(x.get('truck_id')) is not int or x['truck_id'] not in ids for x in result['moves']):
        return ['a move belongs to an unknown truck']
    invalid_closures = closure_errors(result, closures)
    if invalid_closures:
        return invalid_closures
    first = result['frames'][0]
    if first['in_vans'] or any(t['load'] for t in first['trucks']) or any(t['node'] != depot for t in first['trucks']):
        bad.append('vans do not start empty at the depot')
    picked = dropped = 0
    last_drop = None
    for sheet in result['route_sheets']:
        load, clock = 0, -1.0
        for st in sheet['stops']:
            if st['minute'] < clock - tol:
                bad.append(f"van {sheet['truck_id']}: stops out of order")
            clock = st['minute']
            if st['action'] == 'pickup':
                load += st['quantity']
                picked += st['quantity']
            elif st['action'] == 'dropoff':
                load -= st['quantity']
                dropped += st['quantity']
                last_drop = max(last_drop or 0.0, st['minute'])
            if not 0 <= load <= config.capacity:
                bad.append(f"van {sheet['truck_id']}: load {load} at minute {st['minute']}")
        mv = [x for x in result['moves'] if x['truck_id'] == sheet['truck_id']]
        for st in sheet['stops']:       # a stop happens where the van physically is: the destination of its last finished move
            here = world.depot
            for x in sorted((x for x in mv if x['arrival'] is not None and x['arrival'] <= st['minute'] + tol),
                            key=lambda x: x['arrival']):
                here = x['destination']
            if st['action'] in ('pickup', 'dropoff') and st['zone'] != here:
                bad.append(f"van {sheet['truck_id']}: {st['action']} in zone {st['zone']} at minute {st['minute']} "
                           f"but the van is in zone {here}")
            # an aborted leg (arrival None) ends where the next leg of this van starts; the last one never ended
            ends = [x['arrival'] if x['arrival'] is not None else (mv[i + 1]['departure'] if i + 1 < len(mv) else math.inf)
                    for i, x in enumerate(mv)]
            if any(x['departure'] + tol < st['minute'] < e - tol for x, e in zip(mv, ends)):
                bad.append(f"van {sheet['truck_id']}: stop at minute {st['minute']} while moving")
        end, zone_at = 0.0, world.depot
        for x in mv:
            # after an aborted leg the van stands at an unrecorded mid-graph node: only the time order is checkable
            if x['departure'] < end - tol or (zone_at is not None and x['origin'] != zone_at):
                bad.append(f"van {sheet['truck_id']}: move {x['id']} is not contiguous")
            if x['arrival'] is not None:
                end, zone_at = x['arrival'], x['destination']
            else:
                end, zone_at = x['departure'], None
        if not math.isclose(sum(x['distance_km'] for x in mv), sheet['distance_km'], abs_tol=1e-2):
            bad.append(f"van {sheet['truck_id']}: distance differs from the sum of moves")
        if sheet['stops'] and load != result['frames'][-1]['trucks'][sheet['truck_id']]['load']:
            bad.append(f"van {sheet['truck_id']}: final load differs from the stop ledger")
    if not math.isclose(sum(s['distance_km'] for s in result['route_sheets']), m['distance_km'], abs_tol=1e-2):
        bad.append('total distance is not the sum over vans')
    aboard = result['frames'][-1]['in_vans']
    if picked != dropped + aboard:
        bad.append('picked != dropped + aboard')
    last = result['frames'][-1]
    if sum(last['stock']) + last['in_vans'] + last['in_rides'] + sum(last['depot'].values()) != sum(world.initial):
        bad.append('stock is not conserved')
    if m['completed'] and not math.isclose(m['makespan_minutes'], last_drop or 0.0, abs_tol=1e-2):
        bad.append('makespan is not the last drop')
    if not m['completed'] and m['makespan_minutes'] is not None:
        bad.append('false makespan for an unfinished run')
    if m['completed'] and aboard:
        bad.append('completed with cargo aboard')
    return bad + verify_edges(world, config, result, tol, closures)


def closures_from_events(result):
    """Closed intervals recovered from the event log (only real availability changes are logged)."""
    opened, out = {}, []
    for e in result.get('events', []):
        if e['kind'] == 'road_closed':
            opened[e['road_id']] = e['minute']
        elif e['kind'] == 'road_opened' and e['road_id'] in opened:
            start = opened.pop(e['road_id'])
            out.append(dict(road_id=e['road_id'], minute=start, duration=e['minute'] - start))
    out += [dict(road_id=r, minute=m, duration=1e12) for r, m in opened.items()]
    return out


def verify_edges(world, config, result, tol=1e-3, closures=None):
    """Edge-level physical replay of a task-mode result (reads only the result, the World and the closure list)."""
    invalid_closures = closure_errors(result, closures)
    if invalid_closures:
        return invalid_closures
    bad, nodes = [], world.graph['nodes']
    tol2 = max(tol, 2e-3)
    closures = list(closures or []) + closures_from_events(result)     # explicit scenario closures + logged ones
    out = {}
    for a, b, km, coords, rid, sens in world.graph['edges']:
        out.setdefault(a, []).append((b, km, coords, rid, sens))
    offset = (world.start_hour - 7) * 60
    horizon = world.horizon

    def closed(rid, t):
        return any(c['road_id'] == rid and c['minute'] + tol2 < t < c['minute'] + c['duration'] - tol2 for c in closures)

    def minutes(km, sens, t):
        return [km / config.speed_kmh * 60 * (1 + sens * (traffic_level(x + offset) - 1)) for x in (t - tol2, t, t + tol2)]

    depot, ledger = world.zone_nodes[world.depot], []
    nums = [x for m in result['moves'] for x in (m['departure'], m['distance_km'], *[v for sg in m['segments']
            for v in (sg['departure'], sg['arrival'])])] + [st['minute'] for sh in result['route_sheets'] for st in sh['stops']]
    nums += [m['arrival'] for m in result['moves'] if m['arrival'] is not None] + [f['minute'] for f in result['frames']]
    if any(not isinstance(x, (int, float)) or not math.isfinite(x) or x < -tol2 for x in nums):
        return ['a time or distance is not a finite non-negative number']
    frames = [f['minute'] for f in result['frames']]
    if frames != sorted(frames) or frames[-1] < horizon - tol2 or frames[-1] > horizon + tol2:
        bad.append(f'frames must run in order up to the horizon {horizon} (last frame at {frames[-1]})')
    for sh in result['route_sheets']:
        if not -tol2 <= sh['vehicle_minutes'] <= horizon + tol2:
            bad.append(f'van {sh["truck_id"]}: vehicle_minutes {sh["vehicle_minutes"]} outside 0..{horizon}')
    for sheet in result['route_sheets']:
        vid, cur, clock, timeline, km_total = sheet['truck_id'], depot, 0.0, [], 0.0
        for mv in sorted((m for m in result['moves'] if m['truck_id'] == vid), key=lambda m: m['id']):
            if mv['path'][0] != nodes[cur]:
                bad.append(f'van {vid} move {mv["id"]}: starts at {mv["path"][0]} not at node {cur}')
            if len(mv['roads']) != len(mv['segments']):
                bad.append(f'van {vid} move {mv["id"]}: roads/segments length differ')
            km_move = 0.0
            if mv['departure'] > horizon + tol2 or mv['completed'] and (mv['arrival'] is None or mv['arrival'] > horizon + tol2):
                bad.append(f'van {vid} move {mv["id"]}: work after the horizon {horizon}')
            for rid, seg in zip(mv['roads'], mv['segments']):
                if seg['departure'] > horizon + tol2 or seg['arrival'] < seg['departure'] - tol2:
                    bad.append(f'van {vid} move {mv["id"]}: segment {rid} starts after the horizon or ends before it starts')
                    break
                hit = [e for e in out.get(cur, []) if e[3] == rid and e[2] == seg['path']]
                if not hit:
                    bad.append(f'van {vid} move {mv["id"]}: segment {rid} is not an edge leaving node {cur}')
                    break
                b, km, _, _, sens = hit[0]
                if seg['departure'] < clock - tol2:
                    bad.append(f'van {vid} move {mv["id"]}: segment overlaps the previous one')
                if not any(abs(seg['arrival'] - seg['departure'] - x) < 2 * tol2 for x in minutes(km, sens, seg['departure'])):
                    bad.append(f'van {vid} move {mv["id"]}: edge {rid} driven in {seg["arrival"] - seg["departure"]:.3f} min')
                if closed(rid, seg['departure']):
                    bad.append(f'van {vid} move {mv["id"]}: entered closed road {rid} at {seg["departure"]}')
                if seg['arrival'] <= horizon + tol2:
                    km_move += km
                else:
                    km_move += km * max(0.0, min(1.0, (horizon - seg['departure']) / (seg['arrival'] - seg['departure'])))
                timeline.append((seg['departure'], seg['arrival'], cur, b))
                clock, cur = seg['arrival'], b
            if abs(km_move - mv['distance_km']) > 1e-2:
                bad.append(f'van {vid} move {mv["id"]}: distance {mv["distance_km"]} but edges give {km_move:.4f}')
            km_total += km_move
            if mv['completed'] and cur != world.zone_nodes[mv['destination']]:
                bad.append(f'van {vid} move {mv["id"]}: completed at node {cur}, not in zone {mv["destination"]}')
        if abs(km_total - sheet['distance_km']) > 1e-2:
            bad.append(f'van {vid}: sheet distance {sheet["distance_km"]} != edges {km_total:.4f}')
        last_event = 0.0
        for st in sheet['stops']:
            t = st['minute']
            if t > horizon + tol2:
                bad.append(f'van {vid}: {st["action"]} at {t} after the horizon {horizon}')
            if any(d + tol2 < t < a - tol2 for d, a, _, _ in timeline):
                bad.append(f'van {vid}: {st["action"]} at {t} while driving')
            before = [x for x in timeline if x[1] <= t + tol2]
            node = before[-1][3] if before else depot
            if st['action'] in ('pickup', 'dropoff'):
                if node != world.zone_nodes[st['zone']]:
                    bad.append(f'van {vid}: {st["action"]} in zone {st["zone"]} at {t} but the van is at node {node}')
                arrived = before[-1][1] if before else 0.0
                if t + tol2 < max(arrived, last_event) + config.stop_minutes + config.handling_minutes * st['quantity']:
                    bad.append(f'van {vid}: {st["action"]} at {t} shorter than stop + handling x quantity')
                last_event = t
                ledger.append((t, 1 if st['action'] == 'dropoff' else 0, st['zone'],
                               st['quantity'] if st['action'] == 'dropoff' else -st['quantity']))
    stock = list(result['frames'][0]['stock'])
    if stock != list(world.initial):
        bad.append('first frame stock differs from the initial stock')
    for t, _, z, dq in sorted(ledger, key=lambda x: (x[0], -x[1])):
        stock[z] += dq
        if stock[z] < 0:
            bad.append(f'zone {z} stock negative at {t}')
    if stock != result['frames'][-1]['stock']:
        bad.append('per-zone stock replay differs from the last frame')
    m = result['metrics']
    if m['completed'] and (m['makespan_minutes'] is None or m['makespan_minutes'] > horizon + tol2):
        bad.append('completed run with a makespan after the horizon')
    targets = world.target_schedule[0][1]       # in force at the horizon, the same rule as Sim.active_targets
    for minute, values in world.target_schedule:
        if minute <= horizon:
            targets = values
    rem = sum(max(0, t - s) for t, s in zip(targets, stock))
    if rem != m['remaining_imbalance']:
        bad.append(f'remaining_imbalance {m["remaining_imbalance"]} != replay {rem}')
    if m['completed'] != (rem == 0 and result['frames'][-1]['in_vans'] == 0):
        bad.append('completed flag inconsistent with the replay')
    return bad
