"""Internal mapping failures and domain error translation."""

from typing import Dict

from routa.io.contracts.errors import (
    ErrorCategory,
    ErrorCode,
    PublicErrorDTO,
    public_error,
    public_error_from_infeasible_solve,
    public_error_from_validation_error,
)
from routa.schemas.instance import InstanceValidationError, InstanceViolation


class MappingError(RuntimeError):
    """Internal error raised when a domain value cannot be mapped faithfully."""


_VIOLATION_CODES: Dict[InstanceViolation, ErrorCode] = {
    InstanceViolation.DUPLICATE_NODE_ID: ErrorCode.DUPLICATE_NODE_ID,
    InstanceViolation.DUPLICATE_VEHICLE_ID: ErrorCode.DUPLICATE_VEHICLE_ID,
    InstanceViolation.DUPLICATE_PRIOR_ASSIGNMENT: (
        ErrorCode.DUPLICATE_PRIOR_ASSIGNMENT
    ),
    InstanceViolation.NODE_ID_MISMATCH: ErrorCode.NODE_ID_MISMATCH,
    InstanceViolation.VEHICLE_ID_MISMATCH: ErrorCode.VEHICLE_ID_MISMATCH,
    InstanceViolation.UNKNOWN_DEPOT: ErrorCode.UNKNOWN_DEPOT,
    InstanceViolation.DEPOT_NOT_DEPOT: ErrorCode.DEPOT_NOT_DEPOT,
    InstanceViolation.INVALID_LOCK_ENDPOINT: ErrorCode.INVALID_LOCK_ENDPOINT,
    InstanceViolation.LOCK_SELF_LOOP: ErrorCode.LOCK_SELF_LOOP,
    InstanceViolation.LOCK_CONFLICT: ErrorCode.LOCK_CONFLICT,
    InstanceViolation.DANGLING_PRIOR_ASSIGNMENT: (
        ErrorCode.DANGLING_PRIOR_ASSIGNMENT
    ),
    InstanceViolation.UNKNOWN_PRIOR_VEHICLE: ErrorCode.UNKNOWN_PRIOR_VEHICLE,
}


def public_error_from_domain_error(exc: InstanceValidationError) -> PublicErrorDTO:
    """Translate a domain relational validation error into a public error.

    Parameters
    ----------
    exc : InstanceValidationError
        Domain validation error carrying a machine-readable violation.

    Returns
    -------
    PublicErrorDTO
        Public error mapped from the violation category.

    Raises
    ------
    MappingError
        If the violation has no public error mapping.
    """
    code = _VIOLATION_CODES.get(exc.violation)
    if code is None:
        raise MappingError(
            f"unmapped instance violation: {exc.violation!r}"
        ) from exc
    return public_error(code)


def public_error_from_mapping_failure() -> PublicErrorDTO:
    """Return the safe public error for internal mapping failures.

    Returns
    -------
    PublicErrorDTO
        Internal error payload.
    """
    return public_error(ErrorCode.MAPPING_FAILURE)


__all__ = [
    "ErrorCategory",
    "MappingError",
    "public_error",
    "public_error_from_domain_error",
    "public_error_from_infeasible_solve",
    "public_error_from_mapping_failure",
    "public_error_from_validation_error",
]
