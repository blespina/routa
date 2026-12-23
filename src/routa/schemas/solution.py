"""Routing solution and solver configuration models."""

from __future__ import annotations

import math
from typing import Dict, List, Tuple, Union

from pydantic import BaseModel, Field, field_validator
from typing_extensions import TypeAliasType

ParameterValue = TypeAliasType(
    "ParameterValue",
    Union[
        None,
        bool,
        int,
        float,
        str,
        List["ParameterValue"],
        Tuple["ParameterValue", ...],
    ],
)

StatisticValue = TypeAliasType(
    "StatisticValue",
    Union[
        None,
        bool,
        int,
        float,
        str,
        List["StatisticValue"],
        Tuple["StatisticValue", ...],
        Dict[str, "StatisticValue"],
    ],
)


def _validate_primitive_tree(
    value: object,
    *,
    allow_mapping: bool,
) -> None:
    """Validate finite primitive values recursively.

    Parameters
    ----------
    value : object
        Candidate parameter or statistic value.
    allow_mapping : bool
        Whether nested string-keyed mappings are permitted.

    Raises
    ------
    ValueError
        If a non-finite float or unsupported value is encountered.
    """
    if value is None or isinstance(value, (bool, int, str)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("numeric values must be finite")
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _validate_primitive_tree(item, allow_mapping=allow_mapping)
        return
    if allow_mapping and isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("mapping keys must be strings")
            _validate_primitive_tree(item, allow_mapping=True)
        return
    raise ValueError("value must be a finite JSON scalar or nested array")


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
    algorithm_params : Dict[str, ParameterValue], optional
        Additional algorithm-specific tuning parameters with typed scalar or
        nested-array values.
    """

    max_iterations: int = 100
    time_limit: float = 60.0
    random_seed: int = 42
    mip_rel_gap: float = 1e-4
    algorithm_params: Dict[str, ParameterValue] = Field(default_factory=dict)

    @field_validator("algorithm_params")
    @classmethod
    def _validate_algorithm_params(
        cls, value: Dict[str, ParameterValue]
    ) -> Dict[str, ParameterValue]:
        """Validate finite parameter values."""
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise ValueError("algorithm parameter names must be non-empty strings")
            _validate_primitive_tree(item, allow_mapping=False)
        return value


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
    algorithm_stats : Dict[str, StatisticValue], optional
        Solver-specific typed diagnostic statistics.
    """

    instance_id: str
    routes: List[RouteAssignment] = Field(default_factory=list)
    metrics: SolutionMetrics = Field(default_factory=SolutionMetrics)
    solver_name: str = "UnknownSolver"
    deferred_customers: List[int] = Field(default_factory=list)
    algorithm_stats: Dict[str, StatisticValue] = Field(default_factory=dict)

    @field_validator("algorithm_stats")
    @classmethod
    def _validate_algorithm_stats(
        cls, value: Dict[str, StatisticValue]
    ) -> Dict[str, StatisticValue]:
        """Validate finite primitive statistics."""
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise ValueError("algorithm statistic names must be non-empty strings")
            _validate_primitive_tree(item, allow_mapping=True)
        return value
