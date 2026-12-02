"""The forecast policy must value prevented energy refusals without rewarding removal itself."""
from dataclasses import replace

import pytest

from backend.dispatch import DispatchConfig, Sim
from test_dispatch_model import forecast_world


def scenario(penalty=100, expected=0.6, maintenance=False):
    w = forecast_world([0, expected], stock=(1, 1), targets=(0, 0))
    w.start_hour = 10
    cfg = DispatchConfig(mode='operations', battery=True, method='greedy', vehicles=1,
                         energy_penalty=penalty, empty_penalty=0, soc_min=1, soc_max=1, health_min=1,
                         return_weight=1)
    sim = Sim(w, cfg, [])
    if maintenance:
        # A missing unit awaiting replacement: this is the same penalised service gap.
        dead = sim.zone_scooters[1].pop()
        dead.where, dead.zone = 'depot', None
        sim.depot_wait.append(dead)
        sim.maint[1] = 1
    else:
        sim.zone_scooters[1][0].soc = 0
    return sim


@pytest.mark.parametrize('maintenance', [False, True])
def test_fractional_forecast_energy_need_can_justify_replacement(maintenance):
    sim = scenario(maintenance=maintenance)
    plan = sim.plan(sim.idle_vans())
    assert plan[0][0] == dict(kind='relocate', src=0, dst=1, qty=1)
    # Rounded inventory targets are zero, but a forecast energy refusal is still costly.
    assert sim.targets == [0, 0]
    no_penalty = scenario(penalty=0, maintenance=maintenance)
    assert not any(no_penalty.plan(no_penalty.idle_vans()).values())


def test_no_expected_demand_does_not_pay_for_battery_movement():
    sim = scenario(expected=0)
    assert not any(sim.plan(sim.idle_vans()).values())


def test_energy_value_accounts_for_loss_at_donor_and_does_not_reward_collection():
    sim = scenario()
    state = dict(have=[1, 0], low=[0, 1], maintenance=[0, 0], need=1)
    assert sim.gain('relocate', 0, 1, 1, state, [0, 0.6]) == pytest.approx(61.92)
    # Moving the last usable unit out of another energy-limited zone loses service there.
    state['low'][0] = 1
    assert sim.gain('relocate', 0, 1, 1, state, [1, 0.6]) < 0
    # Collection is not a replacement and may not claim the avoided refusal penalty.
    assert sim.gain('collect', 1, 0, 1, state, [0, 0.6]) == sim.unit_value


def test_battery_disabled_does_not_invent_energy_benefit():
    sim = scenario()
    sim.c = replace(sim.c, battery=False)
    state = dict(have=[1, 0], low=[0, 1], maintenance=[0, 0], need=0)
    assert sim.gain('relocate', 0, 1, 1, state, [0, 0.6]) == pytest.approx(1.92)


@pytest.mark.parametrize('method', ['greedy', 'sa'])
def test_replacement_prevents_an_actual_refusal_and_improves_final_objective(method):
    control = scenario()
    control.c = replace(control.c, method='none')
    control.w.requests = [['request', 100, 5, 1, 1, 1]]
    reference = control.run()
    sim = scenario()
    sim.c = replace(sim.c, method=method, iterations=30)
    sim.w.requests = control.w.requests
    result = sim.run()
    assert reference['metrics']['energy_blocked'] == 1
    assert result['metrics']['served'] == 1 and result['metrics']['energy_blocked'] == 0
    assert result['metrics']['distance_km'] > 0
    assert result['metrics']['objective'] > reference['metrics']['objective']
    assert result['metrics']['constraint_violations'] == 0
