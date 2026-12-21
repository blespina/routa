# Adaptive Large Neighborhood Search (ALNS)

`ALNSSolver` in `src/routa/solvers/alns_solver.py` implements Adaptive Large
Neighborhood Search for a single D-MDVRPTW snapshot. It shares the `BaseSolver`
interface with the greedy heuristic and exact/bounded-gap MILP solvers:

```python
from routa.schemas.solution import SolverConfig
from routa.solvers import ALNSSolver

solution = ALNSSolver().solve(instance, config)
```

## Algorithm Overview

1. **Initial construction.** When warm-starting is enabled and no locked arcs
   are present, the solver starts from the greedy heuristic solution. Otherwise
   it starts each vehicle at its depot, seeds locked-arc chains, and inserts
   customers using best insertion. Locked arcs are tracked to keep chains
   intact during later moves.
2. **Destroy and repair loop.** Each iteration selects one destroy operator and
   one repair operator through adaptive roulette-wheel selection, removes a
   number of unprotected customers, repairs the partial solution, and evaluates
   the objective.
3. **Acceptance and scoring.** Improving moves are accepted immediately;
   worsening moves are accepted with a simulated-annealing probability.
   Operator weights update per scoring segment using rewards for a new global
   best (`score_new_best`), an improving move (`score_improved`), and an
   accepted non-improving move (`score_accepted`).
4. **Termination.** The loop stops at `max_iterations`, `time_limit`,
   `no_improvement_limit` (when set), an early construction error, or an
   immediately exhausted iteration/time budget.
5. **Feasibility check.** The final solution is passed through the independent
   feasibility validator to set `metrics.is_feasible`. Deferred customers are
   optional (non-mandatory) customers left unassigned; mandatory customer
   coverage and locked arcs are enforced during search.

Randomness uses `SolverConfig.random_seed` with a local `random.Random`
instance. `time_limit` is wall-clock based, so runs near that limit can stop at
different iterations even with the same seed.

## Operators

Destroy operators remove customers from the current solution without breaking
protected locked-arc nodes:

| Destroy operator | Behavior |
| --- | --- |
| `random` | Removes a uniformly random set of eligible customers. |
| `worst` | Removes customers with the largest removal gain, biased toward the top by randomization. |
| `shaw` | Removes a related cluster based on travel distance, time windows, and demand. |
| `route` | Removes all removable customers from a randomly selected unprotected route; falls back to `random` if none qualify. |

Repair operators reinsert mandatory customers and profitable optional
customers while respecting capacity, time windows, resources, and locked arcs:

| Repair operator | Behavior |
| --- | --- |
| `greedy` | Inserts pending mandatory and profitable optional customers at the best feasible position. |
| `regret2` | Orders insertions by regret-2 cost difference to prioritize customers with fewer good insertion options. |
| `random_greedy` | Uses randomized greedy insertion order/tie-breaking for diversification. |

## Configuration

`SolverConfig` provides `max_iterations`, `time_limit`, `random_seed`,
`mip_rel_gap`, and `algorithm_params`. ALNS reads its own keys from
`algorithm_params` through `ALNSConfig`; unknown keys or invalid values fail
`ALNSConfig` validation. Defaults are shown below.

| Key | Default | Meaning |
| --- | --- | --- |
| `destroy_operators` | `["random", "worst", "shaw", "route"]` | Registered destroy operators to use; must be non-empty. |
| `repair_operators` | `["greedy", "regret2", "random_greedy"]` | Registered repair operators to use; must be non-empty. |
| `min_removal` | `1` | Minimum customers removed per destroy move. |
| `max_removal_fraction` | `0.35` | Maximum fraction of customers removed per move, in `(0, 1]`. |
| `regret_k` | `2` | Regret order used by regret repair; must be `>= 2`. |
| `segment_length` | `25` | Iterations per adaptive scoring segment; must be `>= 1`. |
| `reaction_factor` | `0.2` | Weight update reaction factor. |
| `score_new_best` | `33.0` | Reward for a new global best. |
| `score_improved` | `9.0` | Reward for an improving move. |
| `score_accepted` | `3.0` | Reward for an accepted non-improving move. |
| `weight_floor` | `0.05` | Minimum adaptive operator weight. |
| `temperature_start_fraction` | `0.05` | Starting SA temperature as a fraction of initial objective magnitude. |
| `temperature_end` | `0.001` | Final SA temperature. |
| `no_improvement_limit` | `None` | Optional iteration count without improvement that stops the search. |
| `warm_start` | `False` | Start from the greedy heuristic when no locked arcs exist. |

## Diagnostics

`RoutingSolution.algorithm_stats` records search diagnostics for the solver
return path. These diagnostics are intentionally excluded from transport
`SchedulePlanDTO` and plan identity.

| Statistic | Meaning |
| --- | --- |
| `iterations` | Completed ALNS iterations. |
| `initial_objective`, `best_objective` | Objective before and after search. |
| `accepted`, `improved`, `new_best` | Accepted moves, improvements over current, and new global bests. |
| `temperature_final` | Simulated-annealing temperature at the end. |
| `destroy_weights`, `repair_weights`, `destroy_usage`, `repair_usage`, `destroy_scores`, `repair_scores` | Per-operator adaptive selector state. |
| `termination` | `max_iterations`, `time_limit`, `no_improvement`, or `error`. |
| `locked_arcs_preserved` | Whether all locked arcs survived in the final routes. |
| `error` | Present when construction or locked-arc validation failed. |

The transport boundary exposes a plan as a content-addressed
`SchedulePlanDTO` and reports feasibility through `StepResultDTO`. See
[Transport Contracts](contracts.md) for the published snapshot, plan, audit,
and error schemas.
