"""Routing solution and solver configuration schemas."""

from typing import Any, Dict, List

from pydantic import BaseModel, Field


class SolverConfig(BaseModel):
    """Configuration parameters for routing solvers.

    Parameters
    ----------
    max_iterations : int, optional
        Maximum number of iterations for heuristic solvers.
    time_limit : float, optional
        Maximum execution time limit in seconds.
    random_seed : int, optional
        Random seed for reproducibility.
    mip_rel_gap : float, optional
        MIP relative optimality gap tolerance for exact solvers.
    algorithm_params : Dict[str, Any], optional
        Additional algorithm-specific tuning parameters.
    """

    max_iterations: int = 100
    time_limit: float = 60.0
    random_seed: int = 42
    mip_rel_gap: float = 1e-4
    algorithm_params: Dict[str, Any] = Field(default_factory=dict)


class RouteAssignment(BaseModel):
    """Details a single vehicle's assigned route.

    Parameters
    ----------
    vehicle_id : int
        ID of the vehicle performing the route.
    route : List[int]
        Ordered sequence of node IDs visited by the vehicle.
    arrival_times : List[float]
        Arrival time at each node in the route.
    departure_times : List[float]
        Departure time from each node in the route.
    """

    vehicle_id: int
    route: List[int] = Field(default_factory=list)
    arrival_times: List[float] = Field(default_factory=list)
    departure_times: List[float] = Field(default_factory=list)


class SolutionMetrics(BaseModel):
    """Summary metrics and performance indicators for a routing solution.

    Parameters
    ----------
    total_distance : float
        Total travel distance across all routes.
    total_travel_time : float
        Total travel time across all routes.
    total_wait_time : float
        Total wait time incurred at customer locations.
    is_feasible : bool
        Whether the solution satisfies all constraints.
    computation_time : float, optional
        Time taken by the solver in seconds.
    objective_value : float, optional
        Objective function value of the solution.
    deferred_count : int, optional
        Number of optional customers left deferred/unassigned.
    """

    total_distance: float = 0.0
    total_travel_time: float = 0.0
    total_wait_time: float = 0.0
    is_feasible: bool = False
    computation_time: float = 0.0
    objective_value: float = 0.0
    deferred_count: int = 0


class RoutingSolution(BaseModel):
    """Container output contract representing a complete routing solution.

    Parameters
    ----------
    instance_id : str
        ID of the instance being solved.
    routes : List[RouteAssignment]
        List of route assignments for the vehicle fleet.
    metrics : SolutionMetrics
        Evaluation metrics for the solution.
    solver_name : str
        Name or identifier of the solver that generated the solution.
    deferred_customers : List[int], optional
        IDs of optional customers left deferred/unassigned.
    algorithm_stats : Dict[str, Any], optional
        Solver-specific diagnostic statistics.
    """

    instance_id: str
    routes: List[RouteAssignment] = Field(default_factory=list)
    metrics: SolutionMetrics = Field(default_factory=SolutionMetrics)
    solver_name: str = "UnknownSolver"
    deferred_customers: List[int] = Field(default_factory=list)
    algorithm_stats: Dict[str, Any] = Field(default_factory=dict)
