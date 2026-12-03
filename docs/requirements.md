# Known requirements

Updated December 1, 2026 using the **latest version** of `Week 14 Lecture Slides.pdf` from `/Users/fblrkus/Downloads/` (S10). Slides 15–25 contain the rules and detailed brief; the green changes on pp. 20/22/24 are discussed below. The earlier copy in `itai-lectures/` remains historical source S8. [Version catalog](references/materials.md), [course map](course.md), [dispatcher implementation](model.md), [remaining tasks](table.md).

## Sources

| ID | Source received |
| --- | --- |
| S1 | Photo No. 1, “Brief”: topic and daily demand description |
| S2 | Photo No. 2, slide 15, “Steps”: submission procedure |
| S3 | Photo No. 3, slide 19, “Grading Criteria”: assessment |
| S4 | Photo No. 4, slide 20, “What is allowed and what is not”: rules |
| S5 | Text of the “Regarding Hackathon” message supplied by the user |
| S6 | `week1 lecture.pdf`, pp. 4, 6–8: hackathon contribution to the grade and academic integrity; original in the folder in the [catalog](references/materials.md) |
| S8 | `Week 14 Lecture Slides.pdf`, pp. 15–25: full rules and technical brief; received after the original photographs |
| S9 | `IntroAI - Week 14 Tutorial (LLM).pdf`, 15 pages: introduction to LLMs, not additional hackathon rules |
| S10 | Updated `Week 14 Lecture Slides.pdf`, `/Users/fblrkus/Downloads/`, 26 pages, SHA-256 `2f20bf9235e57110b78311f4cc32b6cf62938c0de8d0d9f8549353571ae75a79`; takes precedence over S8 in case of differences |
| S11 | [Munir, December 1, 2026: use shared benchmarks](https://t.me/c/3930028457/384); [Egor: the dataset is already published](https://t.me/c/3930028457/385). The user reported Munir’s like on the reply and explicitly instructed us to use this dataset |
| S12 | Shared dataset update: [instructions 14855](https://t.me/c/2925855228/14282/14855), [benchmarks_v2.zip 14856](https://t.me/c/2925855228/14282/14856); Egor 14857/14858 confirms “updates from us”, “1. Instructions 2. Benchmarks” (translated). ZIP SHA-256 `7dd6c9f8ff074483a3a477e8caa593c422783af6204f1bae64c200c528e63d7d`, TXT SHA-256 `52026633e62d9f617e93577156daa4ea9b5dd2962076df2305ca862f2dbbe1ef`; replaces v1 |
| S13 | User clarification in the working chat on December 1, 2026: the shared team roster exists and includes the team; deadlines use MSK (UTC+3). This is the user’s confirmation, not new slide text |
| S7 | Other course materials received: [algorithm map and page numbers](course.md), versions in the [catalog](references/materials.md) |

The original photographs were supplied in chat but are not included in the repository. The original presentation has now been received (S8); new requirements below come from it. Lecture page references are one-based and include the title page.

## Brief [S1, S8 pp. 21–22]

Topic: **Smart rebalancing and routing of shared scooters**. The hypothetical partner is an urban scooter-sharing operator similar to Whoosh, Lime or Bolt. No actual partnership or data access is claimed.

Scooters end up in different places after trips, and demand changes throughout the day:

| Period | Description in the brief |
| --- | --- |
| Morning, 07:00–10:00 | Trips from residential areas to public transport or final destinations; residential neighborhoods and transport hubs |
| Daytime, 10:00–17:00 | Demand shifts toward the center, business and tourist areas, offices, shopping malls, food courts, parks, waterfronts and pedestrian streets |
| Evening, 17:00–22:00 | Return flows and leisure: transport hubs, bars, restaurants, cinemas, parks and waterfronts |
| Night, 22:00–07:00 | Collection, charging and morning preparation; low demand except in nightlife areas on Fridays and Saturdays; service hubs, charging vans and morning deployment |

The statement that public transport does not run at night belongs to the brief’s scenario, not all cities. The instructor does not specify a city or real data sources; Minneapolis was chosen by the user. S8, p. 21 specifies a working day, night trips and most rebalancing before morning. The old MVP’s weekend replay is not the main scenario of the new brief.

## Changes in the latest version [S10]

The text was compared with S8, and the green passages were visually checked. Deadlines, team composition and grading criteria have not changed.

| Page | Clarification | Consequence for the project |
| --- | --- | --- |
| 20 | Algorithms not covered in the course may be used as supplements, but only to a very limited extent | The main optimizer is SA from Week 6; the greedy baseline and auxiliary pathfinding are explained separately. Do not make a new external optimizer the core of the solution |
| 22 | Vans are initially empty | Each van starts with zero cargo; the depot’s ready reserve stays at the depot until actually loaded. Later depot visits are allowed |
| 24 | Separate final metric 2: total distance of all vans | Show actual total distance alongside makespan; the remaining path in the soft return objective is not added to actual kilometers |

## Required model and functionality [S10, pp. 22–25]

- **150–200 scooters, 2–5 vans, capacity 10 scooters each; initial cargo is zero.** The user chose 3 vans. Old MVP settings (thousands of scooters, one van with capacity 20) belong to the research replay, not a scenario matching these numbers.
- A battery supports 20–50 km (the slide also states 40–75 minutes); an average rental lasts 10–12 minutes. These are guidelines in the brief, not validated Minneapolis characteristics. The user chose a nominal 50 km with individual downward variation as an extension.
- A simplified **city map is a weighted graph, with travel time as the weight**. Vans remain within the city.
- Weights change throughout the day due to congestion. It must be possible to block roads with an accident/repair event and **promptly replan the path of a van already moving**.
- Determine pickup/drop zones and quantities for each van, eliminate imbalances, minimize total distance and respect capacity. Rebalancing must finish before the next time slot: morning/daytime/evening/night.
- Build each van’s visit order and graph paths accounting for traffic. If the heuristic does not prove optimality, do not call the route provably optimal.

**Outputs for each benchmark (p. 24):** allocation of zones/jobs to vans; each van’s route sheet (zones, paths and times); final metric 1 — **time when all jobs finish, the maximum among vans (makespan)**; final metric 2 — **total distance actually traveled by all vans**. Include results in the presentation and show the simulation, including road closures in real time. When jobs remain incomplete, explicitly show the remainder and the absence of full completion.

**Allowed simplifications (p. 25):** weekdays only; charging is automatic and need not be controlled; do not model other road users, weather/winter, competitors, damage, battery degradation, refueling or theft. The map should be simplified. Some simplifications may be relaxed for extra functionality. Traffic remains a requirement on pp. 22–24: ignoring individual cars does not mean constant road weights.

The depot cycle, wear and economic objective were chosen by the user as extensions: [specification](references/battery-economics.md). They do not replace the required graph, replanning and output results. The shared benchmark format and evaluation are now defined by the adopted archive [S11]; its unreachable cases are shown through unmet_target/uncollected and the original score. Economic extension weights remain explicitly modeled assumptions.

## Organization and submission [S2, S5, S8 pp. 15–18]

- S5 says “up to 5”; full slide 16 specifies **5 members from any groups**, fewer only if no willing unassigned participants remain. A team name and each member’s IU email are required. Absence from the shared file by the deadline means opting out; there is no retake. Our roster of 5 has already been received.
- By **December 2, 2026, 19:00**, fill in the team roster table. S2 also calls for one PDF containing all team allocations to be submitted in Telegram. On December 1, 2026, the user confirmed that the shared file exists and includes our team [S13]; no repeat submission is needed within this project.
- By **December 3, 2026, 08:50**, one team member submits the presentation **`TeamName.PDF`** in Moodle.
- Defenses start **December 3, 2026, at 11:00**.
- The presentation is **at most 10 minutes**, followed by **5 minutes of Q&A**. All members attend physically except those officially excused with DoE confirmation. A working demo is mandatory.
- There are two parallel queues; the order and rooms will be announced on defense day by 10:30. The slides themselves do not specify a time zone; following the user’s confirmation [S13], all deadlines and defense times use MSK (UTC+3).
- Slide 17 requires a private repository until the deadline, then public. Checked December 1 using `gh repo view`: the current GitHub repository is PRIVATE; visibility was not changed. S5 allows GitHub/GitLab; [Ilya 382](https://t.me/c/3930028457/382) reported a direct clarification from the instructor that GitHub, GitLab and university GitLab are accepted. This is a student’s account; we use GitHub as already chosen by the user.

**Required presentation elements (p. 17):** each member’s responsibilities, including lack of contribution; explanation of algorithms; Pros & Cons; Future Work; benchmark results; a source-code link inside the PDF; acknowledgment of extra functionality borrowed from other teams, if any.

## Grading [S3]

The slide labels the main contribution **Total 10%**. `week1 lecture.pdf`, p. 4 [S6] also states that the hackathon contributes 10% of the course grade. Values below retain the slide’s units; do not convert them to another scale without confirmation.

| Criterion | Contribution |
| --- | --- |
| Prototype demonstration using the benchmark | 3% |
| Presentation quality | 1% |
| Explanation of methodology and algorithms | 2% |
| Pros and cons | 1% |
| Future work | 1% |
| Individual contribution | 2% |

A **1%** bonus is available for task-related extra functionality. The slide gives these options:

- One team creates a benchmark for all teams to test against and receives the bonus; easy/medium/hard inputs are an example.
- Original extra functionality or shared functionality approved by all teams.

**Shared benchmark adopted for our project [S11, S12]:** use the latest `benchmarks_v2.zip` from message 14856 with instructions 14855. Earlier archive 14801 (SHA680b4d55…) is historical v1 and is no longer the target input. After Munir requested shared tests, the user confirmed the instructor’s reaction and instructed us to use Egor’s dataset. Our 216/900/540 local comparisons supplement its 1000 scenarios.

V2 defines a directed weighted graph with edge length and travel time for four periods, 150–200 scooters, 2–5 empty vans of capacity 10, individual starting nodes, parallel routes and closures. Loading/unloading is instantaneous, charging is automatic, and returning to base is not required by default. Use exact input times; do not recalculate them from the web speed. Check validity and `complete` first, then `distance_km` and `makespan_minutes`; there is no single official formula adding km and minutes.

Our main table uses explicit `edge_ids` for every leg, including an empty list for a stop at the current node. The mode without them uses the evaluator’s router and needs a separate table; do not mix it with complete solutions. Preset events in a static benchmark do not by themselves prove that a team’s algorithm receives events online — live replanning is demonstrated separately. Instructions 14855 describe these as proposed shared rules; do not claim that all teams have already confirmed the same mode.

## Permissions and expectations [S4]

- Any technical stack, LLMs, libraries, etc. are allowed.
- S10, p. 20 limits algorithms outside the course to a very small supplementary role. This clarifies the expectations below and does not ban libraries or LLM assistance.
- Algorithms studied in Introduction to AI are expected. The materials received cover greedy, hill climbing, SA, tabu search, A*, GA, ACO, PSO, MCTS and PDDL planning; specific sources and possible roles appear in the [course map](course.md) [S7]. Using all methods is not required.
- Members must understand their implemented parts and the overall methodology.
- A prototype with working core functionality must be built in a short time. Minor bugs and imperfect documentation are acceptable.
- Academic misconduct is prohibited; the slide refers to Lecture 1. `week1 lecture.pdf`, p. 6 [S6] lists, among other things, plagiarism, cheating, contract work, reuse of previously credited work, fabrication, and LLM use without understanding the result or sufficient expertise. Page 8 requires attribution of used materials, including code. Permission to use LLMs at the hackathon coexists with the duty to understand the result.
- No special mandatory format for disclosing LLM use was found in the materials received. Do not substitute an invented requirement.

## Project decisions and open questions

FastAPI/React, real Minneapolis data, SA/greedy, an interactive web interface and the economic extension are project decisions. The instructor does not require a particular stack, ML forecasting, an LLM in the algorithm or real depot addresses. The graph map, dynamic traffic and closures are now explicitly required. Details and unresolved questions are in [decisions.md](decisions.md).
