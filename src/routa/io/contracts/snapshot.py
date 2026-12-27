"""Snapshot simulation payload contracts."""

from __future__ import annotations

import json
from typing import Any, Tuple, Union

from pydantic import model_validator
from typing_extensions import TypeAliasType

from routa.io.contracts.base import (
    ContractModel,
    ContractVersion,
    FiniteFloat,
    NonEmptyStr,
    NonNegativeFiniteFloat,
    NonNegativeInt,
)
from routa.io.contracts.enums import NodeKind

ParameterValue = TypeAliasType(
    "ParameterValue",
    Union[
        bool,
        int,
        float,
        str,
        None,
        Tuple["ParameterValue", ...],
    ],
)


class TimeWindowDTO(ContractModel):
    """Closed time window with second-based absolute times.

    Parameters
    ----------
    earliest : float
        Earliest permitted service start time in seconds.
    latest : float
        Latest permitted service start time in seconds.
    """

    earliest: NonNegativeFiniteFloat
    latest: NonNegativeFiniteFloat

    @model_validator(mode="after")
    def _validate_order(self) -> "TimeWindowDTO":
        """Ensure the time window bounds are ordered."""
        if self.earliest > self.latest:
            raise ValueError("time window earliest must be <= latest")
        return self


class NodeDTO(ContractModel):
    """External representation of a depot, customer, or station record.

    Parameters
    ----------
    id : int
        Stable integer node identifier.
    x : float
        Cartesian X coordinate.
    y : float
        Cartesian Y coordinate.
    demand : float
        Non-negative demand served at the node.
    time_window : TimeWindowDTO
        Service time window in seconds.
    service_time : float
        Service duration in seconds.
    node_kind : NodeKind
        Contract node kind.
    deferral_penalty : float
        Penalty for deferring this node.
    is_mandatory : bool
        Whether the node must be served.
    """

    id: int
    x: FiniteFloat
    y: FiniteFloat
    demand: NonNegativeFiniteFloat
    time_window: TimeWindowDTO
    service_time: NonNegativeFiniteFloat
    node_kind: NodeKind
    deferral_penalty: NonNegativeFiniteFloat
    is_mandatory: bool


class VehicleDTO(ContractModel):
    """External representation of a vehicle fleet record.

    Parameters
    ----------
    id : int
        Stable integer vehicle identifier.
    capacity : float
        Maximum payload capacity.
    depot_id : int
        Identifier of the vehicle's home depot node.
    max_route_duration : float
        Maximum route duration in seconds.
    resource_min : float
        Minimum permitted remaining resource level.
    resource_max : float
        Initial and maximum resource level.
    time_cost_rate : float
        Time-proportional operating cost rate.
    time_proportional_resource_rate : float
        Time-proportional resource consumption rate.
    """

    id: int
    capacity: NonNegativeFiniteFloat
    depot_id: int
    max_route_duration: NonNegativeFiniteFloat
    resource_min: NonNegativeFiniteFloat
    resource_max: NonNegativeFiniteFloat
    time_cost_rate: NonNegativeFiniteFloat
    time_proportional_resource_rate: NonNegativeFiniteFloat

    @model_validator(mode="after")
    def _validate_resource_bounds(self) -> "VehicleDTO":
        """Ensure resource bounds are ordered."""
        if self.resource_min > self.resource_max:
            raise ValueError("resource_min must be <= resource_max")
        return self


class LockedArcDTO(ContractModel):
    """Explicit directed locked arc record.

    Parameters
    ----------
    from_node_id : int
        Source node identifier.
    to_node_id : int
        Destination node identifier.
    """

    from_node_id: int
    to_node_id: int


class PriorAssignmentDTO(ContractModel):
    """Explicit stop-to-prior-vehicle assignment record.

    Parameters
    ----------
    stop_id : int
        Customer/stop node identifier.
    vehicle_id : int
        Previously assigned vehicle identifier.
    """

    stop_id: int
    vehicle_id: int


class ParameterDTO(ContractModel):
    """Typed solver parameter entry for transport.

    Parameters
    ----------
    name : str
        Parameter name.
    value : ParameterValue
        Immutable JSON-compatible parameter value. ``null`` represents a value
        the domain explicitly supports as unbounded, not an unknown value.
    """

    name: NonEmptyStr
    value: ParameterValue


class SolverConfigDTO(ContractModel):
    """Transport representation of solver configuration.

    Parameters
    ----------
    max_iterations : int
        Maximum solver iteration count.
    time_limit : float
        Solver wall-clock time limit in seconds.
    random_seed : int
        Deterministic random seed.
    mip_rel_gap : float
        Exact-solver relative MIP gap tolerance.
    algorithm_params : tuple[ParameterDTO, ...]
        Explicit solver parameter records.
    """

    max_iterations: NonNegativeInt
    time_limit: NonNegativeFiniteFloat
    random_seed: int
    mip_rel_gap: NonNegativeFiniteFloat
    algorithm_params: Tuple[ParameterDTO, ...]

    @model_validator(mode="after")
    def _validate_unique_parameters(self) -> "SolverConfigDTO":
        """Reject duplicate parameter names."""
        names = [parameter.name for parameter in self.algorithm_params]
        if len(names) != len(set(names)):
            raise ValueError("algorithm_params names must be unique")
        return self

    def canonical_dict(self) -> dict[str, Any]:
        """Return config fields with parameters ordered by name.

        Returns
        -------
        dict[str, Any]
            Canonical primitive mapping.
        """
        data = super().canonical_dict()
        data["algorithm_params"] = sorted(
            data["algorithm_params"], key=lambda item: item["name"]
        )
        return data


class SimulationPayloadDTO(ContractModel):
    """Versioned external snapshot simulation payload.

    Parameters
    ----------
    contract_version : ContractVersion
        Transport contract version.
    simulation_id : str
        Stable simulation identifier.
    nodes : tuple[NodeDTO, ...]
        Unordered node records with explicit IDs.
    vehicles : tuple[VehicleDTO, ...]
        Unordered vehicle records with explicit IDs.
    locked_arcs : tuple[LockedArcDTO, ...]
        Unordered locked arc records.
    time_horizon : float
        Planning time horizon in seconds.
    reassignment_weight : float
        Reassignment churn penalty weight.
    prior_assignments : tuple[PriorAssignmentDTO, ...]
        Unordered prior stop assignments.
    solver_config : SolverConfigDTO
        Solver configuration.
    """

    contract_version: ContractVersion
    simulation_id: NonEmptyStr
    nodes: Tuple[NodeDTO, ...]
    vehicles: Tuple[VehicleDTO, ...]
    locked_arcs: Tuple[LockedArcDTO, ...]
    time_horizon: NonNegativeFiniteFloat
    reassignment_weight: NonNegativeFiniteFloat
    prior_assignments: Tuple[PriorAssignmentDTO, ...]
    solver_config: SolverConfigDTO

    def canonical_dict(self) -> dict[str, Any]:
        """Return payload fields with unordered collections canonicalized.

        Returns
        -------
        dict[str, Any]
            Canonical primitive mapping with nodes/vehicles by ID, locked arcs
            sorted by endpoints, and prior assignments sorted by stop ID.
        """
        data = super().canonical_dict()
        data["nodes"] = sorted(
            data["nodes"],
            key=lambda item: (
                item["id"],
                json.dumps(item, sort_keys=True, separators=(",", ":")),
            ),
        )
        data["vehicles"] = sorted(
            data["vehicles"],
            key=lambda item: (
                item["id"],
                json.dumps(item, sort_keys=True, separators=(",", ":")),
            ),
        )
        data["locked_arcs"] = sorted(
            data["locked_arcs"],
            key=lambda item: (
                item["from_node_id"],
                item["to_node_id"],
            ),
        )
        data["prior_assignments"] = sorted(
            data["prior_assignments"],
            key=lambda item: item["stop_id"],
        )
        return data
