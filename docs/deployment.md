# Docker and backend resources

The user specified the server: **1 CPU and 2 GiB RAM**. This is a starting configuration for the demonstration with **one uvicorn process**, subject to latency checks on the target machine. The measurements below were made on macOS/arm64, so exact times do not transfer. Application algorithms run on CPU.

## Running locally in Docker

```sh
docker compose up --build
```

The application is available at http://127.0.0.1:8000. `PORT=8080 docker compose up --build` changes the host port. `/api/health` checks that both legacy and dispatcher datasets exist. The container runs without root, with a read-only filesystem, one worker and limits of 1 CPU / 2 GiB RAM.

Local Docker smoke was performed on December 2, 2026: `docker compose config`, `docker compose build --no-cache`, startup to `healthy`; `/`, `/api/health`, `/api/dispatch/bootstrap` and `/api/dispatch/run` respond. Bootstrap contains 87 neighborhoods and 13 178 road segments. The locally built image is 109 MiB (`linux/arm64`). The target server is `x86_64`; GitHub Actions builds the image on `ubuntu-latest` (`linux/amd64`) for delivery to the server.

```sh
docker compose down
```

The build context excludes `.venv`, `node_modules`, `data/raw` and local internal files. The runtime image contains production Python dependencies, built `frontend/dist` and `data/processed`.

GitHub Actions builds the frontend and container on pull requests to `main` and version tags `v*`, then checks container endpoints. Ordinary pushes to a working branch trigger nothing. At the team’s request, backend pytest and frontend unit tests are temporarily disabled because of their duration. A version tag starts the release chain and publishes the image to GHCR.

Delivery follows tag publication: the runner retrieves the image from GHCR, sends it over SSH using `docker save | docker load`, updates production Compose and waits for `healthy`. If the new container fails to become healthy, the previous image is restored. The server needs no GHCR pull token. The SSH secret and verified host key are configured; `DEPLOY_ENABLED=true`. In `v0.1.0`, deploy stopped because of a multiline `APP_IMAGE`; the fix passes a single reference such as `ghcr.io/owner/repo:tag`. `v0.1.1` passed build, smoke, GHCR publication and SSH deployment; the container is healthy at `127.0.0.1:8000`.

On the server, nginx proxies `itai.fblrkus.ru` to loopback; production Compose does not expose the application port externally. Configuration is in [deploy/nginx/itai.fblrkus.ru.conf](../deploy/nginx/itai.fblrkus.ru.conf); after installation, Certbot added TLS and HTTP-to-HTTPS redirection. Checked December 2, 2026: `nginx -t`, external `/` returning `200`, `/api/health` reporting `ok`; the Let’s Encrypt certificate expires March 2, 2027, with automatic renewal configured. Details: DEPLOY-02 in `docs/table.md`.

### Release v0.1.3, December 2, 2026

At the user’s instruction, [PR #6](https://github.com/FblRKUS/itai-hackathon/pull/6) was merged into main (`52638be`). Tag `v0.1.3` triggered [Actions 46857896292](https://github.com/FblRKUS/itai-hackathon/actions/runs/46857896292): frontend build, container smoke, image publication and server delivery/healthcheck all succeeded. The release included the README’s SA explanation and fresh screenshot, per-minute playback, a clear recalculation button and intact street labels.

External checks with TLS verification enabled: `/api/health` returns `ok`; `/` serves `/assets/index-BDecRnu0.js`, with SHA-256 matching the local production build (`d21cff0e…ce002b`). Daytime `/api/dispatch/run` (June 10, task/daytime, iterations=20) returns 421 frames per strategy, minutes 0–420 without gaps or constraint violations; none/greedy/SA remainders: 33/0/0, `frame_interval=1`, `multistop=false`.

The external site’s browser check covered “Apply and recalculate” and its explanation, 1 min/s speed and playback: consecutive clock changes 10:13→10:14→10:15→10:16 at 1002/1002/1001 ms intervals. Playback was stopped afterward; the console had no errors. These checks do not replace QA-01 on another participant’s machine, target-container memory measurements or an independent multistop audit. Local pre-release tests: frontend 30 passed + build; backend 299 passed and one known archived-trace failure QA-09. Final translation I18N-01 / D-20 is not yet included in the release.

## Measurement, December 1, 2026

Recipe: `.venv/bin/python scripts/profile_backend.py`. The script starts its own process on a free loopback port, makes 22 dispatch API calls, samples RSS through ps every 250 ms, then stops its server. Original backend: e1c467c (code e937d37); exact backend/data SHA-256 and environment: [summary.json](../data/processed/backend-profile/summary.json). The script is fixed at commit 190f19d. Other work on the laptop could affect latency.

| Stage | Observed peak RSS |
| --- | ---: |
| After health, before map loading | 69.8 MiB |
| After bootstrap | 124.5 MiB |
| Normal daytime task: 175 scooters, 3 vans, SA200 | 273.1 MiB |
| Operations: 3 days, batteries, 200 scooters, 5 vans, SA800 | 303.7 MiB |
| 16 different cached requests: 8 task and 8 operations | **511.3 MiB** |
| 2 simultaneous uncached operations after warmup | 468.3 MiB |

The daytime request took 1.66 s (CPU 1.64 s), repeat 0.10 s. The three-day request took 1.78 s, repeat 0.51 s. Two simultaneous heavy requests took 2.47 s together. These are local times on the specified machine, not a promise of the same VPS speed or a load SLA.

RSS is memory of an individual Python process; OS, reverse proxy, Docker and other applications are excluded. Brief peaks between 250 ms samples may be missed. The 16 requests form a mixed profile, not a proven maximum for all valid parameters. Available 2 GiB leaves headroom relative to the observed 0.5 GiB. On 1 CPU, simultaneous calculations share a core; avoid several heavy recalculations at once during the demo and check latency on the actual machine.

## Per-minute web API frames, December 2, 2026 (UX-09)

After the web API changed to `frame_interval=1`, the same recipe was repeated: `.venv/bin/python scripts/profile_backend.py --out .work/reports/ux-09-backend-profile.json`. Working base `3c24e79` with UX-09 changes, macOS/arm64, Python 3.14.2; the detailed report with code/input SHA-256 is local, not in Git. This measures one process without a container; tests ran concurrently, and times are not an SLA.

| Stage | Observed peak RSS |
| --- | ---: |
| Bootstrap | 133.6 MiB |
| Daytime task, 175 scooters / 3 vans / SA200 | 288.8 MiB |
| Operations, 3 days / 200 scooters / 5 vans / SA800 | 409.6 MiB |
| 16 different cached results (8 task + 8 operations) | **1049.4 MiB** |
| Two simultaneous heavy calculations after filling the cache | 1048.0 MiB |

All 22 calls succeeded. Per-minute frames increased memory and response size: the earlier 511.3 MiB peak does not describe the current version. The observed peak of about 1.03 GiB is below the 2 GiB limit, but target x86_64 container checks remain necessary; do not increase cache size or worker count without new measurements.

## Prepared response cache, December 2, 2026 (PERF-01)

The user’s server screenshot: uvicorn about 730 MiB RSS, MemAvailable about 252 MiB, about 550 MiB swap used, CPU idle about 96%. This is limited memory headroom on a shared server; occupied swap alone does not prove current latency or a CPU shortage.

Instead of 16 results with nested Python frames, the web cache retains at most 4 serialized UTF-8 JSON responses. The API serves them directly with the same `application/json`; fields, values and per-minute frames are preserved. The cache holds no result object trees and avoids repeated serialization. Two computation slots and one worker are retained.

Repeat recipe: `.venv/bin/python scripts/profile_backend.py --out .work/reports/perf-01-wire-profile.json`; one macOS/arm64 process, Python 3.14.2, current working version with OPT-02/PERF-01. The 22 API calls include a normal task, three-day operations with SA800, 16 different inputs causing cache eviction, and two simultaneous heavy calculations. All responses succeeded. Peak RSS **709.3 MiB** versus UX-09’s 1049.4 MiB (about 32% lower), RSS after the final stage 449.4 MiB. This is not the isolated effect of caching: the new planner performs more transfers; the load scenario and API inputs are retained, but OPT-02 changed model behavior.

Repeat task: 0.034 s (CPU 0.01 s); repeat three-day response of 17.2 MiB: 0.281 s (CPU 0.01 s). Cold heavy SA800 took 16.234 s (CPU 15.92 s), two simultaneous requests 34.693 s in total; heavy recalculation waiting grew with planner activity. Exact VPS latency is not promised. Limiting the cache to 4 Python results before switching to JSON gave a peak of 743.8 MiB; serialized caching further sped repeat delivery.

The local measurement does not establish whole-system use or exact Linux-container RSS; other services remain on the server. A new release restarts the process and clears the old cache; occupied swap may remain afterward. Automatic `swapoff` is unnecessary. Full local profiles with code hashes are in ignored `.work/reports/`, not Git.

## Container settings

### Negotiated gzip compression (PERF-02)

GZipMiddleware at level 3 is enabled for responses of at least 1000 bytes. The browser negotiates gzip and decompresses JSON automatically; `Accept-Encoding: identity` requests receive original JSON. Vary accounts for the encoding variant. The cache remains limited to four prepared uncompressed JSON responses; gzip does not change the model, frames or metrics.

At QA-10 settings after OPT-03, the three-day response is 17.373 MiB uncompressed and 0.675 MiB gzipped (about 3.9% of original size). Local calculation and serialization of all three methods took 8.33 s; this is not VPS timing. The test compares decompressed gzip with ordinary JSON for the same cached request, checking Content-Encoding and size reduction. External speed of the new release needs a separate check; DEPLOY-04’s 77.66/15.68 s concern the earlier delivery without negotiated compression.

- One uvicorn worker runs on 1 CPU: each process has its own graph and cache. The API allows up to 2 simultaneous dispatch calculations and **4 cached JSON responses** per process (PERF-01; formerly 16 nested Python results); avoid several heavy parallel runs on the server.
- Frontend builds in a separate stage; runtime serves built frontend/dist with FastAPI. Prepared data is included in the image; raw-cache, `.venv` and `node_modules` are excluded.
- HEALTHCHECK checks both datasets. Compose configures the port, restart and logs. Domain/TLS and integration with the existing reverse proxy are determined during actual deployment.
- Bulk benchmark CLI runs are separate work; their process pool is outside these web-service recommendations.

QA-01 was closed on December 2, 2026 following user confirmation: the working Docker/Linux server was accepted as an independent environment (D-23). Rehearsal on the presenter’s machine and memory/latency monitoring on target `x86_64` remain separate checks. The local build context contained 27.8 MB; `data/raw`, environments and node_modules were excluded.

## External v0.1.5 verification (DEPLOY-05)

Release workflow [46870282825](https://github.com/FblRKUS/itai-hackathon/actions/runs/46870282825) succeeded; tag v0.1.5, main 3bfeffa (PR #8). Checked December 2, 2026 over normal TLS at https://itai.fblrkus.ru: health ok, both datasets present, public JS SHA-256 matches the local OPT-03 build. Content-Encoding and Vary confirm gzip negotiation; decompressed API JSON is valid.

At exact QA-10 settings (3 days, 200 scooters, 5 vans, 5 km/h, SA260, batteries, cost ×1.5, return ×1, seeds 42/2026), SA served 464 of 488 requests and traveled 205.9495 km; 7 energy and 17 ordinary refusals, total penalty 2400, objective −1981.4379. All three methods have 4321 per-minute frames, cargo 0–10, no violations, service_penalty = 100 × unserved. The repeated decompressed response matched byte-for-byte.

Total external request time with negotiated compression: first 24.63 s, repeat 2.72 s; this includes computation, queue and network, not an isolated CPU measurement or SLA. Earlier 77.66/15.68 s belong to v0.1.4 and another model version, so they are not an isolated gzip-effect measurement.


## English release v0.1.6, December 3, 2026

[PR #11](https://github.com/FblRKUS/itai-hackathon/pull/11) merged at `cfa6a4c`. Tag v0.1.6 completed frontend build, Docker smoke, GHCR publication and server deployment successfully: [Actions 47039045283](https://github.com/FblRKUS/itai-hackathon/actions/runs/47039045283). The release includes the English UI/API and the existing PR #10 fixes; benchmark inputs and results remain frozen at their recorded revisions.

External checks over normal TLS at https://itai.fblrkus.ru confirmed health ok and both datasets present, `lang="en"`, and the public asset `/assets/index-B-982iVk.js` matching the local production build by SHA-256. Browser inspection of the public page confirmed the English heading and no visible Cyrillic. An invalid road returned the English message “Unknown road __unknown__.”.

Representative task: June 10, daytime, 175 scooters, 3 vans, 20 km/h, SA200, seeds 42/2026, road 17049 closed at minute 30 for 120 min. All methods returned 421 minute frames, cargo 0–10 and zero constraint violations; event logs are English. SA: 148.5364 km, makespan 189.0819 min, 1 replan.

Representative operations: one day, batteries enabled, 175 scooters, 3 vans, 20 km/h, SA200, penalty 100. All methods returned 1441 frames, zero violations and `service_penalty = 100 × unserved`; SA served 140/142, with 2 refusals and total penalty 200. These are release checks, not a new benchmark.

Full network request times were 8.94 s for the task and 7.60 s for operations; they include computation and transport, not isolated CPU time or an SLA. Translation validation also passed 401 backend tests, 32 frontend tests, production build and nine full before/after deterministic result comparisons (only event text excluded).

## Smooth map playback v0.1.7, December 3, 2026

[PR #12](https://github.com/FblRKUS/itai-hackathon/pull/12) merged at `3dc83e3`. Tag `v0.1.7` completed frontend build, container smoke, image publication and server deployment: [Actions 47075249009](https://github.com/FblRKUS/itai-hackathon/actions/runs/47075249009). The release includes continuous timed-road playback, compact directional vans, clickable occupied-road highlights, an optional schematic customer-trip layer and the fixed two-row van status strip (UX-11/UX-12). The simulation model, coefficients and frozen benchmark artifacts remain unchanged.

External TLS checks confirmed healthy API and public JS/CSS byte hashes matching the local production build: `/assets/index-DYjWH4sq.js` (SHA-256 `64a1660b0037e0e3c8857488ba9742cc17367bd34c6b58832a88978a9b2d3eb1`) and `/assets/index-D0h2_QPA.css` (SHA-256 `8d1add2f4ec9fe719a38fad94901e457add20ec41a7d6557d31f23fbe5b96c01`). Public browser playback advanced and stopped normally, with no console errors. At minutes 0/30/200, status content changed between two rows and one, while its height remained 70 px and map top/height stayed identical.

API smoke used June 10, 175 scooters, 3 vans and 20 iterations per method. Daytime task with road 17049 closed at minute 30.3866 for 120 min returned 421 frames per method and closure events; customer traces were empty. One-day operations with batteries returned 1441 frames per method and 135/139/140 served rides for none/greedy/SA. Each served-ride trace count equals its served metric, and active rides match every frame's `in_rides`. Both modes had cargo 0–10 and zero constraint violations for all methods. Customer curves remain schematic zone connections, not observed GPS or street routes. These are release checks, not a new benchmark.
