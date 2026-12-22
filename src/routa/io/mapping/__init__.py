"""Explicit mappers between transport DTOs and domain objects."""

from routa.io.mapping.audit import (
    audit_record_to_dto,
    reproducible_audit_digest,
)
from routa.io.mapping.errors import (
    MappingError,
    public_error,
    public_error_from_domain_error,
    public_error_from_infeasible_solve,
    public_error_from_mapping_failure,
    public_error_from_validation_error,
)
from routa.io.mapping.plan import plan_to_domain, plan_to_dto
from routa.io.mapping.snapshot import (
    DomainSimulation,
    SimulationMetadata,
    payload_to_domain,
)
from routa.io.mapping.step import (
    StepExecution,
    solve_snapshot,
    solve_snapshot_detailed,
    step_result_from_domain_error,
    step_result_from_internal_error,
    step_result_from_solution,
    step_result_from_validation_error,
)

__all__ = [
    "DomainSimulation",
    "MappingError",
    "SimulationMetadata",
    "StepExecution",
    "audit_record_to_dto",
    "payload_to_domain",
    "plan_to_domain",
    "plan_to_dto",
    "public_error",
    "public_error_from_domain_error",
    "public_error_from_infeasible_solve",
    "public_error_from_mapping_failure",
    "public_error_from_validation_error",
    "reproducible_audit_digest",
    "solve_snapshot",
    "solve_snapshot_detailed",
    "step_result_from_domain_error",
    "step_result_from_internal_error",
    "step_result_from_solution",
    "step_result_from_validation_error",
]
