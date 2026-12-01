"""SYNTHETIC deterministic charging stress fixture (DEMO-03): collect -> depot queue -> charge -> 100% release -> rental.

NOT observed Minneapolis behaviour and NOT a result of the historical comparison: a hand-built two-zone graph where
six fully depleted scooters stand in the demand zone, the depot has 2 charging places and charging takes 60 min.
It uses the unchanged World/run_dispatch API. The planner collects only because the planning value of one unit is
raised to 60 (`unit_value`, documented synthetic condition); with the default value it refuses, and that outcome is
exported next to it. The fixture does not claim the cycle is profitable: the exported objective is compared to `none`.
Writes data/processed/charging-demo/demo.json (no API schema: a plain export for README/UI authors).
"""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.dispatch import DispatchConfig, World, run_dispatch  # noqa: E402

N, PLACES, CHARGE_MIN, HORIZON, RANGE = 6, 2, 60, 600, 50
REQUESTS = [['r_before', 5, 5, 1, 1, 3],      # demand zone is dead at minute 5: honest energy refusal
            ['r_after1', 400, 5, 1, 1, 5],    # after redeploy: rent a 100% scooter for 5 km
            ['r_after2', 420, 5, 1, 1, 5]]


def build_world():
    """Zone 0 = depot (node 0), zone 1 = demand (node 2), 6 km apart; all six scooters start dead in zone 1."""
    def edge(u, v, rid, km):
        return [u, v, km, [[-93 + u * .01, 45 + v * .001], [-93 + v * .01, 45 + u * .001]], rid, 0]
    edges = []
    for u, v, rid, km in [(0, 1, 'a', 3), (1, 2, 'b', 3), (1, 3, 'e', 4), (3, 2, 'd', 4)]:
        edges += [edge(u, v, rid, km), edge(v, u, rid, km)]
    nodes = [[-93, 45], [-92.99, 45], [-92.98, 45], [-92.99, 45.01]]
    return World(graph=dict(nodes=nodes, edges=edges), zone_nodes=[0, 2], distances=[[0, 6], [6, 0]],
                 initial=[0, N], target_schedule=[(0, [0, N])], depot=0, horizon=HORIZON,
                 requests=[list(r) for r in REQUESTS])


def build_config(method='greedy', unit_value=60):
    return DispatchConfig(mode='operations', method=method, battery=True, soc_min=0, soc_max=0, health_min=1,
                          health_max=1, charge_minutes=CHARGE_MIN, charging_places=PLACES, capacity=10,
                          unit_value=unit_value, return_to_depot=False, nominal_range_km=RANGE)


def lifecycle(result):
    """Per scooter: pickup, depot arrival, charge interval, release, final state. Charge start is inferred from the
    model rule duration = charge_minutes x (1 - soc0); verify() checks it against the frame counts."""
    done = {re.search(r's\d+', e['text']).group(): e['minute'] for e in result['events'] if e['kind'] == 'charge_complete'}
    release = {x['id']: x for x in result['depot_releases']}
    initial = {s['id']: s for s in result['initial_scooters']}
    final = {s['id']: s for s in result['final_scooters']}
    arrival = [s['minute'] for sheet in result['route_sheets'] for s in sheet['stops']
               if s['action'] == 'dropoff' and s['job'] == 'collect']
    out = []
    for i, s0 in initial.items():
        d = done.get(i)
        out.append(dict(id=i, soc_start=s0['soc'], charge_complete=d,
                        charge_start=round(d - CHARGE_MIN * (1 - s0['soc']), 3) if d is not None else None,
                        release_minute=release[i]['minute'] if i in release else None,
                        release_soc=release[i]['soc'] if i in release else None,
                        final_soc=final[i]['soc'], final_health=final[i]['health'], final_km=final[i]['km'],
                        final_state=final[i]['state'], cycles=final[i]['cycles']))
    return out, sorted(arrival)


def verify(result):
    """Invariants of the cycle; each value is a bool (all must hold)."""
    m, frames = result['metrics'], result['frames']
    units, arrivals = lifecycle(result)
    charged = [u for u in units if u['charge_complete'] is not None]
    released = [u for u in units if u['release_minute'] is not None]
    rate = PLACES / CHARGE_MIN
    rises = [N * (b['mean_soc'] - a['mean_soc']) - rate * (b['minute'] - a['minute'])
             for a, b in zip(frames, frames[1:])]
    cost_expected = sum(1 - u['soc_start'] for u in charged)
    rented = [u for u in released if u['final_km'] > 0]
    return dict(
        conservation_every_frame=all(sum(f['stock']) + f['in_transit'] + sum(f['depot'].values()) == N for f in frames)
        and m['constraint_violations'] == 0,
        queue_when_places_busy=max(f['depot']['queued'] for f in frames) >= N - PLACES
        and max(f['depot']['charging'] for f in frames) == PLACES,
        no_instant_energy=all(u['charge_start'] >= min(arrivals) - 1e-6 for u in charged)
        and all(u['charge_complete'] - u['charge_start'] >= CHARGE_MIN - 1e-6 for u in charged),
        soc_rise_bounded_by_places=max(rises) <= 1e-4,
        charging_cost_equals_added_energy=abs(m['charging_cost'] - cost_expected) < 1e-6,
        released_only_full_and_after_charge=bool(released) and all(
            u['release_soc'] == 1 and u['release_minute'] >= u['charge_complete'] - 1e-6 for u in released),
        next_rental_from_released_unit=bool(rented) and all(
            abs(u['final_soc'] - (1 - u['final_km'] / (RANGE * u['final_health']))) < 1e-5 for u in rented),
        rented_after_release=m['served'] == 2 and all(
            u['release_minute'] < REQUESTS[1][1] for u in rented))


def export():
    world = build_world()
    out = dict(
        label='SYNTHETIC deterministic stress fixture; not Minneapolis data and not a benchmark result',
        fixture=dict(scooters=N, charging_places=PLACES, charge_minutes=CHARGE_MIN, horizon=HORIZON,
                     start_soc=0.0, nominal_range_km=RANGE, requests=REQUESTS, unit_value_planning=60,
                     why='historical Minneapolis slice at 50 km range rarely needs charging; this isolates the cycle'))
    for name, config in dict(none=build_config('none'), greedy=build_config('greedy'),
                             greedy_default_unit_value=build_config('greedy', unit_value=None)).items():
        r = run_dispatch(world, config)
        entry = dict(metrics=r['metrics'])
        if name == 'greedy':
            units, arrivals = lifecycle(r)
            entry.update(verification=verify(r), scooters=units, depot_arrivals=arrivals, releases=r['depot_releases'],
                         moves=[{k: m[k] for k in ('truck_id', 'action', 'departure', 'arrival', 'quantity', 'distance_km')}
                                for m in r['moves']],
                         timeline=[dict(minute=f['minute'], depot=f['depot'], stock=f['stock'], in_vans=f['in_vans'],
                                        in_rides=f['in_rides'], mean_soc=f['mean_soc'])
                                   for f in r['frames'] if f['minute'] % 15 == 0])
        out[name] = entry
    return out


def main():
    out = export()
    path = ROOT / 'data/processed/charging-demo'
    path.mkdir(parents=True, exist_ok=True)
    (path / 'demo.json').write_text(json.dumps(out, indent=1, ensure_ascii=False) + '\n')
    for name in ('none', 'greedy', 'greedy_default_unit_value'):
        m = out[name]['metrics']
        print(name, {k: m[k] for k in ('served', 'energy_blocked', 'collected', 'charged', 'deployed', 'operating_profit',
                                      'objective')})
    print(out['greedy']['verification'])


if __name__ == '__main__':
    main()
