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
    """Per scooter: depot arrival, charge interval, release, final state (SINGLE-CYCLE fixture only).

    Charge start is inferred from the model rule duration = charge_minutes x (1 - soc0); verify() checks it against
    the frames. Event/release counts per scooter are kept so that verify() can reject anything but exactly one
    charge and one release per charged scooter instead of letting a later record overwrite an earlier one."""
    done, release = {}, {}
    for e in result['events']:
        if e['kind'] == 'charge_complete':
            done.setdefault(re.search(r's\d+', e['text']).group(), []).append(e['minute'])
    for x in result['depot_releases']:
        release.setdefault(x['id'], []).append(x)
    initial = {s['id']: s for s in result['initial_scooters']}
    final = {s['id']: s for s in result['final_scooters']}
    arrival = [s['minute'] for sheet in result['route_sheets'] for s in sheet['stops']
               if s['action'] == 'dropoff' and s['job'] == 'collect']
    out = []
    for i, s0 in initial.items():
        d, r = done.get(i, []), release.get(i, [])
        one = d[0] if len(d) == 1 else None
        out.append(dict(id=i, soc_start=s0['soc'], charge_events=len(d), release_events=len(r), charge_complete=one,
                        charge_start=round(one - CHARGE_MIN * (1 - s0['soc']), 3) if one is not None else None,
                        release_minute=r[0]['minute'] if len(r) == 1 else None,
                        release_soc=r[0]['soc'] if len(r) == 1 else None,
                        final_soc=final[i]['soc'], final_health=final[i]['health'], final_km=final[i]['km'],
                        final_state=final[i]['state'], cycles=final[i]['cycles']))
    return out, sorted(arrival)


CHECKS = ('conservation_every_frame', 'queue_when_places_busy', 'no_instant_energy', 'soc_rise_bounded_by_places',
          'charging_cost_equals_added_energy', 'released_only_full_and_after_charge', 'next_rental_from_released_unit',
          'rented_after_release')


def supported(units, arrivals, frames):
    """This verifier understands exactly the fixture's cycle: every scooter is collected, charged once, released
    once. Anything else (missing/duplicate events, second cycle, no frames, no collect arrival) is unsupported."""
    return bool(frames and arrivals) and all(
        u['charge_events'] == 1 and u['release_events'] == 1 and u['cycles'] == 1 for u in units) and len(units) == N


def verify(result):
    """Invariants of the single-cycle fixture; fails CLOSED. Returns the 8 checks plus `single_cycle_supported`.

    If the result is not the one-collect/one-charge/one-release cycle of this fixture (or is malformed) every check
    is False: the tool is not a generic audit and never certifies a different cycle."""
    closed = {**{k: False for k in CHECKS}, 'single_cycle_supported': False}
    try:
        m, frames = result['metrics'], result['frames']
        units, arrivals = lifecycle(result)
        if not supported(units, arrivals, frames):
            return closed
        rate = PLACES / CHARGE_MIN
        rises = [N * (b['mean_soc'] - a['mean_soc']) - rate * (b['minute'] - a['minute'])
                 for a, b in zip(frames, frames[1:])]
        cost_expected = sum(1 - u['soc_start'] for u in units)
        rented = [u for u in units if u['final_km'] > 0]
        return dict(
            conservation_every_frame=all(sum(f['stock']) + f['in_transit'] + sum(f['depot'].values()) == N
                                         for f in frames) and m['constraint_violations'] == 0,
            queue_when_places_busy=max(f['depot']['queued'] for f in frames) >= N - PLACES
            and max(f['depot']['charging'] for f in frames) == PLACES,
            no_instant_energy=all(u['charge_start'] >= min(arrivals) - 1e-6 for u in units)
            and all(u['charge_complete'] - u['charge_start'] >= CHARGE_MIN - 1e-6 for u in units),
            soc_rise_bounded_by_places=max(rises) <= 1e-4,
            charging_cost_equals_added_energy=abs(m['charging_cost'] - cost_expected) < 1e-6,
            released_only_full_and_after_charge=all(
                u['release_soc'] == 1 and u['release_minute'] >= u['charge_complete'] - 1e-6 for u in units),
            next_rental_from_released_unit=bool(rented) and all(
                abs(u['final_soc'] - (1 - u['final_km'] / (RANGE * u['final_health']))) < 1e-5 for u in rented),
            rented_after_release=m['served'] == 2 and all(u['release_minute'] < REQUESTS[1][1] for u in rented),
            single_cycle_supported=True)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return closed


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
