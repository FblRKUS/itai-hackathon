.PHONY: setup run dev test benchmark data build dispatch-data dispatch-benchmark dispatch-sensitivity dispatch-multistop charging-demo shared-benchmark shared-smoke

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
	cd frontend && npm test && npm run build

benchmark:
	.venv/bin/python scripts/benchmark.py

data:
	.venv/bin/python scripts/prepare_experiment.py

dispatch-data:
	.venv/bin/python scripts/prepare_dispatch.py

dispatch-benchmark:
	.venv/bin/python scripts/benchmark_dispatch.py

dispatch-sensitivity:
	.venv/bin/python scripts/dispatch_sensitivity.py

dispatch-multistop:
	.venv/bin/python scripts/benchmark_multistop.py

charging-demo:
	.venv/bin/python scripts/charging_demo.py

shared-benchmark:
	.venv/bin/python scripts/run_shared_benchmark.py run

shared-smoke:
	.venv/bin/python scripts/run_shared_benchmark.py run --smoke --out /tmp/itai-shared-benchmark-smoke
