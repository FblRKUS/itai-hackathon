"""Measure one local backend process (POSIX ps), including its bounded result cache.

Starts an owned loopback-only uvicorn child and always terminates it. No requests
go to a deployed service. Timings on a busy development laptop are not a VPS SLA.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import tempfile
import threading
from time import monotonic, perf_counter, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.dispatch_api import RUN_CACHE_SIZE  # noqa: E402


def process_value(pid, field):
    return subprocess.check_output(
        ["ps", "-o", f"{field}=", "-p", str(pid)], text=True
    ).strip()


def cpu_seconds(pid):
    value = process_value(pid, "time").replace("-", ":")
    return sum(float(part) * factor for part, factor in zip(
        reversed(value.split(":")), (1, 60, 3600, 86400)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "data/processed/backend-profile/summary.json"))
    args = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    command = [sys.executable, "-m", "uvicorn", "backend.api:app",
               "--host", "127.0.0.1", "--port", str(port), "--workers", "1"]
    samples, stop = [], threading.Event()
    stages = []
    with tempfile.TemporaryFile(mode="w+") as log:
        proc = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)

        def sample():
            while not stop.is_set():
                try:
                    samples.append((monotonic(), int(process_value(proc.pid, "rss")) / 1024))
                except (subprocess.CalledProcessError, ValueError):
                    return
                stop.wait(0.25)

        thread = threading.Thread(target=sample, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 30
            while True:
                if proc.poll() is not None or monotonic() >= deadline:
                    log.seek(0)
                    raise RuntimeError("Backend failed to start: " + log.read()[-2000:])
                try:
                    with urlopen(base + "/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (OSError, HTTPError):
                    sleep(0.1)

            def request(payload):
                start = perf_counter()
                req = Request(base + "/api/dispatch/run",
                              data=json.dumps(payload).encode(),
                              headers={"Content-Type": "application/json"})
                with urlopen(req, timeout=300) as response:
                    body = response.read()
                    result = json.loads(body)
                    return dict(status=response.status, wall_seconds=round(perf_counter() - start, 3),
                                response_mib=round(len(body) / 1024**2, 3),
                                metrics={m: {k: result["results"][m]["metrics"][k]
                                             for k in ("requests", "served", "remaining_imbalance",
                                                       "distance_km", "runtime_ms")}
                                         for m in ("none", "greedy", "sa")})

            def stage(name, operation, config=None):
                before = int(process_value(proc.pid, "rss")) / 1024
                start, cpu = monotonic(), cpu_seconds(proc.pid)
                result = operation()
                end = monotonic()
                after = int(process_value(proc.pid, "rss")) / 1024
                peaks = [rss for t, rss in samples if start <= t <= end]
                entry = dict(name=name, wall_seconds=round(end - start, 3),
                             cpu_seconds=round(cpu_seconds(proc.pid) - cpu, 3),
                             rss_before_mib=round(before, 1), rss_after_mib=round(after, 1),
                             peak_rss_mib=round(max([before, after] + peaks), 1),
                             result=result)
                if config is not None:
                    entry["request"] = config
                stages.append(entry)
                print(json.dumps({k: v for k, v in entry.items() if k not in ("result", "request")}), flush=True)

            stage("idle_after_health", lambda: sleep(0.5))
            with urlopen(base + "/api/dispatch/bootstrap", timeout=30) as response:
                assert response.status == 200
                response.read()
            stage("loaded_bootstrap", lambda: sleep(0.5))
            task = dict(date="2024-06-10", mode="task", period="daytime",
                        fleet_size=175, vehicles=3, iterations=200, seed=42, environment_seed=2026)
            heavy = dict(date="2024-06-10", mode="operations", days=3, battery=True,
                         fleet_size=200, vehicles=5, iterations=800, seed=42, environment_seed=2026)
            stage("task_cold", lambda: request(task), task)
            stage("task_cached", lambda: request(task), task)
            stage("operations_3_days_high_budget", lambda: request(heavy), heavy)
            stage("operations_3_days_cached", lambda: request(heavy), heavy)

            def fill_cache():
                results = []
                for i in range(16):
                    payload = dict(task if i % 2 else heavy, environment_seed=5000 + i)
                    results.append(request(payload))
                return results

            stage("sixteen_distinct_runs_with_eviction", fill_cache,
                  dict(requests=16, cache_limit=RUN_CACHE_SIZE, alternating="3-day operations/high budget and task/default", environment_seeds=[5000, 5015]))

            def concurrent():
                with ThreadPoolExecutor(max_workers=2) as pool:
                    return list(pool.map(request, [dict(heavy, environment_seed=9000 + i) for i in range(2)]))

            stage("two_concurrent_uncached_high_budget", concurrent,
                  dict(**heavy, environment_seeds=[9000, 9001]))
            output = dict(
                source_revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                sha256={p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
                        for p in ("backend/api.py", "backend/dispatch_api.py", "backend/dispatch.py",
                                  "data/processed/dispatch/bundle.json.gz")},
                environment=dict(platform=platform.platform(), python=platform.python_version(),
                                 machine=platform.machine(), logical_cpus=os.cpu_count(),
                                 server_processes=1, rss_unit="MiB (ps RSS KiB / 1024)"),
                limitations=["Development host may be busy with other work; timings are not a VPS SLA.",
                             "RSS samples every 250 ms can miss brief peaks; this is not a load/soak test.",
                             f"One uvicorn process, two dispatch calculation slots, cache maxsize{RUN_CACHE_SIZE} per process.",
                             "Profile uses the public default single-trip planner; benchmark CLI jobs are separate."],
                peak_rss_mib=round(max(rss for _, rss in samples), 1), stages=stages)
            path = Path(args.out)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n")
            print(f"Saved {path}; observed process peak {output['peak_rss_mib']} MiB", flush=True)
        finally:
            stop.set()
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            thread.join(timeout=2)


if __name__ == "__main__":
    main()
