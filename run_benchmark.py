"""Finite model and solver from the supplied 2026-11-28 Stage 2 technical appendix.
All probabilities, utility and resource units in this module are synthetic.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from functools import lru_cache




@dataclass(frozen=True)
class World:
    probability: float
    observations: tuple[int, ...]
    utilities: tuple[float, ...]


@dataclass(frozen=True)
class Problem:
    name: str
    description: str
    query_names: tuple[str, ...]
    resources: tuple[int, ...]
    action_names: tuple[str, ...]
    worlds: tuple[World, ...]
    budget: int


def problems() -> list[Problem]:
    p1 = Problem(
        "complementarity", "Two checks jointly justify a decision; neither is worth its cost alone.",
        ("check_1", "check_2"), (6, 6), ("defer", "proceed"),
        tuple(World(.25, (a, b), (0., 60. if a and b else -40.))
              for a, b in itertools.product((0, 1), repeat=2)), 12)
    p2 = Problem(
        "ratio_budget", "A cheap high-ratio query consumes budget needed by a more valuable query.",
        ("cheap_B", "expensive_A"), (1, 4), ("defer", "choose_A", "choose_B"),
        tuple(World(.25, (b, a), (0., 20. if a else -20., 12. if b else -12.))
              for a, b in itertools.product((0, 1), repeat=2)), 4)
    p3 = Problem(
        "irrelevant_entropy", "High-entropy information is irrelevant to the terminal decision.",
        ("irrelevant_4_bits", "decision_parameter"), (1, 2), ("defer", "proceed"),
        tuple(World((.1 if g else .9)/16., (noise, g), (0., 100. if g else -10.))
              for noise in range(16) for g in (0, 1)), 2)
    # The first two sources have exactly the same observation.  The third source
    # is conditionally independent of the first given g, with accuracy 0.8.
    p4 = Problem(
        "dependent_sources", "A mirror repeats the same signal; a genuinely independent check can add value.",
        ("source", "mirror_of_source", "independent_check"), (1, 1, 2), ("defer", "proceed"),
        tuple(World(.5*(.8 if y == g else .2)*(.8 if z == g else .2),
                    (y, y, z), (0., 100. if g else -900.))
              for g, y, z in itertools.product((0, 1), repeat=3)), 3)
    return [p1, p2, p3, p4]


class Solver:
    def __init__(self, problem: Problem, cost_scale: float = 1.):
        self.p = problem
        self.cost_scale = cost_scale
        self.initial = (-1,) * len(problem.query_names)

    @lru_cache(None)
    def posterior(self, state):
        selected = tuple((j, w.probability) for j, w in enumerate(self.p.worlds)
                         if all(x == -1 or x == w.observations[i] for i, x in enumerate(state)))
        total = sum(p for _, p in selected)
        assert total > 0
        return tuple((j, p/total) for j, p in selected)

    @lru_cache(None)
    def terminal(self, state):
        means = [sum(p*self.p.worlds[j].utilities[a] for j, p in self.posterior(state))
                 for a in range(len(self.p.action_names))]
        best = max(range(len(means)), key=lambda a: (means[a], -a))
        return means[best], best

    def feasible(self, state, remaining):
        return [i for i, x in enumerate(state) if x == -1 and self.p.resources[i] <= remaining]

    @lru_cache(None)
    def branches(self, state, query):
        outcomes = {}
        for j, probability in self.posterior(state):
            y = self.p.worlds[j].observations[query]
            outcomes[y] = outcomes.get(y, 0.) + probability
        result = []
        for y, probability in sorted(outcomes.items()):
            next_state = list(state)
            next_state[query] = y
            result.append((probability, tuple(next_state)))
        return tuple(result)

    def evsi(self, state, query):
        return sum(p*self.terminal(s)[0] for p, s in self.branches(state, query)) - self.terminal(state)[0]

    @lru_cache(None)
    def optimal(self, state, remaining):
        best_value, best_query = self.terminal(state)[0], -1
        for query in self.feasible(state, remaining):
            value = -self.cost_scale*self.p.resources[query] + sum(
                probability*self.optimal(next_state, remaining-self.p.resources[query])[0]
                for probability, next_state in self.branches(state, query))
            if value > best_value + 1e-10:
                best_value, best_query = value, query
        return best_value, best_query

    def policy(self, name, state, remaining):
        qs = self.feasible(state, remaining)
        if name == "exact":
            return self.optimal(state, remaining)[1]
        if name == "stop" or not qs:
            return -1
        if name == "fixed":
            return qs[0]
        if name == "entropy":
            def entropy(query):
                return -sum(p*math.log2(p) for p, _ in self.branches(state, query))
            query = max(qs, key=lambda q: (entropy(q), -q))
            return query if entropy(query) > 1e-10 else -1
        if name in ("myopic_net", "myopic_ratio"):
            positive = [q for q in qs if self.evsi(state, q) > self.cost_scale*self.p.resources[q] + 1e-10]
            if not positive:
                return -1
            if name == "myopic_net":
                return max(positive, key=lambda q: (self.evsi(state, q)-self.cost_scale*self.p.resources[q], -q))
            return max(positive, key=lambda q: (self.evsi(state, q)/self.p.resources[q], -q))
        raise ValueError(name)

    def evaluate(self, name):
        # Explicit enumeration independently of the Bellman expectation recursion.
        terminal = resources = calls = harmful = regret = 0.
        traces = []
        for w in self.p.worlds:
            state, remaining, queries = self.initial, self.p.budget, []
            while True:
                query = self.policy(name, state, remaining)
                if query == -1:
                    break
                assert state[query] == -1
                assert self.p.resources[query] <= remaining
                next_state = list(state)
                next_state[query] = w.observations[query]
                queries.append({"query":self.p.query_names[query], "observation":w.observations[query],
                                "evsi_before":self.evsi(state, query),
                                "resource_cost":self.p.resources[query]})
                state = tuple(next_state)
                remaining -= self.p.resources[query]
            _, action = self.terminal(state)
            utility = w.utilities[action]
            used = self.p.budget-remaining
            terminal += w.probability*utility
            resources += w.probability*used
            calls += w.probability*len(queries)
            harmful += w.probability*(utility < 0)
            regret += w.probability*(max(w.utilities)-utility)
            traces.append({"world_probability":w.probability,"world_observations":w.observations,
                           "queries":queries,"action":self.p.action_names[action],
                           "terminal_utility":utility,"resource_units":used})
        return {"problem":self.p.name,"policy":name,"cost_scale":self.cost_scale,
                "expected_terminal_utility":terminal,"expected_resource_units":resources,
                "expected_query_count":calls,"expected_net_utility":terminal-self.cost_scale*resources,
                "harmful_action_probability":harmful,"perfect_information_regret":regret,
                "first_query":self.p.query_names[self.policy(name,self.initial,self.p.budget)]
                    if self.policy(name,self.initial,self.p.budget) >= 0 else "STOP",
                "world_traces":traces}



@lru_cache(maxsize=1)
def synthetic_results():
    rows = []
    for problem in problems():
        solver = Solver(problem)
        exact = solver.optimal(solver.initial, problem.budget)[0]
        for name in ("stop", "fixed", "entropy", "myopic_net", "myopic_ratio", "exact"):
            row = solver.evaluate(name)
            row.pop("world_traces")
            row["gap_to_exact_net_utility"] = exact - row["expected_net_utility"]
            rows.append(row)
    return dict(kind="finite_synthetic", fixtures=4, policies=6, rows=rows,
                units="dimensionless utility; resource units fixed by the synthetic task",
                provenance="Stage 2 technical appendix, 2026-11-28, decision_policy_experiment.py",
                limits="No observed clinical or commercial outcomes, real-world policy ranking, or calibrated live EVSI.")
