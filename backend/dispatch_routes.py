"""Independent checker of a finished dispatch result against the physical rules (no planner code is used)."""
import math


def verify_trace(world, config, result, tol=1e-3):
    """Replay route sheets / moves / frames of a task-mode result and return a list of violations (empty = ok).

    Checked: vans start empty at the depot; load stays within 0..capacity at EVERY stop; pickups and drops of
    each van are chronological; every move starts where the previous one ended, never before it ended; per-van
    and total distance equal the sum of its moves (partial legs included, no virtual return); units picked up =
    units dropped + units still aboard; stock is conserved in the last frame; makespan is the last drop of a
    completed run and None otherwise."""
    bad, m, depot = [], result['metrics'], world.zone_nodes[world.depot]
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
    return bad
