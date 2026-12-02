"""Local FastAPI application. No network access is needed during a replay."""

from dataclasses import asdict
from functools import lru_cache
import json
import gzip
from pathlib import Path
import threading
from time import perf_counter
from typing import Annotated

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, ConfigDict, Field

from backend.dispatch_api import router as dispatch_router
from backend.engine import Config, Scenario, Trip, simulate

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed/experiment"
RUN_SLOTS = threading.BoundedSemaphore(2)
app = FastAPI(title="Minneapolis Dispatch", version="0.1.0")
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=3)
app.include_router(dispatch_router)


@app.exception_handler(RequestValidationError)
def invalid_request(request, error):
    # the default handler echoes the raw input, which cannot be serialized for NaN/inf
    detail = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


@lru_cache(maxsize=1)
def load_bundle():
    with gzip.open(DATA / "bundle.json.gz", "rt") as stream:
        return json.load(stream)


@lru_cache(maxsize=1)
def load_map():
    return json.loads((DATA / "map.json").read_text())


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    date: Annotated[str, Field(pattern=r"^2024-\d{2}-\d{2}$")]
    capacity: Annotated[int, Field(ge=1, le=50)] = 20
    speed_kmh: Annotated[float, Field(ge=5, le=40)] = 20
    fleet_fraction: Annotated[float, Field(ge=0.1, le=1)] = 1
    iterations: Annotated[int, Field(ge=20, le=800)] = 300
    seed: Annotated[int, Field(ge=0, le=2147483647)] = 42


def scenario_for(bundle, date):
    data = bundle["scenarios"][date]
    return Scenario(initial=data["initial"], trips=[Trip(*row) for row in data["trips"]],
                    targets=data["targets"], distances=bundle["distances"], depot=bundle["depot"])


@lru_cache(maxsize=24)
def calculate(date, capacity, speed_kmh, fleet_fraction, iterations, seed):
    bundle = load_bundle()
    scenario = scenario_for(bundle, date)
    results = {}
    for method in ["none", "greedy", "sa"]:
        config = Config(method=method, capacity=capacity, speed_kmh=speed_kmh,
                        fleet_fraction=fleet_fraction, iterations=iterations, seed=seed)
        started = perf_counter()
        result = simulate(scenario, config)
        result["metrics"]["runtime_ms"] = round((perf_counter() - started) * 1000, 2)
        result["config"] = asdict(config)
        result["paths"] = {f"{move['origin']}:{move['destination']}": bundle["paths"][f"{move['origin']}:{move['destination']}"]
                           for move in result["moves"]}
        results[method] = result
    return dict(date=date, snapshot_time=bundle["scenarios"][date]["snapshot_time"],
                start_hour=7, horizon=900, results=results)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "dataset_present": (DATA / "bundle.json.gz").exists(),
        "dispatch_dataset_present": (ROOT / "data/processed/dispatch/bundle.json.gz").exists(),
    }


@app.get("/api/bootstrap")
def bootstrap():
    try:
        bundle = load_bundle()
        return {"zones": bundle["zones"], "dates": bundle["dates"], "depot": bundle["depot"],
                "profiles": bundle["profiles"], "manifest": bundle["manifest"], "map": load_map()}
    except FileNotFoundError:
        raise HTTPException(503, "Данные ещё не подготовлены. Запустите scripts/prepare_experiment.py.") from None


@app.post("/api/compare")
def compare(request: RunRequest):
    try:
        if request.date not in load_bundle()["dates"]:
            raise HTTPException(422, "Выберите дату из подготовленного периода.")
    except FileNotFoundError:
        raise HTTPException(503, "Подготовленный срез данных отсутствует.") from None
    if not RUN_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Уже выполняются два расчёта. Повторите через несколько секунд.")
    try:
        return calculate(**request.model_dump())
    finally:
        RUN_SLOTS.release()


if (ROOT / "frontend/dist/assets").exists():
    app.mount("/assets", StaticFiles(directory=ROOT / "frontend/dist/assets"), name="assets")


@app.get("/")
@app.get("/legacy")
def index():
    page = ROOT / "frontend/dist/index.html"
    if page.exists():
        return FileResponse(page)
    raise HTTPException(503, "Соберите интерфейс: cd frontend && npm ci && npm run build")
