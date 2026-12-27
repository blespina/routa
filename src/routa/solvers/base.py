"""Abstract base class for routing solvers."""

from abc import ABC, abstractmethod

from routa.schemas.instance import RoutingInstance
from routa.schemas.solution import RoutingSolution, SolverConfig


class BaseSolver(ABC):
    """Abstract base class defining the uniform solver interface."""

    @abstractmethod
    def solve(self, instance: RoutingInstance, config: SolverConfig) -> RoutingSolution:
        """Solve the routing instance and return a routing solution.

        Parameters
        ----------
        instance : RoutingInstance
            The routing problem instance to solve.
        config : SolverConfig
            Configuration parameters for the solver.

        Returns
        -------
        RoutingSolution
            The computed routing solution.
        """
        pass
