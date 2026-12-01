.PHONY: setup run dev test benchmark data build

setup:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.lock
	cd frontend && npm ci && npm run build

run:
	.venv/bin/uvicorn backend.api:app --host 127.0.0.1 --port 8000

dev:
	.venv/bin/uvicorn backend.api:app --reload --host 127.0.0.1 --port 8000

build:
	cd frontend && npm run build

test:
	.venv/bin/python -m pytest --cov=backend --cov-report=term-missing
	cd frontend && npm run build

benchmark:
	.venv/bin/python scripts/benchmark.py

data:
	.venv/bin/python scripts/prepare_experiment.py
