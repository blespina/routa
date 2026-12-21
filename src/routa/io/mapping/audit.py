"""Audit record mapping from reproducible inputs and runtime observations."""

from pydantic import ValidationError

from routa.io.canonical import canonical_digest
from routa.io.contracts.audit import (
    AuditRecordDTO,
    ReproducibleAuditDTO,
    RuntimeObservationDTO,
    SolverIdentityDTO,
)
from routa.io.contracts.snapshot import SimulationPayloadDTO
from routa.io.mapping.errors import MappingError
from routa.schemas.solution import RoutingSolution


def audit_record_to_dto(
    payload: SimulationPayloadDTO,
    solution: RoutingSolution,
    runtime: RuntimeObservationDTO,
) -> AuditRecordDTO:
    """Map solve inputs, solution identity, and runtime observations to audit.

    Parameters
    ----------
    payload : SimulationPayloadDTO
        Transport simulation payload that produced the solve.
    solution : RoutingSolution
        Evaluated domain solution.
    runtime : RuntimeObservationDTO
        Runtime observations separated from reproducible identity.

    Returns
    -------
    AuditRecordDTO
        Audit record with reproducible and runtime groups.

    Raises
    ------
    MappingError
        If the solution identity does not match the payload or cannot be
        represented faithfully.
    """
    if solution.instance_id != payload.simulation_id:
        raise MappingError(
            "solution instance identity does not match payload simulation identity"
        )
    try:
        reproducible = ReproducibleAuditDTO(
            contract_version=payload.contract_version,
            simulation_id=payload.simulation_id,
            input_digest=canonical_digest(payload),
            solver=SolverIdentityDTO(
                name=solution.solver_name,
                config_digest=canonical_digest(payload.solver_config),
            ),
            seed=payload.solver_config.random_seed,
        )
        return AuditRecordDTO(reproducible=reproducible, runtime=runtime)
    except (ValidationError, TypeError, ValueError) as exc:
        raise MappingError(
            "solve identity cannot be mapped faithfully to an audit record"
        ) from exc


def reproducible_audit_digest(record: AuditRecordDTO) -> str:
    """Compute the reproducible identity digest of an audit record.

    Parameters
    ----------
    record : AuditRecordDTO
        Audit record whose reproducible group is digested.

    Returns
    -------
    str
        SHA-256 canonical digest independent of runtime observations.
    """
    return canonical_digest(record.reproducible)
