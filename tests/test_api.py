from fastapi.testclient import TestClient
import pytest

from backend import api


@pytest.fixture
def client(monkeypatch):
    bundle = {"zones": [], "dates": ["2024-06-10"], "depot": 0,
              "distances": [[0, 1], [1, 0]], "paths": {"0:0": [], "0:1": [[-93.2, 45], [-93.21, 45]], "1:0": [], "1:1": []},
              "scenarios": {"2024-06-10": {"initial": [4, 0], "trips": [["a", 5, 10, 0, 1]],
                             "targets": [[0, 4] for _ in range(24)], "day_type": "weekday", "snapshot_time": ["2024-06-10T07:00:00-05:00"]}},
              "profiles": {}, "manifest": {"training_dates": ["2024-06-03"], "evaluation_dates": ["2024-06-10"]}}
    monkeypatch.setattr(api, "load_bundle", lambda: bundle)
    monkeypatch.setattr(api, "load_map", lambda: {"roads": [], "water": []})
    api.calculate.cache_clear()
    return TestClient(api.app)


def test_bootstrap_and_comparison_use_same_input(client):
    response = client.get("/api/bootstrap")
    assert response.status_code == 200
    assert response.json()["dates"] == ["2024-06-10"]
    response = client.post("/api/compare", json={"date": "2024-06-10", "iterations": 20})
    assert response.status_code == 200
    results = response.json()["results"]
    assert set(results) == {"none", "greedy", "sa"}
    assert len({r["metrics"]["initial_scooters"] for r in results.values()}) == 1
    assert all(r["metrics"]["constraint_violations"] == 0 for r in results.values())


@pytest.mark.parametrize("body", [
    {"date": "../../secret"}, {"date": "2024-06-10", "iterations": 1000000},
    {"date": "2024-06-10", "capacity": 0}, {"date": "2024-06-10", "speed_kmh": -1},
    {"date": "2024-06-10", "fleet_fraction": 1.5}, {"date": "2024-06-10", "extra": True},
])
def test_invalid_requests_are_rejected(client, body):
    assert client.post("/api/compare", json=body).status_code == 422


def test_unknown_date_and_health(client):
    assert client.post("/api/compare", json={"date": "2024-01-01"}).status_code == 422
    assert client.get("/api/health").json()["status"] == "ok"


def test_missing_data_returns_actionable_error(client, monkeypatch):
    def missing():
        raise FileNotFoundError()
    monkeypatch.setattr(api, "load_bundle", missing)
    assert client.get("/api/bootstrap").status_code == 503


def test_parallel_budget_returns_429(client):
    api.RUN_SLOTS.acquire()
    api.RUN_SLOTS.acquire()
    try:
        assert client.post("/api/compare", json={"date": "2024-06-10"}).status_code == 429
    finally:
        api.RUN_SLOTS.release()
        api.RUN_SLOTS.release()
