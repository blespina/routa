"""Shared fixtures for transport contract tests."""

from typing import Callable, List, Optional, Tuple

import pytest

from routa.io.contracts import (
    LockedArcDTO,
    NodeDTO,
    NodeKind,
    ParameterDTO,
    PriorAssignmentDTO,
    SimulationPayloadDTO,
    SolverConfigDTO,
    TimeWindowDTO,
    VehicleDTO,
)
from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import RouteAssignment, RoutingSolution, SolutionMetrics


def build_payload(
    *,
    simulation_id: str = "sim-1",
    nodes: Optional[Tuple[NodeDTO, ...]] = None,
    vehicles: Optional[Tuple[VehicleDTO, ...]] = None,
    locked_arcs: Optional[Tuple[LockedArcDTO, ...]] = None,
    prior_assignments: Optional[Tuple[PriorAssignmentDTO, ...]] = None,
    parameters: Optional[Tuple[ParameterDTO, ...]] = None,
    max_iterations: int = 10,
    time_limit: float = 30.0,
    random_seed: int = 7,
) -> SimulationPayloadDTO:
    """Build a valid simulation payload fixture."""
    if nodes is None:
        nodes = (
            NodeDTO(
                id=0,
                x=0.0,
                y=0.0,
                demand=0.0,
                time_window=TimeWindowDTO(earliest=0.0, latest=200.0),
                service_time=0.0,
                node_kind=NodeKind.DEPOT,
                deferral_penalty=1000.0,
                is_mandatory=False,
            ),
            NodeDTO(
                id=1,
                x=3.0,
                y=4.0,
                demand=10.0,
                time_window=TimeWindowDTO(earliest=0.0, latest=100.0),
                service_time=1.0,
                node_kind=NodeKind.CUSTOMER,
                deferral_penalty=1000.0,
                is_mandatory=True,
            ),
            NodeDTO(
                id=2,
                x=6.0,
                y=8.0,
                demand=20.0,
                time_window=TimeWindowDTO(earliest=0.0, latest=150.0),
                service_time=1.0,
                node_kind=NodeKind.CUSTOMER,
                deferral_penalty=1000.0,
                is_mandatory=True,
            ),
        )
    if vehicles is None:
        vehicles = (
            VehicleDTO(
                id=1,
                capacity=50.0,
                depot_id=0,
                max_route_duration=200.0,
                resource_min=0.0,
                resource_max=1000.0,
                time_cost_rate=0.0,
                time_proportional_resource_rate=0.0,
            ),
        )
    if locked_arcs is None:
        locked_arcs = ()
    if prior_assignments is None:
        prior_assignments = ()
    if parameters is None:
        parameters = ()
    return SimulationPayloadDTO(
        contract_version="1",
        simulation_id=simulation_id,
        nodes=nodes,
        vehicles=vehicles,
        locked_arcs=locked_arcs,
        time_horizon=200.0,
        reassignment_weight=0.0,
        prior_assignments=prior_assignments,
        solver_config=SolverConfigDTO(
            max_iterations=max_iterations,
            time_limit=time_limit,
            random_seed=random_seed,
            mip_rel_gap=1e-4,
            algorithm_params=parameters,
        ),
    )


def build_domain_instance() -> RoutingInstance:
    """Build a small feasible domain instance."""
    return RoutingInstance(
        instance_id="sim-1",
        nodes={
            0: Node(
                id=0,
                x=0.0,
                y=0.0,
                demand=0.0,
                time_window=(0.0, 200.0),
                service_time=0.0,
                node_type=NodeType.DEPOT,
                is_mandatory=False,
            ),
            1: Node(
                id=1,
                x=3.0,
                y=4.0,
                demand=10.0,
                time_window=(0.0, 100.0),
                service_time=1.0,
                node_type=NodeType.CUSTOMER,
                is_mandatory=True,
            ),
        },
        vehicles={
            1: Vehicle(
                id=1,
                capacity=50.0,
                depot_id=0,
                max_route_duration=200.0,
                resource_min=0.0,
                resource_max=1000.0,
            )
        },
        time_horizon=200.0,
    )


def build_domain_solution(
    *,
    feasible: bool = True,
    instance_id: str = "sim-1",
    routes: Optional[List[RouteAssignment]] = None,
    deferred_customers: Optional[List[int]] = None,
) -> RoutingSolution:
    """Build a domain routing solution fixture."""
    if routes is None:
        routes = [
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 5.0, 10.0],
                departure_times=[0.0, 6.0, 10.0],
            )
        ]
    return RoutingSolution(
        instance_id=instance_id,
        routes=routes,
        metrics=SolutionMetrics(
            total_distance=10.0,
            total_travel_time=10.0,
            total_wait_time=0.0,
            is_feasible=feasible,
            computation_time=0.125,
            objective_value=12.0,
            deferred_count=len(deferred_customers or []),
        ),
        solver_name="TestSolver",
        deferred_customers=list(deferred_customers or []),
        algorithm_stats={"iterations": 3, "termination": "max_iterations"},
    )


@pytest.fixture
def payload_factory() -> Callable[..., SimulationPayloadDTO]:
    """Return the payload builder for tests."""
    return build_payload


@pytest.fixture
def domain_instance() -> RoutingInstance:
    """Return a small feasible domain instance."""
    return build_domain_instance()


@pytest.fixture
def domain_solution_factory() -> Callable[..., RoutingSolution]:
    """Return the solution builder for tests."""
    return build_domain_solution
