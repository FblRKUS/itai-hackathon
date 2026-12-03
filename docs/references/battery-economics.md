# Next model: batteries, three vans, and economics

These are the initial decisions and design following the user's clarifications on December 1, 2026. Implementation is already in backend/dispatch.py; current operating parameters, checks, and limitations are in [model.md](../model.md). The provenance of decisions is retained below; the formulas and open questions from the initial design should not be read as a description of the current code.

## User decisions

- Three vans. In brief compliance mode, each holds 10 scooters (Week 14, p. 22); the MVP at that point still used one with capacity 20.
- A scooter's initial charge is random; release from the depot only at 100%.
- Charge and wear persist between days; there is no daily reinitialization.
- Nominal range is 50 km; individual random reductions, only downward, represent wear.
- A depleted scooter may wait indefinitely for collection; no hard deadline or penalty solely for waiting is introduced.
- A large penalty applies when a customer is refused because the locally available fleet lacks sufficient charge.
- The additional economic mode aims to maximize profitability; van operating costs are multiplied by 1.5. The user clarified that this means cost, not shift duration. The multiplier applies to declared model costs, not a comparison with a ride price.
- Returning by the end of the shift is optional but desirable; account for a soft terminal cost of the remaining return separately from actual mileage.

## Charge and wear are different variables

For each virtual scooter, retain `id`, state/location, charge `soc` from 0 to 1, battery health `health` no greater than 1, and accumulated mileage. A degraded battery still displays 100% when fully charged but provides less than 50 km:

`remaining_range_km = 50 * health * soc`.

Initial `soc` is drawn once when the scenario is created using a separate environment seed. Its distribution and range have not yet been chosen. The wear proposal is a small initial individual capacity loss followed by occasional nonnegative random losses based on accumulated cycles/mileage. Frequency, size, lower bound, and triggering event still need to be chosen. Do not redraw health for each trip/day or increase it after charging. Degradation is our additional feature: slide 25 allows it to be ignored in the mandatory part.

Link energy consumption to customer trip length. Raw trips contain `TripDistance`, but the bundle at that point did not retain it: before implementation, check units, missing values, and outliers against metadata and extend preparation. Do not substitute driving distance between neighborhood service points for customer trip length. If no scooter has enough charge for the trip, the rental does not start; the reserve charge threshold needs to be defined.

The public trip table has no persistent scooter identifier: `TripID` identifies a trip. Continuous individual batteries and scooter selection for each trip will therefore be a synthetic reconstruction, not an observed history of particular vehicles. Separate the environment seed from the SA seed; initial scooters and random parameters must be identical for every policy.

## Between days

Create a continuous timeline including the night: carry over charge, positions, van cargo, unfinished trips, and charging queues/states. Do not substitute a new observed inventory snapshot in the morning: it would destroy the state created by our policy. Use subsequent morning snapshots as an external comparison, not a model reset. In the baseline mode, slide 25 requires weekdays only; do not join Friday to Monday as if the weekend did not exist. Start multiday experiments with consecutive weekdays and explicitly define rules for skipping weekends.

Unknown/trail endpoints and external arrivals require separate accounting for virtual scooters/charge. Do not recreate the same virtual ID or lose units across the boundary; record external assumptions in the audit.

At the depot, track waiting, charging, and ready inventory separately. Charging takes nonzero time, is limited by charging places, and starts automatically after unloading. Only ready scooters at 100% are picked up; fleet conservation includes the city, customer trips, vans, and depot. Three vans share inventory, so reservations must prevent the same scooter being assigned three times.

## Refusals and profitability

Proposed observable event `energy_blocked`: a request is rejected, physical scooters exist within the allowed zone, but none has sufficient remaining range. Count refusals in empty zones separately. A depleted scooter nearby does not prove that earlier collection would have prevented a refusal: delivery, charging, and return must also fit in time. To assess a strategy's effect, compare identical request streams under different policies; do not infer causation from a single flag.

In economic mode, calculate separately:

`operating_profit = ride_revenue - 1.5 * base_van_cost - charging_cost`.

`objective = operating_profit - energy_blocked_penalty - terminal_return_cost`.

This is a proposed structure, not approved weights or a guaranteed global optimum. The large penalty models lost opportunity/service quality, not a real cash expense. Lost revenue is already absent from `ride_revenue`; do not disguise the penalty as that revenue a second time. Display profit and objective separately. Van expenses may include mileage and working time; define idle and shift costs identically for all policies. Specific tariffs and rates are not yet set, so results are in model units only.

By user decision, waiting while depleted has no direct penalty/deadline. A scooter in an area without demand may be left uncollected; in an area with refusals, collection gains expected value. The planner uses available current state and training-week profiles, not actual future requests. Delayed charging needs a horizon that captures later benefit; otherwise collection near the end of the window will be systematically undervalued.

In the mandatory presentation mode from slides 23–24, show resolved/remaining imbalances, total mileage, and makespan for completing all tasks separately. If tasks remain unfinished or unreachable, do not present the time of the last completed task as the completion time for all tasks. A profitable policy that deliberately leaves imbalance has not completed the mandatory task.

## Still undecided

Depot count/coordinates and charging capacity: [research](depot-research.md); initial charge/wear distribution, charging rate, initial reserve, reserve charge threshold; tariffs, base costs, penalty size, and return weight. The main scenario fleet must contain 150–200 scooters; historical thousands remain a source for the distribution, not silently the same task. Record these parameters before comparison, then check sensitivity.
