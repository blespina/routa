"""Audit record contracts separating reproducible and runtime data."""

from __future__ import annotations

from typing import Any, Tuple, Union

from pydantic import model_validator

from routa.io.contracts.base import (
    ContractModel,
    ContractVersion,
    NonEmptyStr,
    NonNegativeFiniteFloat,
    Sha256Digest,
)

RuntimeStatisticValue = Union[bool, int, float, str]


class SolverIdentityDTO(ContractModel):
    """Reproducible solver identity and configuration digest.

    Parameters
    ----------
    name : str
        Solver implementation name.
    config_digest : str
        Canonical digest of the solver configuration.
    """

    name: NonEmptyStr
    config_digest: Sha256Digest


class ReproducibleAuditDTO(ContractModel):
    """Inputs and identities that determine a solve.

    Parameters
    ----------
    contract_version : ContractVersion
        Contract version used for the solve.
    simulation_id : str
        Simulation identifier.
    input_digest : str
        Canonical digest of the full simulation payload.
    solver : SolverIdentityDTO
        Solver and configuration identity.
    seed : int
        Deterministic random seed used by the solve.
    """

    contract_version: ContractVersion
    simulation_id: NonEmptyStr
    input_digest: Sha256Digest
    solver: SolverIdentityDTO
    seed: int


class HostObservationDTO(ContractModel):
    """Host information captured as a runtime observation.

    Parameters
    ----------
    hostname : str
        Host identifier.
    platform : str
        Operating-system or platform description.
    python_version : str
        Python runtime version.
    """

    hostname: NonEmptyStr
    platform: NonEmptyStr
    python_version: NonEmptyStr


class RuntimeStatisticDTO(ContractModel):
    """Typed execution statistic recorded at runtime.

    Parameters
    ----------
    name : str
        Statistic name.
    value : RuntimeStatisticValue
        Scalar observation value.
    """

    name: NonEmptyStr
    value: RuntimeStatisticValue


class RuntimeObservationDTO(ContractModel):
    """Runtime observations that must not affect plan or audit identity.

    Parameters
    ----------
    wall_clock_seconds : float
        Non-negative wall-clock duration in seconds.
    host : HostObservationDTO
        Execution host information.
    statistics : tuple[RuntimeStatisticDTO, ...]
        Unordered named execution observations.
    """

    wall_clock_seconds: NonNegativeFiniteFloat
    host: HostObservationDTO
    statistics: Tuple[RuntimeStatisticDTO, ...]

    @model_validator(mode="after")
    def _validate_unique_statistics(self) -> "RuntimeObservationDTO":
        """Reject duplicate runtime statistic names."""
        names = [statistic.name for statistic in self.statistics]
        if len(names) != len(set(names)):
            raise ValueError("runtime statistic names must be unique")
        return self

    def canonical_dict(self) -> dict[str, Any]:
        """Return runtime fields with statistics sorted by name.

        Returns
        -------
        dict[str, Any]
            Canonical primitive mapping.
        """
        data = super().canonical_dict()
        data["statistics"] = sorted(
            data["statistics"], key=lambda item: item["name"]
        )
        return data


class AuditRecordDTO(ContractModel):
    """Audit record with separate reproducible and runtime groups.

    Parameters
    ----------
    reproducible : ReproducibleAuditDTO
        Inputs and identities that determine the solve and plan.
    runtime : RuntimeObservationDTO
        Observations that may change between runs without changing identity.
    """

    reproducible: ReproducibleAuditDTO
    runtime: RuntimeObservationDTO
