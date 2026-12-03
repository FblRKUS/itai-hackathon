"""FastAPI router of the dispatch model: GET /api/dispatch/bootstrap, POST /api/dispatch/run."""

from dataclasses import asdict
from functools import lru_cache
import gzip
import json
from pathlib import Path
import threading
from time import perf_counter
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.dispatch import PERIODS, DispatchConfig, make_world, run_dispatch

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/processed/dispatch'
LEGACY_MAP = ROOT / 'data/processed/experiment/map.json'
RUN_SLOTS = threading.BoundedSemaphore(2)
RUN_CACHE_SIZE = 4  # minute snapshots make multi-day results large; bound retained histories
router = APIRouter(prefix='/api/dispatch')


class Closure(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    road_id: Annotated[str, Field(min_length=1, max_length=40)]
    minute: Annotated[float, Field(ge=0, le=4320)]
    duration: Annotated[float, Field(ge=5, le=240)]


class DispatchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    date: Annotated[str, Field(pattern=r'^2024-\d{2}-\d{2}$')]
    mode: Literal['task', 'operations'] = 'task'
    period: Literal['full_day', 'morning', 'daytime', 'evening', 'night'] = 'morning'
    fleet_size: Annotated[int, Field(ge=150, le=200)] = 175
    vehicles: Annotated[int, Field(ge=2, le=5)] = 3
    capacity: Literal[10] = 10
    speed_kmh: Annotated[float, Field(ge=5, le=40)] = 20
    days: Annotated[int, Field(ge=1, le=3)] = 1
    battery: bool = False
    iterations: Annotated[int, Field(ge=20, le=800)] = 200
    seed: Annotated[int, Field(ge=0, le=2147483647)] = 42
    environment_seed: Annotated[int, Field(ge=0, le=2147483647)] = 2026
    charging_places: Annotated[int, Field(ge=1, le=40)] = 20
    charge_minutes: Annotated[float, Field(ge=60, le=480)] = 240
    van_cost_multiplier: Annotated[float, Field(ge=1, le=3)] = 1.5
    refusal_penalty: Annotated[float, Field(ge=0, le=1000)] = 100
    return_weight: Annotated[float, Field(ge=0, le=3)] = 1.1
    return_to_depot: bool | None = None   # None: soft return on in operations, off in task
    closures: Annotated[list[Closure], Field(max_length=10)] = []

    @model_validator(mode='after')
    def consistent(self):
        if self.mode == 'task' and (self.days != 1 or self.battery):
            raise ValueError('Task mode is one slot without batteries')
        return self


@lru_cache(maxsize=1)
def load_bundle():
    with gzip.open(DATA / 'bundle.json.gz', 'rt') as stream:
        return json.load(stream)


@lru_cache(maxsize=1)
def road_list():
    bundle = load_bundle()
    seen = {}
    for u, v, km, coords, road_id, _ in bundle['graph']['edges']:
        seen.setdefault(road_id, dict(path=[[round(x, 5), round(y, 5)] for x, y in coords]))
    names = bundle.get('road_names', {})
    return [dict(id=k, name=names.get(k), **v) for k, v in seen.items()]


@lru_cache(maxsize=1)
def water():
    return json.loads(LEGACY_MAP.read_text()).get('water', []) if LEGACY_MAP.exists() else []


def require_bundle():
    try:
        return load_bundle()
    except FileNotFoundError:
        raise HTTPException(503, 'Dispatch data is not prepared. Run make dispatch-data.') from None


@router.get('/bootstrap')
def bootstrap():
    bundle = require_bundle()
    depot_node = bundle['graph']['nodes'][bundle['zone_nodes'][bundle['depot']]]
    return dict(zones=bundle['zones'], dates=bundle['dates'], depot=bundle['depot'], depot_position=depot_node,
                manifest=bundle['manifest'], map=dict(roads=road_list(), water=water()))


@lru_cache(maxsize=RUN_CACHE_SIZE)
def calculate(key):
    # The slot is taken inside the cached function: a cached answer needs no slot, and a refusal (an exception)
    # is never cached.
    if not RUN_SLOTS.acquire(blocking=False):
        raise HTTPException(429, 'Two calculations are already running. Try again in a few seconds.')
    try:
        return compute(key)
    finally:
        RUN_SLOTS.release()


def compute(key):
    request = DispatchRequest.model_validate_json(key)
    bundle = load_bundle()
    world = make_world(bundle, request.date, request.mode, request.period, request.fleet_size, request.days,
                       request.environment_seed, battery=request.battery)
    closures = [c.model_dump() for c in request.closures]
    results, config = {}, None
    for method in ('none', 'greedy', 'sa'):
        config = DispatchConfig(mode=request.mode, method=method, vehicles=request.vehicles, capacity=request.capacity,
                                speed_kmh=request.speed_kmh, iterations=request.iterations, seed=request.seed,
                                environment_seed=request.environment_seed, battery=request.battery,
                                charging_places=request.charging_places, charge_minutes=request.charge_minutes,
                                van_cost_multiplier=request.van_cost_multiplier, return_weight=request.return_weight,
                                return_to_depot=request.return_to_depot, frame_interval=1,
                                energy_penalty=request.refusal_penalty, empty_penalty=request.refusal_penalty)
        started = perf_counter()
        try:
            result = run_dispatch(world, config, closures)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        result['metrics']['runtime_ms'] = round((perf_counter() - started) * 1000, 2)
        results[method] = result
    payload = dict(date=request.date, mode=request.mode, period=request.period, start_hour=world.start_hour,
                horizon=world.horizon, config={**asdict(config), 'method': 'all', 'return_to_depot': request.return_to_depot if request.return_to_depot is not None
                                              else request.mode == 'operations', 'fleet_size': request.fleet_size,
                                              'days': request.days, 'refusal_penalty': request.refusal_penalty,
                                              'closures': [c.model_dump() for c in request.closures]},
                results=results)
    # Retain the wire representation instead of thousands of nested snapshot dictionaries.
    # Returning it directly also avoids FastAPI walking/serialising the same cached tree again.
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')


@router.post('/run')
def run(request: DispatchRequest):
    bundle = require_bundle()
    dates = bundle['dates']
    if request.date not in dates:
        raise HTTPException(422, 'Select one of the prepared weekdays.')
    if request.mode == 'operations' and dates.index(request.date) + request.days > len(dates):
        raise HTTPException(422, 'The experiment extends beyond the consecutive weekdays in the dataset.')
    period_start, period_end = PERIODS[request.period]
    task_hours = period_end - period_start if period_end > period_start else (period_end - period_start) % 24
    horizon = task_hours * 60 if request.mode == 'task' else 1440 * request.days
    known = {r['id'] for r in road_list()}
    for closure in request.closures:
        if closure.road_id not in known:
            raise HTTPException(422, f'Unknown road {closure.road_id}.')
        if closure.minute >= horizon:
            raise HTTPException(422, 'The closure starts beyond the experiment horizon.')
    return Response(content=calculate(request.model_dump_json()), media_type='application/json')
