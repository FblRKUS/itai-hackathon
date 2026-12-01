"""Greedy and simulated annealing over feasible pickup/delivery pairs.

The objective sees current inventory and training-period targets only.
"""

import math
import random


def decode(order, stock, targets, distances, position, config):
    supplies = [max(0, a - b) for a, b in zip(stock, targets)]
    deficits = [max(0, b - a) for a, b in zip(stock, targets)]
    elapsed = 0.0
    km = 0.0
    moved = 0
    plan = []
    for source, destination in order:
        quantity = min(supplies[source], deficits[destination], config.capacity)
        first, second = distances[position][source], distances[source][destination]
        if not quantity or first is None or second is None:
            continue
        travel = (first + second) / config.speed_kmh * 60
        service = 2 * (config.stop_minutes + config.handling_minutes * quantity)
        if elapsed + travel + service > config.plan_minutes:
            continue
        supplies[source] -= quantity
        deficits[destination] -= quantity
        elapsed += travel + service
        km += first + second
        moved += quantity
        plan.append((source, destination, quantity))
        position = destination
        if len(plan) >= 3:
            break
    # 1 unit of forecast shortage costs 100 points; 1 km costs 2 points.
    return plan, 100 * moved - 2 * km


def optimize(order, stock, targets, distances, position, config):
    rng = random.Random(config.seed)
    current = list(order)
    best_plan, best_score = decode(current, stock, targets, distances, position, config)
    score = best_score
    best_order = current[:]
    if len(current) < 2:
        return best_plan, best_score
    temperature = 100.0
    for _ in range(config.iterations):
        candidate = current[:]
        a, b = rng.sample(range(len(candidate)), 2)
        candidate[a], candidate[b] = candidate[b], candidate[a]
        plan, candidate_score = decode(candidate, stock, targets, distances, position, config)
        delta = candidate_score - score
        if delta >= 0 or rng.random() < math.exp(max(-700, delta / temperature)):
            current, score = candidate, candidate_score
        if candidate_score > best_score:
            best_order, best_plan, best_score = candidate, plan, candidate_score
        temperature = max(0.1, temperature * 0.985)
    return best_plan, best_score


def choose(stock, targets, distances, position, config):
    if config.method == "none":
        return []
    donors = [i for i in range(len(stock)) if stock[i] > targets[i]]
    receivers = [i for i in range(len(stock)) if targets[i] > stock[i]]
    jobs = [(a, b) for a in donors for b in receivers
            if distances[position][a] is not None and distances[a][b] is not None]
    # Same initial candidate ordering for greedy and SA, bounded search space.
    def priority(job):
        a, b = job
        q = min(stock[a] - targets[a], targets[b] - stock[b], config.capacity)
        km = distances[position][a] + distances[a][b]
        return (-q / (km + 0.5), km, a, b)
    jobs.sort(key=priority)
    jobs = jobs[:80]
    if config.method == "greedy":
        return decode(jobs, stock, targets, distances, position, config)[0]
    return optimize(jobs, stock, targets, distances, position, config)[0]
