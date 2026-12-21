"""Internal mapping failures and public error translation."""

from typing import Dict

from pydantic import ValidationError

from routa.io.contracts.errors import (
    ErrorCategory,
    ErrorCode,
    PublicErrorDTO,
    error_category_for_code,
)
from routa.schemas.instance import InstanceValidationError, InstanceViolation


class MappingError(RuntimeError):
    """Internal error raised when a domain value cannot be mapped faithfully."""


_PUBLIC_MESSAGES: Dict[ErrorCode, str] = {
    ErrorCode.MALFORMED_JSON: "The message is not valid JSON.",
    ErrorCode.SCHEMA_VIOLATION: "The message failed structural validation.",
    ErrorCode.UNSUPPORTED_CONTRACT_VERSION: "Unsupported contract version.",
    ErrorCode.DUPLICATE_NODE_ID: "Duplicate node identifier.",
    ErrorCode.DUPLICATE_VEHICLE_ID: "Duplicate vehicle identifier.",
    ErrorCode.DUPLICATE_PRIOR_ASSIGNMENT: "Duplicate prior assignment record.",
    ErrorCode.NODE_ID_MISMATCH: "Node key does not match node identifier.",
    ErrorCode.VEHICLE_ID_MISMATCH: (
        "Vehicle key does not match vehicle identifier."
    ),
    ErrorCode.UNKNOWN_DEPOT: "Vehicle references an unknown depot.",
    ErrorCode.DEPOT_NOT_DEPOT: "Vehicle depot reference is not a depot node.",
    ErrorCode.INVALID_LOCK_ENDPOINT: "Locked arc has an invalid endpoint.",
    ErrorCode.LOCK_SELF_LOOP: "Locked arc cannot be a self-loop.",
    ErrorCode.LOCK_CONFLICT: "Locked arcs contain a conflicting branch.",
    ErrorCode.DANGLING_PRIOR_ASSIGNMENT: (
        "Prior assignment references an unknown stop."
    ),
    ErrorCode.UNKNOWN_PRIOR_VEHICLE: (
        "Prior assignment references an unknown vehicle."
    ),
    ErrorCode.INFEASIBLE_SOLVE: "The solver did not produce a feasible plan.",
    ErrorCode.MAPPING_FAILURE: "An internal mapping error occurred.",
    ErrorCode.INTERNAL_ERROR: "An internal error occurred.",
}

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


def public_error(code: ErrorCode) -> PublicErrorDTO:
    """Build a stable public error payload from a code.

    Parameters
    ----------
    code : ErrorCode
        Stable public error code.

    Returns
    -------
    PublicErrorDTO
        Error payload with derived category and static public message.
    """
    return PublicErrorDTO(
        category=error_category_for_code(code),
        code=code,
        message=_PUBLIC_MESSAGES[code],
    )


def public_error_from_validation_error(exc: ValidationError) -> PublicErrorDTO:
    """Translate a Pydantic validation error into a safe public error.

    Parameters
    ----------
    exc : ValidationError
        Structural validation failure to translate.

    Returns
    -------
    PublicErrorDTO
        Public error without raw validation excerpts or input values.
    """
    details = exc.errors()
    if any(detail.get("type") == "json_invalid" for detail in details):
        return public_error(ErrorCode.MALFORMED_JSON)
    for detail in details:
        location = detail.get("loc") or ()
        if (
            location
            and location[0] == "contract_version"
            and detail.get("type") != "missing"
        ):
            return public_error(ErrorCode.UNSUPPORTED_CONTRACT_VERSION)
    return public_error(ErrorCode.SCHEMA_VIOLATION)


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


def public_error_from_infeasible_solve() -> PublicErrorDTO:
    """Return the safe public error for an infeasible solve.

    Returns
    -------
    PublicErrorDTO
        Infeasible solve payload.
    """
    return public_error(ErrorCode.INFEASIBLE_SOLVE)


__all__ = [
    "ErrorCategory",
    "MappingError",
    "public_error",
    "public_error_from_domain_error",
    "public_error_from_infeasible_solve",
    "public_error_from_mapping_failure",
    "public_error_from_validation_error",
]
