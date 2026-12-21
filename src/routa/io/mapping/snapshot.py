"""Snapshot payload-to-domain translation."""

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from routa.io.canonical import canonical_digest
from routa.io.contracts.enums import NodeKind
from routa.io.contracts.snapshot import (
    ParameterValue,
    SimulationPayloadDTO,
)
from routa.schemas.instance import (
    InstanceValidationError,
    InstanceViolation,
    Node,
    NodeType,
    RoutingInstance,
    Vehicle,
    validate_instance_relations,
)
from routa.schemas.solution import SolverConfig

_NODE_KIND_TO_DOMAIN = {
    NodeKind.DEPOT: NodeType.DEPOT,
    NodeKind.CUSTOMER: NodeType.CUSTOMER,
    NodeKind.STATION: NodeType.STATION,
}


@dataclass(frozen=True)
class SimulationMetadata:
    """Reproducible metadata extracted from a transport payload.

    Attributes
    ----------
    simulation_id : str
        Stable simulation identifier.
    contract_version : str
        Transport contract version.
    input_digest : str
        Canonical digest of the full payload.
    solver_config_digest : str
        Canonical digest of the solver configuration.
    """

    simulation_id: str
    contract_version: str
    input_digest: str
    solver_config_digest: str


@dataclass(frozen=True)
class DomainSimulation:
    """Domain solver inputs mapped from one transport payload.

    Attributes
    ----------
    instance : RoutingInstance
        Existing domain routing instance.
    config : SolverConfig
        Existing domain solver configuration.
    metadata : SimulationMetadata
        Metadata required by callers for plan and audit identity.
    """

    instance: RoutingInstance
    config: SolverConfig
    metadata: SimulationMetadata


def _parameter_value_to_domain(value: ParameterValue) -> Any:
    """Convert an immutable parameter value into a domain Python value.

    Parameters
    ----------
    value : ParameterValue
        Immutable transport parameter value.

    Returns
    -------
    Any
        Domain value with arrays converted to mutable lists.
    """
    if isinstance(value, tuple):
        return [_parameter_value_to_domain(item) for item in value]
    return value


def payload_to_domain(payload: SimulationPayloadDTO) -> DomainSimulation:
    """Validate relational invariants and map a payload to domain inputs.

    Duplicate entity identifiers are rejected while rebuilding entity
    dictionaries. Relational checks such as depot, lock, and prior assignment
    references are delegated to the domain validator rather than duplicated
    here.

    Parameters
    ----------
    payload : SimulationPayloadDTO
        Validated transport simulation payload.

    Returns
    -------
    DomainSimulation
        Domain routing instance, solver configuration, and metadata.

    Raises
    ------
    InstanceValidationError
        If duplicate IDs or relational instance constraints fail.
    """
    seen_node_ids = set()
    for node_dto in payload.nodes:
        if node_dto.id in seen_node_ids:
            raise InstanceValidationError(
                InstanceViolation.DUPLICATE_NODE_ID,
                f"duplicate node id {node_dto.id}",
            )
        seen_node_ids.add(node_dto.id)

    seen_vehicle_ids = set()
    for vehicle_dto in payload.vehicles:
        if vehicle_dto.id in seen_vehicle_ids:
            raise InstanceValidationError(
                InstanceViolation.DUPLICATE_VEHICLE_ID,
                f"duplicate vehicle id {vehicle_dto.id}",
            )
        seen_vehicle_ids.add(vehicle_dto.id)

    seen_prior_stops = set()
    for prior_dto in payload.prior_assignments:
        if prior_dto.stop_id in seen_prior_stops:
            raise InstanceValidationError(
                InstanceViolation.DUPLICATE_PRIOR_ASSIGNMENT,
                f"duplicate prior assignment for stop {prior_dto.stop_id}",
            )
        seen_prior_stops.add(prior_dto.stop_id)

    nodes: Dict[int, Node] = {}
    for node_dto in sorted(payload.nodes, key=lambda item: item.id):
        nodes[node_dto.id] = Node(
            id=node_dto.id,
            x=node_dto.x,
            y=node_dto.y,
            demand=node_dto.demand,
            time_window=(
                node_dto.time_window.earliest,
                node_dto.time_window.latest,
            ),
            service_time=node_dto.service_time,
            node_type=_NODE_KIND_TO_DOMAIN[node_dto.node_kind],
            deferral_penalty=node_dto.deferral_penalty,
            is_mandatory=node_dto.is_mandatory,
        )

    vehicles: Dict[int, Vehicle] = {}
    for vehicle_dto in sorted(payload.vehicles, key=lambda item: item.id):
        vehicles[vehicle_dto.id] = Vehicle(
            id=vehicle_dto.id,
            capacity=vehicle_dto.capacity,
            depot_id=vehicle_dto.depot_id,
            max_route_duration=vehicle_dto.max_route_duration,
            resource_min=vehicle_dto.resource_min,
            resource_max=vehicle_dto.resource_max,
            time_cost_rate=vehicle_dto.time_cost_rate,
            time_proportional_resource_rate=(
                vehicle_dto.time_proportional_resource_rate
            ),
        )

    locked_arcs: List[Tuple[int, int]] = [
        (arc_dto.from_node_id, arc_dto.to_node_id)
        for arc_dto in sorted(
            payload.locked_arcs,
            key=lambda item: (item.from_node_id, item.to_node_id),
        )
    ]

    prior_assignments = {
        prior_dto.stop_id: prior_dto.vehicle_id
        for prior_dto in sorted(
            payload.prior_assignments, key=lambda item: item.stop_id
        )
    }

    instance = RoutingInstance(
        instance_id=payload.simulation_id,
        nodes=nodes,
        vehicles=vehicles,
        locked_arcs=locked_arcs,
        time_horizon=payload.time_horizon,
        reassignment_weight=payload.reassignment_weight,
        prior_assignments=prior_assignments,
    )
    validate_instance_relations(instance)

    config = SolverConfig(
        max_iterations=payload.solver_config.max_iterations,
        time_limit=payload.solver_config.time_limit,
        random_seed=payload.solver_config.random_seed,
        mip_rel_gap=payload.solver_config.mip_rel_gap,
        algorithm_params={
            parameter.name: _parameter_value_to_domain(parameter.value)
            for parameter in sorted(
                payload.solver_config.algorithm_params,
                key=lambda item: item.name,
            )
        },
    )

    metadata = SimulationMetadata(
        simulation_id=payload.simulation_id,
        contract_version=payload.contract_version,
        input_digest=canonical_digest(payload),
        solver_config_digest=canonical_digest(payload.solver_config),
    )
    return DomainSimulation(instance=instance, config=config, metadata=metadata)
