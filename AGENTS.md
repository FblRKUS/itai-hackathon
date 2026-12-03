# Agent instructions

The repository history has been cleaned of internal reports. Start new work from the current `origin/main`. Do not merge old agent branches wholesale: bring over only the required changes after checking that reports will not return to Git.

## Context and scope

We are preparing an educational Intro to AI hackathon on shared electric scooter rebalancing and routing. The user commissioned an MVP: a shared data slice, event simulation, a none/greedy/simulated annealing comparison, and an interactive map. The working stack is Python/FastAPI and React/TypeScript/Vite. Launch and checks are in README; the model is in docs/references/experiment.md (formerly replay).

Course materials have been received: 29 PDFs and one HTML file in `/Users/fblrkus/Downloads/itai-lectures/`. Catalog and versions: `docs/references/materials.md`; topics: `docs/course.md`. Originals are outside Git. The full rules were found in `Week 14 Lecture Slides.pdf`, pp. 15–25; the photographs did not contain the complete brief. Before implementation, read the updated `docs/requirements.md` and D-09: the new dispatcher implements scenarios with 150–200 scooters, by default 3 vans with capacity 10 each, weekdays, dynamic travel times, closures with replanning, assignments/route sheets/makespan. Current behavior, battery/depot/economic parameters, and limitations: `docs/model.md`. Original decisions: `docs/references/battery-economics.md`; legacy replay is retained separately. Do not present unfinished tasks as successfully completed or a heuristic as a proven optimum. External documentation does not establish what was taught in the course.

The user has already selected the city: **Minneapolis** (D-04 in `docs/decisions.md`). Continue with its data; the working candidate is the 2024 season. Checks and sources: `docs/references/datasets.md` and `docs/references/dataset-checks.json`. Slice: June 3–9, 2024 for profiles, June 10–16 for evaluation; see D-06 and the model description in docs/references/experiment.md (formerly replay). Distinguish scooters from bicycles, API UTC from local `America/Chicago` time, and street IDs from trail IDs; explicitly measure geometry join coverage.

Geographic layers and preparation are described in `docs/references/geography.md`; recipe: `scripts/prepare_geography.py`. Land use from 2020 and current streets/boundaries do not form a single 2024 snapshot. Area shares and heuristic neighborhood labels are not population, job, or demand density. Check daily flows against trips. The MVP uses a directed graph of the largest strongly connected component; topology and timing limitations are in docs/references/experiment.md (formerly replay).

## Before starting work

Multistop trip code exists as an optional Python mode, `DispatchConfig(multistop=True)`, default `False`; the public API/UI does not activate it. The experiment was rerun after correcting SA cooling: morning 6/45 completions (not 9/45 from the older constant-temperature version), evening 45/45. The independent repeat audit of the experiment was not completed (interrupted by quota); do not claim the experiment passed that audit. Distinguish the main 216-run corpus, sensitivity 900, and optional 540; versions and hashes are in the artifacts. Results and limitations: [docs/model.md](docs/model.md) and [docs/benchmarks.md](docs/benchmarks.md).

The latest brief is `/Users/fblrkus/Downloads/Week 14 Lecture Slides.pdf`, SHA-256 `2f20bf9235e57110b78311f4cc32b6cf62938c0de8d0d9f8549353571ae75a79` (S10 in requirements). The copy in `itai-lectures/` is older. Green clarifications on pp. 20/22/24: course algorithms are the foundation, external algorithms are only a limited supplement; all vans start empty; final metrics include both makespan and total actual mileage. Preserve these invariants when extending the model.

1. Read `README.md`, `docs/requirements.md`, `docs/course.md`, `docs/decisions.md`, and `docs/table.md`.
2. Check `git status` and existing changes. Do not overwrite others' work.
3. Find an appropriate task or add one. Before editing files, record the owner, `in_progress` status, and scope in `docs/table.md`.
4. If the scope is already occupied, agree on overlap through the task or the user. Do not start parallel agents without explicit instruction.

## Documentation and reports

- Canonical documents are listed in [docs/README.md](docs/README.md). Add new facts to them, not separate journals.
- **Do not commit internal agent reports**: audits, fix logs, clean-clone checks, drafts, or logs. Store them locally in the ignored `.work/reports/` directory (or outside the repository); only conclusions in canonical documents, code, tests, and data belong in Git.
- Do not name models or session identifiers in `docs/table.md`: work performed for the user is recorded under `fblrkus`.
- Write natural, properly spaced text, including spaces between words, numbers, and units (`175 scooters`, `10.5 min`). Working communication with the user may remain in Russian.

## Sources and decisions

- Distinguish confirmed requirements, team proposals, and open questions. Do not present assumptions as instructor requirements.
- Preserve a link or filename and slide number for new requirements. Record contradictions in `docs/decisions.md`; do not resolve them silently.
- Do not change deadlines, criteria, or constraints without a source. On December 1, 2026, the user confirmed MSK (UTC+3) and the team's presence in the shared team roster (S13 in requirements, D-17). On December 2, 2026, the user accepted the working Docker/Linux server as an independent environment and instructed us to close QA-01 (D-23); do not attribute that check to another participant's laptop. Rehearsal and demo fallback remain separate work. Run the final benchmark after freezing the model/coefficients (BENCH-07); final English translation is I18N-01 / D-20; see `docs/table.md` for the current order.
- The earlier working-documentation language was Russian; algorithm names and technical identifiers could remain in English. **D-20 / I18N-01 explicitly authorizes the final user-facing UI, README, and project documentation in English after BENCH-07. The earlier Russian-only documentation rule does not apply to this final translation.** Working communication with the user may remain in Russian.
- Record significant decisions in `docs/decisions.md` with date, reason, and consequences.
- Follow `week1 lecture.pdf`, pp. 6–8: cite borrowed material; participants must understand LLM results and the selected method. The hackathon's permission to use LLMs does not cancel this rule. Do not invent a mandatory AI disclosure format if the materials specify none.

## During implementation

- First agree on the minimal demonstrable task and find the corresponding algorithms in the course materials. Each participant must understand their part and the overall methodology.
- The MVP compares none, greedy, and simulated annealing; the course connection is in `docs/course.md`. TSP, A*, and demand forecasting address different parts of the task; do not present any one as the complete rebalancing model.
- Prioritize working core functionality, a reproducible benchmark, and an understandable explanation. Do not complicate the prototype without measurable benefit.
- Label synthetic data explicitly. Record the seed, scenario parameters, and units. Do not describe simulation as an operator's real-world result.
- Compare methods on identical scenarios and conditions. Measure runtime separately from solution quality. Do not invent metrics or results.
- Explicitly define rebalancing constraints: inventories, carrier capacity, travel times, and scooter availability. Describe simplifications; do not promise physical realism without validation.
- Check changed behavior appropriately. Record actual commands and results; if a check was not run, say so.
- Update README when runnable code is introduced. The demo must have clear, reproducible launch instructions.
- Do not commit keys, tokens, personal data, or large raw datasets. For external data and borrowed material, preserve source, terms of use, and attribution.

## Coordination and completion

For now, `docs/table.md` is the single task registry. Use stable IDs, one owner per task, and links to results. Do not assign people without their consent. The table describes GitHub Issues workflow; switching requires an explicit team decision to avoid maintaining two independent registries.

On completion, update task status, result, and validation. `done` means the result exists and meets the acceptance criterion. For unfinished work, specify the next step or a concrete blocker. The final message must list the result, checks, and remaining limitations. Perform commits, pushes, PRs, and external submissions within the assigned scope; preparing files is not an instruction to submit them to the instructor.
