# Verifiable demo script

After `make setup`, run `make run` and open http://127.0.0.1:8000. Prepared data is already in Git; internet is not needed after installation. The old replay is available at `/legacy`.

All three strategies are calculated automatically when the page opens. After changing settings, **“Apply and recalculate”** in the **“Experiment”** panel applies parameters to all strategies, resets the timeline and removes manual closures. Strategy tabs only switch prepared results; ▶ below the map starts playback.

API frames occur every simulated minute; at **1 min/s**, the clock, van positions and state update once per second. The slider selects any integer minute. The latest frame no later than the selected time is shown; future states are not substituted. Python experiments retain 5-minute frames, while the web API sets `frame_interval=1`; this affects snapshot density only, not decisions or trips. The API response and cache grew; a repeat local measurement peaked at 1049.4 MiB, with target-container verification still needed (see [deployment.md](deployment.md)).

## 1. Allocation among three vans

Select “Rebalancing task”, June 10, 2024, daytime 10:00–17:00, fleet 175, 3 vans of capacity 10, speed 20, optimizer seed 42, environment seed 2026. This is a representative scenario, not a claim that every case completes.

To follow target changes throughout the day, select “Full day 07:00–07:00 (+1 day)”. The timeline passes through morning, daytime, evening and night, with targets switching at their boundaries.

Compare none/greedy/SA on identical inputs. Show neighborhood stock and targets, three route colors, route sheets and total distance. At the end, check zero remainder and makespan; an incomplete scenario instead shows that full completion was not achieved. Time for all tasks is the maximum across vans, not their sum. A heuristic route is not provably optimal.

## 2. Road closure during movement

Start playback, pause during a trip and open “Closures”. Choose a segment **ahead** of a van from the list or route and close it for 120 minutes. The timeline should stay at the selected minute, the segment should turn red, and later events should be recalculated. Speed 1 min/s suits a detailed demonstration; zooming in reveals labels for the longest streets. Each name rotates as a whole along the road; overlapping labels are hidden and letters do not bend along the curve.

An already occupied edge may be finished. If only that edge closes, no detour may be needed: choose the next, unoccupied segment to demonstrate replanning clearly. Check the closure/reopening/replanning log. Usable cargo may be redirected to another reachable deficit neighborhood (diverted event). When no alternative exists, unreachability is shown and a loaded van waits for reopening rather than teleporting.

## 3. Continuous operations, energy and depot

Select operations mode, 1–3 consecutive weekdays from June 10, and enable batteries. Show random initial charge, the transition through night to the next day without resetting, the depot’s queue/charging/ready stock, and release only at 100%. One North Loop depot and 20 charging slots form a synthetic scenario, not an identified real warehouse.

Compare served requests, refusals, actual costs/profit and penalties separately. The weighted objective is not monetary profit. Do not promise that SA always beats greedy or that service automatically pays for van costs. Collection has no deadline; returning by the end of the window is a soft objective.

## Limitations and backup

Switch to morning 07:00–10:00 and show remaining imbalance. The current heuristics may not finish within 180 minutes under modeled traffic; this does not prove mathematical impossibility of completing the jobs with another algorithm.

Before the defense, choose final verified parameters, save screenshots or a short recording and rehearse on the presenter’s machine. QA-01 was closed by user decision based on the working Docker/Linux server (D-23); this does not replace rehearsal. Use results from the future final BENCH-07 after coefficient fixation in the presentation, with sources/individual contributions; do not present old operations tables as new results.

## Interface

Implementation: `frontend/src/DispatchApp.tsx` (route `/`; old interface `/legacy`) following the [API](api.md).

- Run: `npm run dev` in `frontend/` (proxy `/api` → `127.0.0.1:8000`). Checks: `npm run build`, `npm test`, `npm audit`.
- Without backend: `npm run dev` and `/?fixture=1` load synthetic fixture `src/dispatch/fixture.ts` (9×10 grid, not Minneapolis). It is excluded from production builds.
- A closure is added at the current minute; the UI repeats the request with the same parameters and new `closures` list (up to 10), preserving the timeline minute. This is server recalculation, not a real-time push.
- The on-screen traffic indicator is synthetic and depends only on local hour.
- Slider bounds absent from the contract (charging slots 1–40, charging 60–480 min, multiplier 1–3, return weight 0–3) are UI choices; backend performs final validation.
- Not checked with a live backend: actual response shapes, response size for 3 days, `segments[i]` ↔ `roads[i]` correspondence (needed for closure selection by map click; list selection remains available otherwise).

### Closure selection and defaults (UX-01/UX-02)

- Road selection: ID search field, van filter and scrollable list of nearby future segments (up to 40 at once, with total matches). Map selection works as before.
- UI van numbers are 1..N (API is zero-based), including the event log: the first number in event text is replaced in the UI if it equals the event’s `truck_id`; language does not matter, and events without `truck_id` are unchanged.
- A closure cannot be added at minute `>= horizon` (backend returns 422); the button is disabled with an explanation.
- Form `return_to_depot`: `null` means “not selected”; the request then uses the API default for the mode (task off, operations on). Explicit checkbox choices persist across mode changes. The request always contains an explicit boolean.
- “Total distance of all vans” is labeled separately from a single van’s distance in its route sheet; `null` makespan still appears as “none”/“incomplete”.
- A van carrying nothing is labeled “empty 0/10” (vans start empty).
- Checks: `npm test` (23 tests: modes/explicit return_to_depot, horizon end, road filtering, numbering), `npm run build`. No browser check with a live backend was performed here.

### Closure candidates and return weight (UX-03)

- Closure candidates are stored per (van, road): a shared road appears under each van’s filter; repetitions within one van collapse; list row key is `van|road`. Closure and map selection still use unique `road_id`.
- Frame `next_road_id` is the edge currently occupied by the van (not the “nearest future” edge). It is labeled “traversing now”, listed after unstarted segments (from `segments`), with a tooltip explaining that a van may finish the edge after closure and replans at the next node.
- Depot return weight is visible in both modes, shared between them and never silently reset; weight ≤ 1 may not encourage return, as explained in the tooltip. Manual checkbox choice and API defaults are unchanged.
- Checks: `npm test` (27 tests), `npm run build`. No browser check after this change.

## Synthetic charging testbed

A separate deterministic testbed (not historical observation or a none/greedy/SA comparison): two zones, six depleted scooters, 2 charging slots, and the cycle “collection → queue → charging → release at 100% → next rental”. Run: `make charging-demo`; details, conditions and eight checks: [references/charging-demo.md](references/charging-demo.md); data: `data/processed/charging-demo/demo.json`.

## Backup screenshots

### English interface, December 3, 2026 (I18N-01)

All five images were captured from the real production frontend with a live local backend at `http://127.0.0.1:8014/`, without fixtures. They show the English build based on PR #10 (`eec5624`) plus the I18N-01 UI translation; model parameters and benchmark data were unchanged. The earlier December 1–2 screenshots have been replaced; their original revisions remain in Git history. This replaces the DOC-03 overview recorded for DOC-02/UX-09/UX-10.

Common scenario: task, Monday June 10, 2024, daytime 10:00–17:00, 175 scooters, 3 initially empty vans of capacity 10, speed 20 km/h, 200 SA iterations, algorithm/environment seeds 42/2026, depot return disabled, selected method SA. The no-closure result is complete, with makespan about 189 min, distance 148.2 km and remaining imbalance 0 (33 without redistribution).

| File | What it shows |
| --- | --- |
| [English overview](assets/demo/dispatch-overview-en-2026-12-03.png) | README overview at 10:30, Roads panel, no closure, full map and timeline. Desktop viewport 1440×1000, page zoom 65%. |
| [Task metrics](assets/demo/dispatch-task-daytime-metrics.png) | No-closure result and English experiment controls, 1440×1000 at normal page zoom. |
| [Desktop road picker](assets/demo/dispatch-closure-picker-desktop.png) | Road 17049 selected from upcoming van routes at 10:30, duration 120 min, before applying the closure. Desktop 1440×1000, zoom 65%. |
| [Mobile road picker](assets/demo/dispatch-closure-picker-390px.png) | Same selection on a 390×1000 mobile viewport, normal zoom; the panel and close-road button fit without horizontal page scrolling. |
| [Live replanning](assets/demo/dispatch-live-replan.png) | Road 17049 closed at minute 30 for 120 min. Timeline remains at 10:30; English event log shows closure, Van 1 replanning and reopening. SA has 1 replan, zero remaining imbalance, about 189 min makespan and 148.5 km total distance. Desktop 1440×1000, zoom 65%. |

The browser console was clear for both dispatcher and legacy screens. Visible English text was checked in task and operations modes, with batteries, model assumptions, zone details, closure selection and event logs; desktop and 390 px mobile pages had no horizontal overflow. Nine full deterministic before/after results (three methods on three task/operations configurations) matched exactly after excluding event text. These are translation checks, not new benchmark results or an independent algorithm audit.

The images are a fallback for a synthetic simulation using Minneapolis 2024 observations, not real operator outcomes. A recorded video and team rehearsal remain separate work; they are not claimed complete here.
