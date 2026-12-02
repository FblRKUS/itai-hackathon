"""BENCH-03 / ECON-01 / DEMO-03: pairing identity, null makespan, aggregation, sensitivity plumbing, charging fixture."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import benchmark_dispatch as bd  # noqa: E402
import charging_demo as demo  # noqa: E402
import dispatch_sensitivity as ds  # noqa: E402
from backend.dispatch import DispatchConfig, run_dispatch  # noqa: E402

BUNDLE = ROOT / 'data/processed/dispatch/bundle.json.gz'
needs_data = pytest.mark.skipif(not BUNDLE.exists(), reason='dispatch bundle not prepared')


def row(method, objective, battery=True, target='forecast', **extra):
    base = dict(mode='operations', date='2024-06-10', period='morning', environment_seed=2026, days=3,
                battery=battery, target_model=target, method=method, runtime_ms=1.0, makespan_minutes=None,
                completed=None, objective=objective, remaining_imbalance=0)
    base.update(extra)
    return base


# ---- pairing identity --------------------------------------------------------------------
def test_pairing_keeps_battery_and_target_dimensions_when_mixed():
    rows = []
    for i, (battery, target) in enumerate([(True, 'forecast'), (True, 'fleet'), (False, 'forecast'), (False, 'fleet')]):
        rows += [row('greedy', 10, battery, target), row('sa', 10 + (i - 1), battery, target)]   # diffs -1, 0, 1, 2
    out = bd.paired(rows, 'sa', 'greedy', 'objective', lower_better=False)
    assert out == dict(pairs=4, first_better=2, first_worse=1, ties=1, mean_difference=0.5)
    # the retired 4-field key collapsed these into one pair and kept only the last row
    assert len({(r['mode'], r['date'], r['period'], r['environment_seed']) for r in rows}) == 1


@pytest.mark.parametrize('field,other', [('mode', 'task'), ('date', '2024-06-11'), ('period', 'night'),
                                         ('environment_seed', 2027), ('days', 1), ('battery', False),
                                         ('target_model', 'fleet'), ('speed_kmh', 25), ('condition', 'cap15')])
def test_pair_key_changes_with_every_scenario_dimension_but_not_with_method_or_outcome(field, other):
    a = row('greedy', 1, speed_kmh=20, condition='base')
    assert bd.pair_key(a) == bd.pair_key(row('sa', 99, speed_kmh=20, condition='base', runtime_ms=500, sa_seed=7,
                                            served=3, makespan_minutes=12.0))
    assert bd.pair_key(a) != bd.pair_key({**a, field: other})


def test_duplicate_method_in_one_scenario_is_an_error_not_a_silent_overwrite():
    with pytest.raises(ValueError):
        bd.paired([row('greedy', 1), row('greedy', 2), row('sa', 3)], 'sa', 'greedy', 'objective')


# ---- null makespan and aggregation ---------------------------------------------------------
def test_null_makespan_is_excluded_from_means_and_pairs_not_treated_as_zero():
    rows = [row('greedy', 0, environment_seed=1, makespan_minutes=100.0, completed=True),
            row('sa', 0, environment_seed=1, makespan_minutes=80.0, completed=True),
            row('greedy', 0, environment_seed=2, makespan_minutes=None, completed=False),
            row('sa', 0, environment_seed=2, makespan_minutes=50.0, completed=True),
            row('greedy', 0, environment_seed=3, makespan_minutes=None, completed=False),
            row('sa', 0, environment_seed=3, makespan_minutes=None, completed=False)]
    out = bd.paired(rows, 'sa', 'greedy', 'makespan_minutes')
    assert out['pairs'] == 1 and out['mean_difference'] == -20.0     # only seed 1 has two makespans
    full = {k: 0 for k in bd.KEYS}
    summ = bd.summarize([{**full, **r} for r in rows])
    assert summ['greedy']['completed_runs'] == 1 and summ['sa']['completed_runs'] == 2
    assert summ['greedy']['makespan_minutes']['mean'] == 100.0                 # not (100+0+0)/3
    assert summ['sa']['makespan_minutes']['mean'] == 65.0 and summ['sa']['makespan_minutes']['max'] == 80.0


def test_summary_aggregates_follow_the_data_and_differ_between_methods():
    full = {k: 0 for k in bd.KEYS}
    rows = [{**full, 'method': m, 'runtime_ms': t, 'objective': o}
            for m, vals in (('none', [(1, 0), (2, 4)]), ('greedy', [(10, 6), (30, 8)]), ('sa', [(5, -2), (7, 2)]))
            for t, o in vals]
    s = bd.summarize(rows)
    assert s['greedy']['objective'] == dict(mean=7.0, std=1.0, min=6, max=8)
    assert s['sa']['objective'] == dict(mean=0.0, std=2.0, min=-2, max=2)
    assert s['none']['runtime_ms']['mean'] == 1.5 and s['greedy']['runtime_ms']['mean'] == 20.0
    assert len({s[m]['objective']['mean'] for m in s}) == 3
    # mutating one input changes exactly that aggregate
    rows[2]['objective'] = 8
    assert bd.summarize(rows)['greedy']['objective']['mean'] == 8.0


def test_sensitivity_pairs_every_sa_seed_with_the_single_greedy_row():
    rows = [row('greedy', 10, condition='base'), row('none', 0, condition='base')]
    rows += [row('sa', v, condition='base', sa_seed=s) for s, v in ((42, 12), (43, 9), (44, 10))]
    rows += [row('greedy', 5, condition='iter50'), row('sa', 7, condition='iter50', sa_seed=42)]   # other condition
    base = [r for r in rows if r['condition'] == 'base']
    assert ds.paired_vs(base, 'sa', 'greedy', 'objective', False) == dict(
        pairs=3, first_better=1, first_worse=1, ties=1, mean_difference=0.3333)
    assert ds.paired_vs(rows, 'sa', 'greedy', 'objective', False)['pairs'] == 4      # conditions never cross
    with pytest.raises(ValueError):
        ds.paired_vs(base + [row('greedy', 11, condition='base')], 'sa', 'greedy', 'objective')


def test_seed_spread_and_stats_ignore_nulls():
    rows = [row('sa', 0, condition='c', sa_seed=s, remaining_imbalance=v, completed=v == 0)
            for s, v in ((1, 0), (2, 3), (3, 1))]
    out = ds.seed_spread(rows)
    assert out == dict(scenarios=1, remaining_range_mean=3, remaining_range_max=3, completed_flag_disagrees=1)
    assert ds.stats([None, 2, 4]) == dict(n=2, mean=3, std=1, min=2, max=4)
    assert ds.stats([None]) == dict(n=0)


def test_existing_216_run_corpus_summary_is_reproduced_by_the_fixed_pairing():
    runs = ROOT / 'data/processed/dispatch-benchmark/runs.json'
    if not runs.exists():
        pytest.skip('legacy dispatch benchmark not present')
    rows = json.loads(runs.read_text())
    stored = json.loads((runs.parent / 'summary.json').read_text())
    assert len(rows) == 216
    task = [r for r in rows if r['mode'] == 'task']
    assert bd.paired(task, 'sa', 'greedy', 'remaining_imbalance') == \
        stored['task']['paired_sa_vs_greedy']['remaining_imbalance']
    for b in (True, False):
        for t in ('forecast', 'fleet'):
            part = [r for r in rows if r['mode'] == 'operations' and r['battery'] == b and r['target_model'] == t]
            name = f"{'batteries' if b else 'no_batteries'}_{t}_targets"
            assert bd.paired(part, 'sa', 'greedy', 'objective', False) == \
                stored['operations'][name]['paired_sa_vs_greedy_objective']
    # mixing all four operations variants in one call now pairs all 3 seeds x 4 variants instead of collapsing
    ops = [r for r in rows if r['mode'] == 'operations']
    assert bd.paired(ops, 'sa', 'greedy', 'objective', False)['pairs'] == 12


# ---- economics: repricing a fixed trajectory equals re-running the engine ----------------------
def demo_row(config):
    return run_dispatch(demo.build_world(), config)['metrics']


def test_reprice_reproduces_engine_objective_for_fixed_trajectory_under_other_rates():
    kw = dict(mode='operations', method='greedy', battery=True, soc_min=0, soc_max=0, health_min=1, health_max=1,
              charge_minutes=60, charging_places=2, unit_value=1e6, return_to_depot=False)
    base = demo_row(DispatchConfig(**kw))
    assert base['relocated'] + base['deployed'] > 0 and base['van_cost'] > 0 and base['terminal_return_cost'] > 0
    assert ds.reprice(base, 1.5, 100) == pytest.approx(base['objective'], abs=1e-3)
    for van, pen in ((3.0, 100), (0.5, 300), (1.5, 0)):
        again = demo_row(DispatchConfig(**kw, van_cost_multiplier=van, energy_penalty=pen, empty_penalty=pen))
        assert again['distance_km'] == base['distance_km']             # the trajectory really is unchanged
        assert ds.reprice(base, van, pen) == pytest.approx(again['objective'], abs=1e-2)
    assert ds.reprice(base, 3.0, 100) != pytest.approx(base['objective'], abs=1)


# ---- sensitivity plumbing on the real Minneapolis bundle ---------------------------------------
@needs_data
def test_job_shares_one_world_across_methods_and_marks_brief_scope():
    dates = bd.bundle()['dates']
    cond = {**ds.TASK_BASE, 'capacity': 15}
    rows = ds.job(('task', dates[0], 'night', 2026, 1, False, 'forecast', 'cap15', cond, (42, 43)))
    assert [r['method'] for r in rows] == ['none', 'greedy', 'sa', 'sa']
    assert len({r['world_sha'] for r in rows}) == 1
    assert {r['scope'] for r in rows} == {'outside_brief'} and rows[0]['capacity'] == 15
    assert [r['sa_seed'] for r in rows] == [None, None, 42, 43]
    assert all(isinstance(r['runtime_ms'], float) and r['constraint_violations'] == 0 for r in rows)
    brief = ds.job(('task', dates[0], 'night', 2026, 1, False, 'forecast', 'base', ds.TASK_BASE, (42,)))
    assert {r['scope'] for r in brief} == {'brief_default'}
    assert brief[0]['world_sha'] == rows[0]['world_sha']          # capacity does not alter the scenario input
    assert ds.paired_vs(rows, 'sa', 'greedy', 'remaining_imbalance')['pairs'] == 2
    with pytest.raises(RuntimeError):
        ds.check_shared_worlds(rows + [{**rows[0], 'world_sha': 'tampered'}])


@needs_data
def test_build_jobs_is_bounded_and_marks_every_condition():
    dates = bd.bundle()['dates']
    jobs = ds.build_jobs([dates[0], dates[2]], [2026, 2027], [2026, 2027, 2028], 3)
    assert len(jobs) == len(ds.TASK_CONDITIONS) * 4 * 2 * 2 + len(ds.OPS_CONDITIONS) * 2 * 3
    names = {j[7] for j in jobs}
    assert names == set(ds.TASK_CONDITIONS) | set(ds.OPS_CONDITIONS)
    assert {ds.scope_of(j[8]) for j in jobs if j[7] in ('cap15', 'cap20')} == {'outside_brief'}
    assert {ds.scope_of(j[8]) for j in jobs if j[7] in ('veh4', 'veh5')} == {'brief_alternative'}
    assert {ds.scope_of(j[8]) for j in jobs if j[7] in ('base', 'iter50', 'iter800', 'speed15', 'speed25')} == {'brief_default'}
    assert ds.scope_of({**ds.TASK_BASE, 'vehicles': 6}) == 'outside_brief'


@needs_data
def test_analyze_small_run_has_separate_quality_and_runtime_and_nonconstant_values():
    dates = bd.bundle()['dates']
    jobs = [('task', dates[0], p, 2026, 1, False, 'forecast', 'base', ds.TASK_BASE, (42,))
            for p in ('daytime', 'morning')]
    rows = [r for j in jobs for r in ds.job(j)]
    out = ds.analyze(rows)['task']['base']
    assert 'runtime' in out and 'quality' in out and 'runtime_ms' not in out['quality']['none']['quality']
    assert out['quality']['none']['quality']['remaining_imbalance']['mean'] > out['quality']['greedy']['quality'][
        'remaining_imbalance']['mean']
    assert out['quality']['greedy']['completed_runs'] <= out['quality']['greedy']['runs'] == 2
    assert out['runtime']['sa']['mean_ms'] > 0 and out['scenarios'] == 2


# ---- DEMO-03: synthetic charging fixture ---------------------------------------------------------
@pytest.fixture(scope='module')
def charged():
    return run_dispatch(demo.build_world(), demo.build_config('greedy'))


def _tamper(result, mutate):
    bad = deepcopy(result)
    mutate(bad)
    return bad


def test_charging_demo_runs_the_full_cycle_and_all_invariants_hold(charged):
    m = charged['metrics']
    assert (m['collected'], m['charged'], m['deployed'], m['served'], m['energy_blocked']) == (6, 6, 6, 2, 1)
    assert all(demo.verify(charged).values()) and set(demo.verify(charged)) == {*demo.CHECKS, 'single_cycle_supported'}
    assert max(f['depot']['queued'] for f in charged['frames']) == 4          # 6 units, 2 places
    assert all(r['soc'] == 1 for r in charged['depot_releases']) and len(charged['depot_releases']) == 6
    # staggered completion in waves of two: no more than 2 batteries per 60 minutes
    done = sorted(e['minute'] for e in charged['events'] if e['kind'] == 'charge_complete')
    assert all(done[i + 2] - done[i] >= demo.CHARGE_MIN - 1e-6 for i in range(len(done) - 2))
    assert m['charging_cost'] == pytest.approx(6.0)


def test_charging_demo_verifier_detects_broken_results(charged):
    assert not demo.verify(_tamper(charged, lambda r: r['frames'][10]['stock'].__setitem__(1, 99)))[
        'conservation_every_frame']
    assert not demo.verify(_tamper(charged, lambda r: r['depot_releases'][0].update(soc=0.5)))[
        'released_only_full_and_after_charge']
    assert not demo.verify(_tamper(charged, lambda r: r['metrics'].update(charging_cost=0.0)))[
        'charging_cost_equals_added_energy']
    # energy appearing instantly: a frame whose mean SOC jumps to 100%
    assert not demo.verify(_tamper(charged, lambda r: r['frames'][5].update(mean_soc=1.0)))[
        'soc_rise_bounded_by_places']
    # a charge finishing before it could physically have started
    first = next(i for i, e in enumerate(charged['events']) if e['kind'] == 'charge_complete')
    assert not demo.verify(_tamper(charged, lambda r: r['events'][first].update(minute=1.0)))['no_instant_energy']


def test_charging_demo_is_synthetic_deterministic_and_does_not_force_the_planner():
    a, b = demo.export(), demo.export()
    assert a == b and a['label'].startswith('SYNTHETIC')
    # with the default planning value the planner refuses the collection: nothing is faked
    refused = a['greedy_default_unit_value']['metrics']
    assert refused['collected'] == 0 and refused['charged'] == 0 and refused['served'] == 0
    assert refused['objective'] == a['none']['metrics']['objective']
    # the stress fixture is not a verdict on dispatching: the exported objectives are simply reported
    assert a['greedy']['metrics']['objective'] != a['none']['metrics']['objective']


def _closed(result):
    out = demo.verify(result)          # must return, never raise
    assert set(out) == {*demo.CHECKS, 'single_cycle_supported'}
    return not any(out.values())


def _drop_first_charge_event(r):
    r['events'].remove(next(e for e in r['events'] if e['kind'] == 'charge_complete'))


def _duplicate_release(r):
    r['depot_releases'].append({**r['depot_releases'][0], 'minute': r['depot_releases'][0]['minute'] + 5})


def _second_charge_cycle(r):
    first = next(e for e in r['events'] if e['kind'] == 'charge_complete')
    r['events'].append({**first, 'minute': first['minute'] + 300})
    r['final_scooters'][0]['cycles'] = 2


def test_verifier_fails_closed_on_unsupported_cycles_instead_of_raising_or_certifying(charged):
    """Pre-patch: a missing charge_complete raised TypeError (None arithmetic); a second cycle or duplicate
    release silently overwrote the earlier one and could still verify the wrong cycle."""
    for name, mutate in dict(
            missing_charge_event=_drop_first_charge_event,
            missing_collect_arrival=lambda r: [st.update(job='relocate') for sh in r['route_sheets']
                                               for st in sh['stops'] if st['action'] == 'dropoff'],
            no_frames=lambda r: r.update(frames=[]),
            frame_without_depot=lambda r: r['frames'][3].pop('depot'),
            duplicate_release=_duplicate_release,
            second_charge_cycle=_second_charge_cycle,
            missing_release=lambda r: r['depot_releases'].pop(),
            missing_metric=lambda r: r['metrics'].pop('charging_cost')).items():
        assert _closed(_tamper(charged, mutate)), name


def test_verifier_is_cycle_specific_not_a_generic_audit_and_still_flags_single_defects(charged):
    ok = demo.verify(charged)
    assert ok['single_cycle_supported'] and all(ok.values())
    late = _tamper(charged, lambda r: [x.update(minute=450.0) for x in r['depot_releases']])
    out = demo.verify(late)
    assert out['single_cycle_supported'] and not out['rented_after_release'] and out['conservation_every_frame']
    assert not demo.verify(_tamper(charged, lambda r: r['initial_scooters'].pop()))['single_cycle_supported']
    # the honest default-policy refusal is a different, unsupported shape: not certified as a cycle
    refused = run_dispatch(demo.build_world(), demo.build_config('greedy', unit_value=None))
    assert _closed(refused) and refused['metrics']['collected'] == 0
