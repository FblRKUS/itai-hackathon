# Questions and decisions

## Open questions

| ID | Question | What is needed to answer it |
| --- | --- | --- |
| Q-01 | Closed for MVP: greedy and SA | D-06; also compare with none |
| Q-02 | Full rules received; is there a separate AI disclosure format? | Week 14, pp. 15–25 reviewed; no special disclosure format found. A slide on borrowed extra functionality is mandatory |
| Q-03 | Name confirmed; presentation owner to be chosen later | secret deepseek api; user confirmed Google Form submission; the team will determine contributions and submitter later |
| Q-04 | Closed by user confirmation: team in shared file, MSK deadlines | December 1, 2026 clarification, S13 in requirements; D-17. Presentation submitter not yet assigned |
| Q-05 | Closed: user adopted the current shared benchmark v2 | S11/S12, D-14/D-15; 1000 graph scenarios and original evaluator without parameter changes; BENCH-04 complete, results in benchmarks.md |
| Q-06 | Closed for MVP: day replay and rebalancing | Service, refusals, distance, transferred quantity, runtime; D-06 |
| Q-07 | Closed for MVP: FastAPI + React/Vite | D-06; running instructions in README |
| Q-08 | User chose GitHub; no grounds for migration | S5 allows both platforms; Ilya 382 reported the instructor’s GitHub/GitLab/IUGitLab answer, see D-14 |
| Q-09 | Closed for prototype: one modeled North Loop depot, 20 slots | D-10; real warehouses unconfirmed; two-depot comparison is GEO-05 |
| Q-10 | Closed with working implementation parameters | D-10 and docs/model.md: SOC U[0, 1], health U[0.9, 1], charging 240 min, wear up to 0.001/cycle; sensitivity still to be checked |
| Q-11 | Working model rates fixed; real rates not yet justified | D-10, docs/model.md; ECON-01 concerns sources and sensitivity, not test fitting |
| Q-12 | How should impossible balance and distance/makespan priority be handled? | Page 23 requires eliminating imbalance and minimizing distance; p. 24 requires reporting makespan; show the remainder when unreachable and agree on evaluation format |

These questions need not block all preparation. Documentation can be expanded; decisions depending on answers should not yet be treated as final.

## Decision log

### D-01 — 2026-12-01: preparation before receiving the full slides

**Status:** waiting stage finished; updated by D-03. The record below preserves the original rationale.

**Decision:** retain known requirements with provenance; do not select final algorithms, stack or model until reviewing the expected folder. Reason: alignment with Intro to AI materials, which are not yet available in full.

**Consequence:** external links support study; they do not prove course alignment. The next substantive task is PREP-02.

### D-02 — 2026-12-01: local task table

**Status:** initial coordination rule.

**Decision:** use `docs/table.md` as the sole register until a separate team decision on GitHub Issues. Reason: team composition and accounts are still unknown, but work must already be visible.

**Consequence:** every agent records the task and result in the table. No external issues or assignments are created yet.

### D-03 — 2026-12-01: course materials received and mapped

**Status:** material review complete; architecture remains open.

**Decision:** use `docs/course.md` to navigate methods and `docs/references/materials.md` to locate sources and verify versions. The original 27 PDFs and HTML remain in the user-provided folder outside the repository. No separate presentation of hackathon rules was found there, so S1–S5 remain the deadline and grading sources.

**Reason:** methods covered in the course and Lecture 1 rules are now confirmed. Missing course materials no longer block PLAN-01.

**Consequence:** a minimal model and one main method can be chosen. Greedy versus SA is proposed in the course map as a starting option, not decided on behalf of the team. Instructions explicitly retain the obligations to understand LLM results and cite borrowed work.

### D-04 — 2026-12-01: Minneapolis selected

**Status:** confirmed by the user: “Yes, Minneapolis then” (translated).

**Decision:** build the prototype using Minneapolis data. The working candidate period is the 2024 season, with published trips and separate availability snapshots; choose the specific time extract and city area after checking coverage.

**Reason:** observed stocks alongside trips provide a stronger basis for rebalancing. Initial research and alternatives are retained in `docs/references/datasets.md`.

**Consequence:** subsequent agents continue with Minneapolis and check compatibility of trips, snapshots and street/trail geometry. Choosing the city does not approve algorithms, stack, fleet size, depots or service vehicle parameters. Austin remains a backup source; do not silently change the chosen city.

### D-05 — 2026-12-01: geographic foundation and neighborhood features

**Status:** working source selection for data preparation; computational zones and demand model remain open.

**Decision:** use municipal MPLS Centerline and Minneapolis Neighborhoods, with Metropolitan Council Generalized Land Use 2020 for area descriptions. Sources, limitations and reproducible processing are recorded in `docs/references/geography.md`.

**Reason:** GBSID joins streets to trip/stock data; actual land use describes housing, offices, retail and other functions without manually labeling neighborhoods by name.

**Consequence:** retain shares of all categories and mixed use. The 55% overview-label threshold is an adjustable heuristic, not a trained demand classification. Check daily patterns against trips rather than imposing them from land use. Explicitly state version mismatch: land use 2020, trips 2024, current streets and boundaries. A validated graph, trail join and additional POIs remain separate work.

### D-06 — 2026-12-01: implementation of four MVP items

**Status:** user instructed items 1–4: extract, simulator, comparison and interface.

**Decision:** Python/FastAPI + React/TypeScript/Vite, 87 Minneapolis neighborhoods; profiles June 3–9, 2024, evaluation June 10–16. Compare none/greedy/simulated annealing on the same event-driven replay with one capacity-limited van. Working parameters and simplifications are in [experiment.md](references/experiment.md), results in [benchmark.md](references/benchmark.md).

**Reason:** observed stocks and trips support a reproducible demo; SA connects optimization to course materials. Map and dependencies are fixed for local running.

**Consequences:** future evaluation-week demand is not used in targets/point selection; stress reduction of the initial fleet is explicitly separated from observed data. A local benchmark does not replace agreement among all teams. Charging, an exact trail join and more complex graph restrictions remain future work.

### D-07 — 2026-12-01: depleted scooters must be collected; the planner chooses when

**Status:** user confirmed the feature is needed; implementation timing is not chosen. Depletion and collection are not yet implemented in the current MVP.

**Decision:** create MODEL-03. A depleted scooter is unavailable to customers but eventually needs collection. Optimize collection time and route: an en-route pickup may be better than a separate immediate trip. This is the user’s requirement for our project, independently of the proposed student benchmark.

**Implementation proposal, not yet an approved formula:** account for extra distance, service, occupied capacity, impact on usable scooter delivery and collection delay. Compare immediate, en-route and deferred collection. A waiting limit was originally proposed; the user later chose no hard deadline and a penalty for energy-related customer refusals (D-08). Show collected, remaining and waiting time separately. Do not present monetary coefficients or deadlines without data as real.

**User clarification:** working depot trips belong to the required cycle: collect depleted scooters → deliver and unload at depot → charge → collect ready charged scooters → return them to the city. The planner chooses visit timing based on cargo, ready stock and neighborhood needs. Collected scooters aboard a van are not yet delivered for charging.

**End-of-shift return:** the user defined it as optional but desirable. This is a soft objective: a solution with a van outside the depot is valid. MODEL-03 proposal: add configurable terminal cost for remaining path/time to the depot; exact formula and weight are not yet chosen. Show actual distance, end-of-shift location/cargo, remaining depot path and terminal cost separately. Do not add virtual return to actual kilometers or teleport cargo into the depot. This permits comparison of the last job’s benefit against shift completion cost.

The current MVP does not yet implement the charging cycle or soft return objective; these belong to MODEL-03.

**Data:** the extract used has no observed battery telemetry. Depletion, initial depleted and charged depot stocks, charging duration and capacity must use reproducible explicitly synthetic parameters. Track queue/charging and ready stock separately: instantaneous conversion from depleted to charged is forbidden. Loading ready stock cannot exceed depot availability or van capacity. Newly charged scooters mean ready scooters from accounted stock, not additional fleet units. Check total fleet conservation across the city, customer trips, van and all depot states.

**Benchmark context:** [student Egor’s archive](https://t.me/c/2925855228/14282/14801) contains a synthetic static model, multiple vans, depleted scooter collection and mandatory return. Its README explicitly calls it unofficial. The discussion read contains no confirmation of shared adoption; those rules do not automatically become our project requirements.

### D-08 — 2026-12-01: batteries, economics and three vans

**Status:** user decisions recorded; code not yet updated. Detailed specification: [battery-economics.md](references/battery-economics.md).

**Decision:** random initial charge, depot release only at 100%, carry charge/wear across days, nominal 50 km with small random individual capacity loss downward only. Three vans. Depleted scooters may wait without a deadline; the penalty concerns energy-related refusals, not waiting itself. This replaces D-07’s forced-deadline proposal.

**Economics:** maximize modeled profitability minus additional penalties; van operating cost ×1.5 relative to the selected base cost model. The user clarified “Operating cost” (translated), not shift duration. Rates/base/weights are not yet chosen. Do not call the heuristic a guaranteed profit maximum or treat the penalty as an actual monetary expense.

**Depots:** primary-source research did not confirm their number, addresses or charging capacity. Do not substitute mobility hubs/car chargers. First choose an explicitly modeled configuration and capacity; options in [depot-research.md](references/depot-research.md).

### D-09 — 2026-12-01: full Week 14 brief received

**Source:** `Week 14 Lecture Slides.pdf`, pp. 15–25; 26 pages. The new LLM tutorial has 15 pages and adds no technical hackathon requirements. Catalog: 29 PDFs and HTML, SHA-256 in [materials.md](references/materials.md).

**Decision:** adapt the main scenario to 150–200 scooters, the chosen three vans of capacity 10, weekdays only; add a graph with changing travel times, edge closure during movement and replanning. The benchmark needs assignments, route sheets with times, makespan and unfinished-job remainder. CORE-01–03 take priority over extra economics/degradation.

**Reason:** the earlier four photos omitted pp. 22–25. Existing replay and measurements remain results of the old model; they do not establish compliance with the full brief. Fleet/capacity numbers and the newly optimized process must not be changed retrospectively in reports.

**Additional mode:** the user’s battery, depot and profit model remains planned. Slide 25 allows relaxing simplifications for extra functionality, but profit does not replace required imbalance elimination/routing. Historical weekends can be studied separately; the main benchmark uses weekdays. Slide 17 requires private until deadline, then public; GitHub is currently PRIVATE (checked, unchanged). GitLab/GitHub discrepancy: Q-08.

### D-10 — 2026-12-01: new dispatcher implemented and checked

**Status:** D-08/D-09 implementation complete; limitations disclosed. Code and actual working parameters: [model.md](model.md); demo script: [demo.md](demo.md).

**Working configuration:** 175 scooters, 3 vans×10, 87 neighborhoods, one synthetic North Loop depot (training demand/industrial use), 20 charging slots, 240-minute full cycle, 15 ready scooters within the total fleet. Initial SOC U[0, 1], health U[0.9, 1], 50 km×health×SOC, wear downward only. Economic rates are illustrative, van costs ×1.5; operations targets use scaled expected demand instead of forcing hourly movement of the whole fleet.

**Checks:** 126 backend tests, 15 frontend tests and build; real-browser task/operations for 3 days, closure at the current minute preserving the past, mobile 390px. Independent Hydrogen (data and initial engine) and Carbon medium (integrated engine) audits; final check found no new High/Medium blockers. Low findings retained in REL-02/UX-02.

**Results:** in the fixed task corpus, greedy completes 35/60, SA 39/60; morning 0/15 for both, without proving that a better plan is impossible. Profitability/penalized objective do not replace makespan. Depleted collection does not remove the energy penalty until corresponding stock is replaced; maintenance deficit is an explicitly labeled attribution proxy.

**Next:** the external shared benchmark and team defense are not completed by this commit. Priorities and criteria for future improvements are in table.md. Subsequent agents must not reselect fleet, stack and model while ignoring the implemented configuration.

### D-11 — 2026-12-01: latest brief and continued implementation

**Source:** S10, `/Users/fblrkus/Downloads/Week 14 Lecture Slides.pdf`, SHA-256 `2f20bf9235e57110b78311f4cc32b6cf62938c0de8d0d9f8549353571ae75a79`. S8→S10 text diff and visual checks of green passages on pp. 20/22/24: outside-course algorithms only as limited supplements; all vans initially empty; total distance separately required. Deadlines/grading unchanged.

**Decision:** retain SA from Week 6 as the core, with a greedy baseline and auxiliary library pathfinding. Confirm empty starts and actual distance, including unfinished moves, through regressions. Depot/batteries/economics remain an additional mode. Do not silently load starting vans from reserve or substitute return penalty for total distance.

**User instruction:** continue planned improvements and tests, delegate implementation to Claude Sonnet 5.5 medium in separate worktrees, with integration checked by AGY Gemini 4 Carbon medium. First audit/interface fixes, measurable planner improvement, reproducible sensitivity and a separate synthetic charging cycle; external agreements and human rehearsal must not be automatically declared done.

### D-12 — 2026-12-01: audit fixes and multistop experiment status

**Main mode:** Carbon StageA findings reproduced and fixed (abba5ad, e4f5034, fa3c948); five xfails became ordinary regressions. Main 216 and sensitivity 900 rerun on 3143321: the former unchanged except runtime; in 900, only working time/cost of one row changed by 0.1896 min / 0.0095 units. Rates remain modeled assumptions.

**OPT-01 experiment:** multiple pickups/dropoffs per outing are available through Python flag multistop False/True, task without batteries only. Before activation, teleportation after diversion to another recipient was found and fixed; stop validation was strengthened. Missing SA cooling was then fixed; new 540 corpus on 6c0cdfe with code/data hashes: morning SA 6/45, greedy 1/15 versus 0/45 and 0/15; evening SA 45/45. Earlier 9/45 came from constant temperature and is not the current SA result.

**Readiness boundary:** Carbon StageB began reviewing the experiment and stopped at provider quota. Do not present implementer/coordinator tests as a completed independent audit. By coordinator decision, the experiment remains disabled by default and inactive in API/UI; resume independent review when Carbon is available. The original main mode and results remain available. New model limitations: [model.md](model.md); further work/external dependencies: table.md.

### D-13 — 2026-12-01: independent review through Opus

The user explicitly authorized **Claude Opus 5.5 high effort** review instead of waiting for Carbon quota. Check the current combined version, especially multistop trips after teleportation and SA cooling fixes. Record the result in an internal (local) report without claiming Carbon StageB is complete. Until review findings are checked, the experiment stays default False and outside API/UI; found defects are fixed within the current instruction.

### D-14 — 2026-12-01: published shared benchmark adopted

**Basis:** Munir requested shared benchmarks so other teams could reuse an existing dataset ([384](https://t.me/c/3930028457/384)); Egor reported publication ([385](https://t.me/c/3930028457/385)). The user reported Munir’s like on the reply and explicitly instructed use of this benchmark. This is new confirmation after the original README called it unofficial.

**Selected source:** archive 14801 from B25 study, SHA-256 `680b4d55b9619baac17385a8ef12834a83fa0b804f02e243edd1293334e04c4c`; 1000 JSON scenarios, standard Python evaluator. Do not change parameters/score/mandatory return. Implement routes export and none/greedy/SA comparison in a compatible benchmark mode, with code/data attribution and reproducible results. Static evaluator semantics differ from the parallel web simulator; display this explicitly and do not transfer its score to Minneapolis profit.

**Platform:** [Ilya 382](https://t.me/c/3930028457/382) reported directly asking the instructor about GitHub/GitLab/university GitLab acceptance. This is a student’s account, not a separate direct instructor message. GitHub is already chosen and authorized by the user; no migration is justified. Munir reported receiving the team roster ([379](https://t.me/c/3930028457/379)); this does not automatically confirm our team’s presence.

### D-15 — 2026-12-01: shared benchmark updated to v2

Following the user’s instruction, B25 study was read: Egor 14847 announced an update, and 14857/14858 confirmed two new files — instructions 14855 and benchmarks_v2.zip 14856. Both files were downloaded; hashes and links recorded as S12 in requirements. V1 from D-14 is now historical. V2 has a graph, 150–200 scooters, 2–5 empty vans of capacity 10, parallel execution, closures, instantaneous service and no mandatory return by default.

Our main table adopts explicit edge_ids export for every leg, including an empty path at the current node. Team code performs independent routing and validity checks; the evaluator-router mode is not presented as a complete solution. The instructions propose mode agreement to all teams, so we do not claim everyone has confirmed the same mode. BENCH-04’s transition to v2 was assigned immediately; the prepared v1 draft stays only a draft, without publishing it as current results.

### D-16 — 2026-12-01: team name and future server

The user confirmed final name **secret deepseek api** and the team’s Google Form submission under it. Member contributions, presentation submitter and demo machine/procedure will be determined later. Do not ask for the name again or invent contributions.

The user plans to deploy the project on their server later and requested Docker in the plan. DEPLOY-01/02 were added; local QA-08 resource profiling is underway, actual Docker/deployment has not started. After clarification, the target server has 1 CPU and 2 GB RAM; start with one uvicorn worker, then check container latency/memory; measurements/limitations: deployment.md. At the user’s request, table.md records all work on their behalf only as fblrkus, without model names.

### D-17 — 2026-12-01: registration confirmation, MSK and work order

**Source:** direct user clarification in the working chat (S13 in requirements): the shared roster exists and includes the team; the time zone is MSK. Slides themselves specify no separate time zone; these sources are kept distinct.

**Decision:** use MSK (UTC+3) for deadlines December 2, 2026 19:00, December 3, 2026 08:50, and defenses starting December 3, 2026 11:00. No need to ask again whether the team is in the shared file. This confirmation assigns neither a presentation owner nor member contributions.

**Work order:** technical debt first (morning planning, graph topology, independent review of latest fixes), then integration checks and Docker; QA-01 on another member’s machine follows DEPLOY-01. External server deployment remains a separate future task DEPLOY-02.

**Coordination:** the user explicitly allowed Orca agents for technical debt and specified Claude Sonnet 5.5 with medium effort. Work uses separate copies from current origin/main; algorithm and graph changes are compared separately before merging. The register remains under fblrkus; internal reports stay local in .work/reports/. New features are first assessed for benefit and verifiable results (IMP-01); listing candidates does not automatically include every feature in MVP.

### D-18 — 2026-12-01: conservative rule for unconfirmed road connections

**Basis:** interim GEO-06 inspection refined the original finding: matching highway/local street endpoints in 2D alone does not prove a false connection. The implementer found 7 mixed nodes; for five, they reported mutual cross-street references in official MPLS_Centerline attributes. At two Van White Memorial Blvd / Dunwoody to 394 HOV nodes, intersection fields provide no confirmation. These are interim findings; final sources and reproducible checks must enter geography.md and GEO-06 input artifacts.

**Coordinator decision within assigned technical debt:** retain confirmed connections. For unconfirmed A10/A15 connections to A25/A30/A40, implement conservative separation when intersection attributes lack mutual references. An empty field means uncertainty, not an established travel prohibition; this rule is a model assumption. Do not split all mixed nodes based solely on road classes.

**Acceptance conditions:** a minimal official-attribute snapshot with source, date and hash enables repeat preparation without hidden network requests; the rule is independent of unstable node IDs. Check directionality, strong connectivity, all 87 service points, control paths and closures, determinism and new hashes. The implementer provisionally measured no shortest-distance changes across 7482 ordered service-point pairs when splitting only the two Van White/HOV nodes; confirm this on prepared inputs. It does not guarantee unchanged closure routes or the whole benchmark. Earlier results remain associated with the previous graph until rerun.

### D-19 — 2026-12-02: full-day interface slot

**Basis:** the user requested a whole day on the site alongside morning/daytime/evening/night periods.

**Decision:** retain the four original slots and add “Full day 07:00–07:00 (+1 day)” in task mode. Over 24 hours, targets switch to the next slot’s profile at 07:00, 10:00, 17:00 and 22:00; the initial fleet uses the morning return profile. This extends the interface and model, not the brief’s requirements. Customer trips remain operations-only.

### D-20 — 2026-12-02: English final version

**Source:** direct user instruction in the working chat: translate frontend, README and project documentation into English at the very end. This is the user’s decision, not an instructor requirement.

**Decision:** perform I18N-01 after stabilizing core functionality, before the final demonstration/submission. Translate interface text, including errors, assumptions and the backend-generated event log, the root README and project docs; update screenshots after translation. Preserve technical identifiers, street names, original sources and numeric results. Until this stage, working documentation remains Russian; the previous Russian-language rule does not apply to the final English version. At the time of this decision, release v0.1.3 did not include the translation; completion is recorded in D-25.

**Consequences:** new screens and documents enter final translation scope. Readiness requires main/error-state checks, build and tests, preservation of links, sources, metrics and qualifications. Recording this task alone does not mean translation has started or finished.

### D-21 — 2026-12-02: aligning operations utility with the energy penalty

**Basis:** QA-10 reproduced no movement at user settings. In `Sim.plan`, expected benefit was limited to revenue although final `objective` includes a penalty of 100 for energy/maintenance refusals. Increasing SA budget alone does not fix this inconsistency.

**Decision (OPT-02):** retain original rates, demand, training-week forecast and final metrics. Add expected energy penalty reduction to relocation/deploy scoring, subtracting increased donor-neighborhood risk. With low charge or unreplaced maintenance deficit, approximate risk as the positive difference between two-hour demand and usable stock including incoming deliveries. Delivery reduces deficit; merely taking scooters for charging receives no avoided-refusal bonus. Do not lose fractional energy demand when rounding target stock to zero: score an indivisible one-unit candidate using the original fractional forecast, not a whole-unit bonus. Include terminal return cost changes in every job’s marginal score before accepting it.

**Empty SA start:** no separate search is added merely for activity. The current decoder accepts each job only with positive marginal score; if no job passes at an unchanged initial state, reordering the same list cannot create a feasible first step. Retain `best_score > 0`; combinations with an unprofitable first job stay outside this decoder and are not claimed to have been explored. This does not prove transfers globally unprofitable.

**Consequences:** this is an approximate flow score, not an exact refusal count prediction: arrival time, repeated rentals and charge changes within the window are not fully accounted for. Idling and final-quality regressions in other scenarios are possible; profit and objective are shown separately. Do not overwrite the full 216/900/540 archive without a separate reproducible run; label older operations results historical. Limited OPT-02 comparison and parameters: model.md. The UI explains no assignments without presenting it as optimal.

### D-22 — 2026-12-02: shared penalty for an unserved request

**Source:** the user proposed removing/reducing van cost or increasing the penalty for a customer left without a scooter. OPT-03 chooses an explicit service value: retain transfer cost and assign the same penalty to every refusal. This is a user-directed model change, not an instructor requirement or validated operator rate.

**Decision:** public API/UI default `refusal_penalty=100`, range 0–1000 illustrative units. A refusal from an empty neighborhood, charge or unreplaced maintenance deficit is penalized once. Python retains separate `energy_penalty` and `empty_penalty` coefficients for research; API sets both to the chosen shared penalty. Final objective is profit minus total `service_penalty` minus terminal return cost. Energy and ordinary emptiness components appear separately in data and sum to the total. With equal coefficients, `service_penalty = refusal_penalty × unserved`.

**Planning:** expected service receives the same marginal value, including penalty, with donor demand loss. Positive fractional demand remains in candidates when targets are rounded, including without batteries; the bonus stays bounded by the fractional forecast. Collection for charging is not counted as service. At zero penalty, revenue and costs remain, so idling is allowed.

**Consequences:** this is a new objective formula; pre-OPT-03 raw objectives cannot be compared without reevaluation under one formula. Checks evaluate identical trajectories with the same shared penalty; older artifacts retain their original protocol. A new final benchmark is a separate future task BENCH-07 after coefficients stabilize. Runtime and quality are checked separately.

### D-23 — 2026-12-02: server accepted as independent QA-01 environment

**Source:** direct user message: “QA-01 can be closed because it already works on the server” (translated).

**Decision:** close QA-01 based on successful Docker/Linux server startup and external site/API checks. This replaces the previous separate participant-computer criterion; it neither attributes the performed check to that computer nor confirms an offline demo there. Team rehearsal and demo backup remain separate tasks.

### D-24 — 2026-12-02: experimental extensions remain outside the public MVP

**Basis:** OPT-01/QA-06 checks and MODEL-02/GEO-05 studies after OPT-03. The user’s instruction permits technical debt and experiments; switching production requires measurable benefit and invariant checks.

**Decision:** retain Python-only multistop with default False, main bundle of 87 neighborhoods and one depot. Archived morning multistop completion of 6/45 does not resolve unfinished cases; this mode’s public API/UI contract is untested. The limited technical-debt recheck does not replace the previous unfinished broad independent audit.

MODEL-02 measured 174/348 zones using a shared fine-grained availability model: service rises at the cost of distance and computation time, but results depend on unverified scooter availability only within a subzone and partly synthetic initial placement. GEO-05 showed a two-depot advantage for SA across five operations environments, no convincing task gain and worse queues in a stress test; greedy’s advantage was not confirmed. Studies remain separate with code, inputs, results and limitations.

**Consequences:** these tasks close as completed studies and a decision on the current mode, not activation of extensions on the site. Final BENCH-07 must fix the chosen production model and new shared penalty; research corpora do not replace it. English translation I18N-01 follows stable results.


### D-25 — 2026-12-03: English release and portable README diagrams

**Source:** the user requested the final translation after BENCH-07, then asked on December 3 to finish it and reported that Mermaid diagrams might not render in a mobile GitHub viewer.

**Decision and result:** publish the final UI, README and all project documentation in English under D-20. PR #11 merged at `cfa6a4c`; v0.1.6 passed build, container smoke, image publication and server deployment ([Actions 47039045283](https://github.com/FblRKUS/itai-hackathon/actions/runs/47039045283)). The public frontend hash matches the local build, HTML language is English, and event/error text is English. Nine complete deterministic before/after results match after excluding event text; model parameters, source data and frozen benchmark artifacts were not changed.

Both Mermaid sources parse successfully. Since the exact mobile-client rendering problem was not confirmed, README previews use ordinary PNG images, with full-size SVG and editable Mermaid sources alongside them. SVG labels use native text rather than foreignObject. Static previews were inspected at desktop and 390 px mobile widths.

**Consequences:** I18N-01 and DOC-04 are complete. Conversation with the user may remain Russian. Preserve source filenames, technical identifiers, attribution, benchmark provenance and model limitations when editing the English version. The presentation, team rehearsal and optional model extensions remain separate work.

### D-26 — 2026-12-03: smooth vans and schematic customer-trip animation

**Source:** the user selected illustrated vans with smooth movement and also requested customer-trip animation, asking whether trip data exists.

**Decision:** render vans along their existing timed road segments, with directional SVG icons and cargo badges. In operations, expose only served rides in an additive presentation trace and animate optional dashed zone connections, explicitly labeled not GPS tracks. Same-zone rides use a schematic loop. Historical endpoint IDs, rounded timestamps, duration and distance do not establish an observed trajectory; the scaled simulation uses neighborhood endpoints. No customer street-routing model is added.

**Consequences:** pause/seek/strategy changes use the same playback time; hidden-tab time is excluded. Inventories and cargo use the preceding minute snapshot. Following the user’s feedback, compact icons are centered directly on roads, without offset anchors; occupied roads are highlighted/clickable for closure selection, and badges fit full cargo at desktop/mobile widths. The planner, physics, coefficients and frozen benchmark artifacts stay unchanged. Documentation and regression results are tracked under UX-11; deployment is separate.
