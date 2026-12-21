"""Schedule plan transport contracts and plan identity."""

from __future__ import annotations

from typing import Any, Sequence, Tuple

from pydantic import model_validator

from routa.io.canonical import canonical_digest
from routa.io.contracts.base import (
    ContractModel,
    ContractVersion,
    NonEmptyStr,
    NonNegativeFiniteFloat,
    Sha256Digest,
)


class RouteDTO(ContractModel):
    """One vehicle's ordered route and aligned timing arrays.

    Parameters
    ----------
    vehicle_id : int
        Vehicle identifier.
    stops : tuple[int, ...]
        Ordered node identifiers visited, including depot endpoints.
    arrival_times : tuple[float, ...]
        Arrival times in seconds aligned by position with ``stops``.
    departure_times : tuple[float, ...]
        Departure times in seconds aligned by position with ``stops``.
    """

    vehicle_id: int
    stops: Tuple[int, ...]
    arrival_times: Tuple[NonNegativeFiniteFloat, ...]
    departure_times: Tuple[NonNegativeFiniteFloat, ...]

    @model_validator(mode="after")
    def _validate_aligned_arrays(self) -> "RouteDTO":
        """Ensure stops and both timing arrays have equal lengths."""
        if not (
            len(self.stops)
            == len(self.arrival_times)
            == len(self.departure_times)
        ):
            raise ValueError(
                "stops, arrival_times, and departure_times must have equal lengths"
            )
        return self


def compute_plan_id(
    simulation_id: str,
    routes: Sequence[RouteDTO],
    deferred_customers: Sequence[int],
) -> str:
    """Compute the content-addressed identity of a schedule plan.

    Parameters
    ----------
    simulation_id : str
        Simulation identifier owning the plan.
    routes : Sequence[RouteDTO]
        Route assignments; unordered at the plan level.
    deferred_customers : Sequence[int]
        Deferred customer identifiers; unordered at the plan level.

    Returns
    -------
    str
        SHA-256 digest over canonical plan content, excluding observations and
        diagnostics.
    """
    ordered_routes = sorted(routes, key=lambda route: route.vehicle_id)
    ordered_deferred = sorted(deferred_customers)
    return canonical_digest(
        {
            "simulation_id": simulation_id,
            "routes": [route.canonical_dict() for route in ordered_routes],
            "deferred_customers": ordered_deferred,
        }
    )


class SchedulePlanDTO(ContractModel):
    """Versioned external schedule plan without solver diagnostics.

    Parameters
    ----------
    contract_version : ContractVersion
        Transport contract version.
    simulation_id : str
        Simulation identifier owning the plan.
    plan_id : str
        Content-addressed plan identity.
    routes : tuple[RouteDTO, ...]
        Unordered vehicle route assignments.
    deferred_customers : tuple[int, ...]
        Unordered deferred customer identifiers.
    """

    contract_version: ContractVersion
    simulation_id: NonEmptyStr
    plan_id: Sha256Digest
    routes: Tuple[RouteDTO, ...]
    deferred_customers: Tuple[int, ...]

    @model_validator(mode="after")
    def _validate_plan_content(self) -> "SchedulePlanDTO":
        """Validate uniqueness and plan identity over plan content."""
        vehicle_ids = [route.vehicle_id for route in self.routes]
        if len(vehicle_ids) != len(set(vehicle_ids)):
            raise ValueError("routes must not contain duplicate vehicle IDs")
        if len(self.deferred_customers) != len(set(self.deferred_customers)):
            raise ValueError("deferred_customers must not contain duplicates")
        expected = compute_plan_id(
            self.simulation_id, self.routes, self.deferred_customers
        )
        if self.plan_id != expected:
            raise ValueError("plan_id does not match canonical plan content")
        return self

    def canonical_dict(self) -> dict[str, Any]:
        """Return plan fields with unordered collections canonically ordered.

        Returns
        -------
        dict[str, Any]
            Canonical primitive mapping. Route stop and time arrays retain
            their semantic order.
        """
        data = super().canonical_dict()
        data["routes"] = sorted(
            data["routes"], key=lambda item: item["vehicle_id"]
        )
        data["deferred_customers"] = sorted(data["deferred_customers"])
        return data
