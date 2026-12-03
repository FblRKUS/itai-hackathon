# Initial external sources

Checked December 1, 2026. This is a short starting list of primary sources, not a literature review or a selected architecture. Course materials have been received; use the [course map](../course.md) first. In particular, OR-Tools should not automatically be treated as a method taught in the course.

| Source | What to study | Limitation |
| --- | --- | --- |
| [Google OR-Tools: Vehicle Routing with Pickups and Deliveries](https://developers.google.com/optimization/routing/pickup_delivery) | Example routing model with pickups and deliveries, vehicle linkage, and visit order | The example alone does not solve the entire dynamic rebalancing problem. Check applicability and algorithms against the course |
| [GBFS: FAQ](https://gbfs.org/documentation/faq/) | Understand the purpose of the open shared mobility data standard | GBFS describes current state and is not intended for trip or maintenance history; it is not automatically a demand training dataset |
| [GBFS: specification](https://www.gbfs.org/documentation/) | Study the system state format if external data integration is needed | A standard does not guarantee an available feed from the required operator or a suitable license for particular data |

## Next steps after reviewing the lectures

1. Choose a method from the existing [course map](../course.md), which lists pages and possible roles for each approach. Tutorial 6 has detailed SA and tabu search examples; GA and ACO also appear in the lectures.
2. Determine which data the minimal prototype actually needs. If suitable data is unavailable, consider explicitly labeled synthetic scenarios; this remains a proposal.
3. Choose a simple baseline and one main method, define constraints, and compare on identical inputs. Specific methods have not yet been selected.
4. Before using external code or data, check terms and record the version and attribution. Do not spend most of the hackathon on integrations if a local reproducible scenario can support the demonstration.

A separate [search and comparison of city datasets](datasets.md) was completed: metadata and limited samples from Austin, Chicago, and Minneapolis, plus the Munich publication, were checked. Full datasets were not downloaded, no benchmark was created, and algorithm quality was not measured.
