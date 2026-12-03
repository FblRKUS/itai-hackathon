# rebalance.

**Scooters where they are needed. Vans know the way.**

An educational scooter rebalancing dispatcher for Minneapolis.<br>
Introduction to AI · Innopolis University · Fall 2026 · team **secret deepseek api**

[Open demo](https://itai.fblrkus.ru/) · [Run locally](#running) · [How the AI works](#how-our-ai-works) · [Results](#results) · [Documentation](docs/README.md)

![Dispatcher: Minneapolis map, van routes and scenario metrics](docs/assets/demo/dispatch-overview-en-2026-12-03.png)

*Current interface, December 2, 2026: daytime scenario at 10:30, three vans, simulated annealing; recalculation button next to the parameters and playback at 1 min/s. Captured from a local build with a live backend. Synthetic simulation using Minneapolis geography and trips from 2024.*

## Why

After trips, scooters accumulate in some neighborhoods and run out in others. Vans move them from surplus to deficit as demand changes, roads become congested and individual segments may close.

Rebalance shows the assignments and routes produced by greedy and simulated annealing, compares them with no rebalancing, and lets you test the response to a closure directly on the map. The working scenario uses **175 scooters, three initially empty vans with capacity 10 each, and 87 neighborhoods**.

## What to try

| Action | What the dispatcher shows |
| --- | --- |
| Select morning, daytime, evening, night or a full day | Neighborhood stocks and targets, assignments and routes for each van |
| Switch none → greedy → SA | Three strategies on identical inputs; tabs change the displayed result |
| Start playback | Movement through the calculated scenario; at 1 min/s, one new simulated minute every second |
| Close a road ahead of a van | Recalculation preserving the current minute, a detour or a wait for reopening, and an event log |
| Open route sheets and comparison | Pickup/dropoff, actual distance, residual imbalance and the time all tasks finish (makespan) |
| Select operations mode for 1–3 weekdays | Customer trips, batteries, a queue and automatic charging at the depot, and illustrative economics |

The first calculation starts when the page opens. After changing parameters, click **“Apply and recalculate”** in the **“Experiment”** panel: all three strategies update, the timeline restarts from zero, and added closures are removed. The ▶ button below the map plays the calculated result.

For a short demonstration: **June 10, 2024 → rebalancing task → daytime 10:00–17:00 → 175 scooters → 3 vans → 20 km/h → seeds 42 / 2026**. Then select SA and close a segment ahead of a moving van. [Detailed script and backup screenshots](docs/demo.md).

## Architecture

```mermaid
flowchart LR
    data["Minneapolis geography and trips, 2024"] --> scenario["Scenario: stocks, targets, demand"]
    scenario --> simulation["Python / FastAPI · event-driven simulation"]
    methods["none / greedy / simulated annealing"] --> simulation
    simulation --> ui["React / TypeScript · map and route sheets"]
    ui -->|"Road closure event"| simulation
```

The two modes answer different questions: **rebalancing task** asks how to complete target transfers within a period; **operations simulation** asks how the fleet works with customer demand, charging and costs over several days. [Model and limitations](docs/model.md) · [Algorithms and the course](docs/course.md).

## How our AI works

Our AI is **a dispatcher that searches for a transfer plan using simulated annealing (SA)**. It decides **where to collect scooters, where to deliver them, how many to move, and which van to use**. Its inputs are neighborhood states, targets, available vans, the road graph and known closures; its outputs are jobs and routes.

```mermaid
flowchart TD
    state["Observation<br/>Stocks, targets, vans, roads"] --> jobs["Candidate transfers<br/>From surplus to deficit"]
    jobs --> greedy["Greedy<br/>Initial job order"]
    greedy --> current["Current plan and best found"]
    subgraph SA["Plan improvement · simulated annealing"]
        current --> neighbor["Neighboring solution<br/>Swap two jobs or relocate one"]
        neighbor --> decode["Build assignments<br/>Check stocks, capacity and time"]
        decode --> score["Evaluate solution<br/>Transfer benefit − costs − penalties"]
        score --> accept{"Accept solution?"}
        accept -->|"Better: yes; worse: with a probability"| update["Update current plan<br/>Save the best found"]
        accept -->|"No"| cool["Lower the temperature"]
        update --> cool
        cool -->|"Iterations remain"| current
    end
    cool -->|"Budget exhausted"| best["Return the best plan found"]
    best --> execution["Router and simulator<br/>Paths, movement, loading and delivery"]
    execution -->|"State changed"| state
    classDef input fill:#eff6ff,stroke:#3b82f6,color:#172238
    classDef result fill:#ecfdf5,stroke:#10b981,color:#172238
    class state,jobs input
    class best,execution result
```

1. **Build an initial plan.** The dispatcher calculates surplus and deficit, accounting for already assigned deliveries. Greedy orders possible transfers using a “more scooters for less distance” heuristic; a shared decoder chooses a van, quantity and feasible working time.
2. **Try alternatives.** SA changes the job order by swapping or relocating jobs. Each alternative is decoded into assignments again and scored: in a time-slot task, eliminating imbalance takes priority while accounting for costs and completion time; operations mode considers expected service benefit, avoided energy refusals and modeled operating costs. Jobs with no benefit or those that violate constraints may be skipped.
3. **Save the best and execute it.** Improvements are always accepted; worse solutions are sometimes allowed to escape a locally good plan. These transitions become less frequent as the temperature falls. After the specified number of iterations, the best saved solution is returned; actual paths and events are calculated separately.

<details>
<summary>Why SA sometimes accepts a worse solution</summary>

In the web dispatcher, a higher score is better. For `Δ = candidate score − current plan score`, a worse solution is accepted with probability `exp(Δ / T)`. For example, with `Δ = −2`, the probability is about 82% at temperature `T = 10` and about 14% at `T = 1`. This illustrates the formula; it is not a benchmark result.

After each step, the temperature becomes `T ← max(0.01, 0.985 × T)`. The initial temperature depends on the score scale. The interface setting controls the iteration count; the seed fixes the random changes. The best solution is stored separately from the current one, so accepting a worse solution does not itself discard an already found solution.

Main web planner implementation: [`Sim.plan`](backend/dispatch.py). Method sources: `Week 6 Lecture.pdf`, pp. 4–13; `IntroAI - Tutorial 6.pdf`, pp. 11–13. The course formula for minimization is adapted to maximize our score. [Course map and attribution rules](docs/course.md).

</details>

**When a road closes,** the router updates the available paths; a van may finish the edge it already occupies. Its route is reconsidered at the next node, and it waits or receives another reachable assignment if necessary. Plans update on simulation events. Constraints are also checked during execution: a heuristic plan score does not replace validation of actual movement.

The **none / greedy / SA** tabs provide three controls: no transfers, an initial greedy plan, and improvement of that plan through SA. Demand profiles come from historical trips; this implementation does not train a neural network. SA does not prove optimality, and quality is checked on identical scenarios. The diagram describes the web dispatcher; the shared benchmark adapter uses separate operators and criteria described in the [methodology](docs/benchmarks.md).

## Results

Final rerun of the **shared synthetic benchmark v2 — 1000 scenarios**, December 2, 2026, on clean version `d78e861`. The dataset from Egor’s team was adopted for the hackathon:

| Our method | Completed | Mean total van distance | Mean makespan |
| --- | ---: | ---: | ---: |
| Greedy | 1000 / 1000 | 77.7 km | 75.8 min |
| Simulated annealing | 1000 / 1000 | 59.9 km | 52.6 min |

All **5000 solutions** from five methods are valid and were rechecked with the original evaluator; quality was fully reproduced. SA reduced distance compared with greedy in **975 cases**, with ties in 25. Makespan does not always improve: it is secondary to distance. These are heuristic solutions; no proven optimum is claimed.

The shared benchmark and web dispatcher use different models. These numbers cannot be transferred to the Minneapolis map: some morning scenarios there remain incomplete. An incomplete run shows the remainder and no makespan. [Methodology, original artifacts, authorship and limitations](docs/benchmarks.md).

Final local dispatcher run after introducing the shared penalty: **216 main runs + 900 sensitivity runs**, with no constraint violations. In tasks, SA completed **39/60**, greedy **35/60**; morning completion was **0/15** for both. In operations with forecast targets, service and the penalized score improve relative to none, while profit falls. More SA iterations do not guarantee a better result. [Tables, parameters and limitations](docs/model.md#benchmark).

## Running

Prepared data is already in the repository. Maps and fonts are local; after dependency installation, the demo does not need internet access.

### Docker

```sh
docker compose up --build
```

Open **http://127.0.0.1:8000**. Health check: `/api/health`. Stop with `docker compose down`. Another port: `PORT=8080 docker compose up --build`. The container uses one process and is limited to 1 CPU / 2 GiB RAM.

### Python and Node.js

Requires **Python 3.12+ (except 3.14.1)**, **Node.js 20+** and npm. Tested on macOS with Python 3.14.2 / Node 24.3.0.

```sh
make setup
make run
```

Open **http://127.0.0.1:8000**. `make setup` creates `.venv`, installs dependencies from lock files and builds the interface. Stop with Ctrl+C.

For development, run `make dev`, then `cd frontend && npm run dev` in another terminal. Vite proxies the API to port 8000.

### Checks and reproduction

```sh
make test                 # backend, frontend tests and production build
make shared-smoke         # 21 control/representative cases, results in /tmp
make shared-benchmark     # shared v2: 1000 cases, 5 methods; about 10.5 min on 4 processes
```

One case with solution export and validation:

```sh
.venv/bin/python scripts/run_shared_benchmark.py solve edge_closure_detour --method sa --output /tmp/shared-solution.json
.venv/bin/python scripts/run_shared_benchmark.py evaluate edge_closure_detour /tmp/shared-solution.json
```

<details>
<summary>Experiments and data reconstruction</summary>

```sh
make dispatch-benchmark   # main local dispatcher benchmark
make dispatch-sensitivity # seeds, SA budget, speed, economics and infrastructure
make dispatch-multistop   # 540-run experiment; mode disabled in API/UI
make charging-demo        # synthetic charging cycle with checks
make dispatch-data        # reconstruct dispatcher inputs
make data                 # original two-week trip extract
make benchmark            # legacy replay, a different model
```

Geography is prepared separately: [sources and recipe](docs/references/geography.md). The legacy replay remains at `/legacy`: [model](docs/references/experiment.md), [results](docs/references/benchmark.md).

</details>

## Data and model boundaries

Geometry and trips are Minneapolis open data from 2024. Profiles use **June 3–9**; evaluation uses weekdays **June 10–14**. Fleet and demand are scaled; batteries, traffic, the depot and costs are synthetic. One modeled North Loop depot has 20 charging slots; its real address and capacity are unconfirmed. Land use from 2020 and current streets do not form a single 2024 snapshot.

The heuristics do not guarantee completion of every scenario or optimality. Illustrative profit is not operator revenue. Experimental multistop trips are disabled in API/UI; the independent repeat audit of this extension remains unfinished.

[Data sources and checks](docs/references/datasets.md) · [Geography](docs/references/geography.md) · [Depots](docs/references/depot-research.md) · [Shared benchmark authorship](vendor/shared_benchmark/NOTICE.md).

## Documentation and contributing

| What you need | Where to look |
| --- | --- |
| Model and API description | [Model](docs/model.md) · [API](docs/api.md) |
| Algorithms and course materials | [Course map](docs/course.md) |
| Benchmark and limitations | [Experiments](docs/benchmarks.md) |
| Demo and deployment | [Demo script](docs/demo.md) · [Server and Docker](docs/deployment.md) |
| Brief, deadlines and decisions | [Requirements](docs/requirements.md) · [Decisions](docs/decisions.md) |
| Remaining tasks and working rules | [Task table](docs/table.md) · [AGENTS.md](AGENTS.md) |

Full index: [docs/README.md](docs/README.md). Before making changes, choose a task in the register and state its scope. Attribution is retained; participants must understand their part and the overall methodology.

One team member submits `TeamName.PDF` **by 08:50 MSK on December 3, 2026**; defenses start **at 11:00 MSK**. Before the defense, the team still needs to review the model, prepare the presentation and rehearse, record a backup demo, and translate into English. The final benchmark is complete and results are published. The user accepted the working server as verification in an independent environment (QA-01); unresolved technical issues are listed in the register.
