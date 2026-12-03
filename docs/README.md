# Project documentation

Prototype for rebalancing and routing shared scooters (Minneapolis, 2024). Team **secret deepseek api**. Running the project: [root README](../README.md); agent rules: [AGENTS.md](../AGENTS.md).

## Main documents

| File | Contents |
| --- | --- |
| [requirements.md](requirements.md) | Brief, deadlines, grading, requirement sources |
| [table.md](table.md) | Tasks, owners, statuses and results |
| [decisions.md](decisions.md) | Decisions and open questions |
| [model.md](model.md) | Simulator rules, algorithms (none/greedy/SA), batteries, economics, limitations |
| [api.md](api.md) | Public dispatcher API |
| [benchmarks.md](benchmarks.md) | Shared benchmark v2 (1000 cases) and experiment data links |
| [demo.md](demo.md) | Demo script, interface, charging testbed, backup screenshots |
| [deployment.md](deployment.md) | Resource measurements (1 CPU / 2 GiB server) and Docker plan |
| [course.md](course.md) | Course algorithms with page references and their project roles |

## Reference materials (`references/`)

| File | Contents |
| --- | --- |
| [materials.md](references/materials.md) | Lecture catalog and SHA-256 |
| [datasets.md](references/datasets.md), [dataset-checks.json](references/dataset-checks.json) | Open data comparison and checks |
| [geography.md](references/geography.md) | Streets, neighborhoods, land use, map preparation |
| [experiment.md](references/experiment.md), [benchmark.md](references/benchmark.md) | Legacy replay and its benchmark |
| [battery-economics.md](references/battery-economics.md) | Original battery and economics decisions |
| [depot-research.md](references/depot-research.md) | Search for depot data (unconfirmed) |
| [charging-demo.md](references/charging-demo.md) | Synthetic charging testbed |
| [research.md](references/research.md) | Initial external sources |

## Rules

Internal agent reports (audits, fix logs, clone checks) are not committed to Git: they stay locally in `.work/reports/`. Canonical documents contain only conclusions.
