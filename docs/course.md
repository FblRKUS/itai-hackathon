# Course map for the hackathon

Review of the folder received on December 1, 2026. [File catalog and versions](references/materials.md). Sources are outside the repository: `/Users/fblrkus/Downloads/itai-lectures/`. Below, page numbers refer to one-based PDF pages; HTML references name sections. The structure of all files and substantive sections relevant to the problem, methods and course rules were reviewed. This was not a page-by-page correctness check of every course formula.

## Topics confirmed by the materials

| Topic | Where to look | Possible project role — our proposal |
| --- | --- | --- |
| Rational agents, PEAS, environment properties, utility-based agents | `Week 3 Lecture.pdf`, pp. 4–16, 24–25; `IntroAI - Tutorial 3.pdf`; `IntroAI - Week 3 Lab.pdf` | Describe the dispatcher as an agent: observations, actions, success criterion; explicitly distinguish a static model from changing demand |
| Logic, expert systems and Prolog | `Week 2 Lecture.pdf`; `IntroAI - Tutorial 2.pdf`; `Week 2 Lab 1.pdf`; `Week 4 Lecture.pdf`; `IntroAI - Tutorial 4.pdf`; `Week_04_Lab_solutions.pdf` | Formalize action feasibility rules; the chosen task does not currently need a separate Prolog subsystem |
| State space, DFS/backtracking, heuristics | `Week 5 Lecture.pdf`, pp. 5–17; `Week 05 Lab.pdf` | Describe states, transitions and goals; a small exact reference can be considered separately |
| Greedy and hill climbing | `Week 5 Lecture.pdf`, pp. 31–55 | Fast baseline and local plan improvement |
| TSP and overview of methods | `IntroAI - Tutorial 6.pdf`, pp. 3–6 | A starting point for routes. Page 5 lists nearest neighbor, insertion, 2-opt/3-opt and exact methods in an overview; coverage is not equally detailed for every method |
| Simulated annealing | `Week 6 Lecture.pdf`, pp. 4–13; `IntroAI - Tutorial 6.pdf`, pp. 11–13; `Week 6 Lab 5 (no solutions).pdf` | Main candidate for improving the rebalancing plan; explicit minimization pseudocode appears on tutorial p. 13 |
| Tabu search | `Week 6 Lecture.pdf`, pp. 48–55; `IntroAI - Tutorial 6.pdf`, pp. 8–9 | Alternative to SA with move memory, tabu tenure and aspiration |
| A* and path heuristics | `Week 6 Lecture.pdf`, pp. 14–47 | Find paths between points on the road graph; it does not itself decide how many scooters to move or where |
| Minimax, alpha-beta | `Week 5 Lecture.pdf`, pp. 18–30; `IntroAI - Tutorial 5.pdf` | Course material, but our brief specifies no adversary with an opposing goal |
| MCTS | `Week 7 Lecture.pdf`, pp. 3–38; `Week 7 Lab.pdf` | Sequential planning option with a simulator; requires defined actions, rollout and reward |
| Genetic algorithms, selection/crossover/mutation | `Week 9 Lecture.pdf`, pp. 5–23 | Alternative plan optimizer; requires a solution representation and feasibility-preserving operators |
| Route representation and PMX | `Week 10 Lecture.pdf`, pp. 11–31, especially 19–28 | For permutation GA, verify that points stay unique; load constraints and pickup/delivery order need separate handling |
| PSO | `Week 11 Lecture.pdf`, pp. 3–26 | Candidate for continuous parameters; discrete routes require a special adaptation (p. 13) |
| ACO | `Week 11 Lecture.pdf`, pp. 27–41; `IntroAI - Tutorial 10.pdf`, pp. 2–10 | Alternative route construction method; define feasible steps, heuristic, pheromones and evaporation |
| Planning, STRIPS and PDDL | `IntroAI - Lecture 11 (PDDL).pdf`, pp. 6–16, 18–31; `IntroAI - Tutorial 11 (PDDL).pdf`; `Lab Week 12 (PDDL).pdf` | Describe move/pickup/dropoff and check preconditions. The classical model assumes a known static deterministic environment; dynamic demand needs additional decisions |
| ANN, perceptron, backpropagation | `Week 13 Lecture.pdf`, pp. 6–25; `Tutorial · Introduction to Neural Networks.html`, sections 01–07 | Possible demand forecasting if suitable data exists; a neural network is not stated as a mandatory hackathon component |

Course context and general rules: `week1 lecture.pdf`, pp. 4–10. `IntroAI 26 - Tutorial 1.pdf` concerns the Fourth Industrial Revolution, not technical hackathon rules. Week 8 is absent from the folder received; there is no need to reconstruct it from memory.

## A reasonable starting point for discussion

This is **a proposal for PLAN-01**, not an approved architecture or an additional instructor requirement.

1. Fix a small scenario with zones, current stocks, target stocks for a period and a capacity-limited carrier. Initially provide target stocks as scenario inputs; do not call them a trained forecast.
2. Build a shared simulator/plan validator and baseline: no rebalancing, then a simple greedy method choosing feasible transfers from surplus to deficit accounting for path cost.
3. Compare greedy with **one** main course method. SA is a convenient candidate because of the detailed TSP pseudocode; tabu search, GA and ACO remain alternatives.
4. Show residual deficit, served demand (if trips are modeled), carrier distance/time, computation time and constraint violations. Fix objective priorities or weights before comparing. Numbers have not yet been measured.
5. For random methods, use reproducible seeds and multiple repetitions. Give different methods identical inputs and an explicit computation budget. If demand is random, generate a shared request stream independently of the optimizer RNG.

## Conditions for a correct adaptation

- **TSP is only part of the task.** A visit tour does not specify transfer quantities, deficit, charging or capacity. A permutation alone does not guarantee feasible loading at every step.
- **SA:** for minimization, tutorial 6, p. 13 uses `delta = candidate_cost - current_cost`, acceptance of improvements and probability `exp(-delta / T)` for deterioration. Do not copy the sign from a maximization example without checking the objective direction. Record parameters and stopping criteria with results.
- **A*:** justify the heuristic and movement model for the specific graph. Do not treat distance between two points as proof of optimality of the entire rebalancing plan. Before implementation, check formulas against explanations: PDF extraction can lose symbols.
- **PDDL:** a valid plan is not necessarily optimal (`IntroAI - Lecture 11 (PDDL).pdf`, p. 16). When choosing a planner, specify what it optimizes and which PDDL extensions it supports.
- **Forecasting:** if ML is added, separate train/validation/test and exclude future observations from forecasts. HTML section 07 explains these sets; the XOR demonstration in section 06 does not itself establish generalization to new data.
- **Explanation:** prepare your own description of the chosen method’s state/representation, neighborhood or operators, objective function, constraints, stopping rule and weaknesses. A library does not replace understanding the algorithm.

## Course rules and AI assistance

`week1 lecture.pdf`, p. 6 lists plagiarism, cheating, contract work, resubmission of previously credited work, fabrication and other violations. It also includes LLM use without understanding results or sufficient domain expertise as academic misconduct. Page 8 requires attribution of used sources, including code.

The photograph of the hackathon rules (S4 in [requirements](requirements.md)) permits LLMs and libraries while requiring understanding of each member’s part and the overall methodology. These statements are compatible: tools are allowed, and participants remain responsible for understanding results and attributing borrowed work. No detailed special format for disclosing AI use was found in the materials received; do not invent one as a mandatory requirement.

General examples limiting assistance with individual assignments on p. 8 should not automatically become a ban on collaboration within an official hackathon team. If a specific ambiguity arises, preserve both sources and ask the instructor.

## Week 14 addition, received December 1

In the latest `/Users/fblrkus/Downloads/Week 14 Lecture Slides.pdf` (S10, hash in [materials.md](references/materials.md)), the green text on p. 20 clarifies that algorithms outside the course may only be used as very limited supplements. Simulated annealing remains the core of our solution (Week 6 Lecture, pp. 4–13; Tutorial 6, pp. 11–13). Greedy is an explainable baseline; Dijkstra in NetworkX is auxiliary graph pathfinding, not a substitute for SA in transfer assignment/order. We do not claim that the particular library implementation of Dijkstra was covered in lectures. We do not add outside optimizers without a need. Economics/batteries are model elements and additional constraints, not separate optimization algorithms.

`Week 14 Lecture Slides.pdf`, pp. 3–13: overview of generative AI, VAE/GAN/diffusion/LLM and limitations. Pages 15–25 contain the full hackathon rules; required functionality and outputs are listed in [requirements.md](requirements.md). The new lecture does not require adding an LLM to the dispatcher.

`IntroAI - Week 14 Tutorial (LLM).pdf`: 15 pages, internal title “Tutorial 13”. Page 7: next-token prediction; 8–9: tokenization; 10: Transformer; 11–12: attention and Query/Key/Value; 13–14: discussion of signs of AI-written text. Stylistic signs on p. 14 are not reliable proof of authorship and do not establish a special disclosure format for AI assistance.

SA remains applicable to job assignment/order and Dijkstra/A* to paths in our project. The newly required road closure event calls for graph updates and replanning the remaining path; a permutation optimizer does not replace that behavior. Profitability is a possible agent utility function (Week 3), not a requirement to train a neural network.
