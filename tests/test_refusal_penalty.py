from dataclasses import replace

import pytest

from backend.dispatch import DispatchConfig, Sim, run_dispatch
from test_dispatch_model import forecast_world, two_zone


@pytest.mark.parametrize('kind', ['empty', 'energy', 'maintenance'])
def test_each_unserved_customer_is_penalised_exactly_once(kind):
    w = two_zone(initial=(0, 0) if kind == 'empty' else (1, 0), targets=(0, 0), horizon=10,
                 requests=[['r', 5, 1, 0, 1, 1]])
    c = DispatchConfig(mode='operations', method='none', battery=True, soc_min=0, soc_max=0)
    sim = Sim(w, c, [])
    if kind == 'maintenance':
        scooter = sim.zone_scooters[0].pop()
        scooter.where, scooter.zone = 'depot', None
        sim.depot_wait.append(scooter)
        sim.maint[0] = 1
    m = sim.run()['metrics']
    assert m['unserved'] == 1 and m['service_penalty'] == 100
    assert m['energy_penalty'] + m['empty_penalty'] == m['service_penalty']
    assert m['empty_penalty'] == (100 if kind == 'empty' else 0)
    assert m['objective'] == pytest.approx(m['operating_profit'] - 100 - m['terminal_return_cost'])


@pytest.mark.parametrize('method', ['greedy', 'sa'])
def test_empty_zone_service_can_pay_for_a_van_with_battery_disabled(method):
    w = forecast_world([0, 0.6], stock=(1, 0), targets=(0, 0), horizon=300)
    w.start_hour = 10
    w.requests = [['r', 100, 5, 1, 1, 1]]
    c = DispatchConfig(mode='operations', method=method, vehicles=1, iterations=30, return_weight=1)
    r = run_dispatch(w, c)
    idle = run_dispatch(w, replace(c, empty_penalty=0))
    assert idle['metrics']['distance_km'] == 0 and idle['metrics']['unserved'] == 1
    assert r['metrics']['served'] == 1 and r['metrics']['service_penalty'] == 0
    assert r['metrics']['distance_km'] > 0 and r['metrics']['constraint_violations'] == 0


@pytest.mark.parametrize('field', ['empty_penalty', 'energy_penalty'])
@pytest.mark.parametrize('value', [-1, float('nan'), float('inf')])
def test_invalid_penalty_is_rejected(field, value):
    with pytest.raises(ValueError):
        DispatchConfig(**{field: value})
