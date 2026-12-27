"""Greedy then branch-and-cut solver pipeline."""

import time
from typing import Optional

from routa.schemas.instance import RoutingInstance
from routa.schemas.solution import RoutingSolution, SolverConfig
from routa.solvers.base import BaseSolver
from routa.solvers.branch_and_cut_solver import BranchAndCutSolver
from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver


class GreedyThenExactSolver(BaseSolver):
    """Fixed pipeline running greedy construction then exact warm-started solve.

    The greedy heuristic provides an initial feasible solution when possible.
    Branch-and-cut is then solved with that solution as a discrete warm start.
    If branch-and-cut is infeasible or fails while greedy was feasible, the
    greedy solution is returned as a fallback.
    """

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Solve using greedy construction followed by branch-and-cut.

        Parameters
        ----------
        instance : RoutingInstance
            The routing problem instance to solve.
        config : SolverConfig
            Configuration parameters for the solver.

        Returns
        -------
        RoutingSolution
            Feasible exact solution when available, otherwise the greedy
            fallback or an infeasible result. The returned solution is always
            labelled ``GreedyThenExactSolver``.
        """
        greedy_start = time.perf_counter()
        greedy_solution = GreedyHeuristicSolver().solve(instance, config)
        greedy_time_s = time.perf_counter() - greedy_start
        greedy_feasible = bool(greedy_solution.metrics.is_feasible)

        exact_solution: Optional[RoutingSolution] = None
        exact_start = time.perf_counter()
        if greedy_feasible:
            try:
                exact_solution = BranchAndCutSolver().solve(
                    instance, config, initial_solution=greedy_solution
                )
            except Exception:
                exact_solution = None
        else:
            try:
                exact_solution = BranchAndCutSolver().solve(
                    instance, config, initial_solution=None
                )
            except Exception:
                exact_solution = None
        exact_time_s = time.perf_counter() - exact_start

        warm_start_used = greedy_feasible
        fallback_to_greedy = False

        if exact_solution is not None and exact_solution.metrics.is_feasible:
            chosen = exact_solution
        elif greedy_feasible:
            chosen = greedy_solution
            fallback_to_greedy = True
        elif exact_solution is not None:
            chosen = exact_solution
        else:
            chosen = greedy_solution

        algorithm_stats = dict(chosen.algorithm_stats)
        algorithm_stats.update(
            {
                "greedy_feasible": greedy_feasible,
                "warm_start_used": warm_start_used,
                "fallback_to_greedy": fallback_to_greedy,
                "greedy_time_s": greedy_time_s,
                "exact_time_s": exact_time_s,
            }
        )
        return chosen.model_copy(
            update={
                "solver_name": "GreedyThenExactSolver",
                "algorithm_stats": algorithm_stats,
            }
        )
