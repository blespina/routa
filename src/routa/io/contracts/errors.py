"""Public error categories, stable codes, and error payloads."""

from enum import Enum
from typing import Dict

from pydantic import ValidationError, model_validator

from routa.io.contracts.base import ContractModel, NonEmptyStr


class ErrorCategory(str, Enum):
    """Stable public error category values."""

    MALFORMED_MESSAGE = "malformed_message"
    DOMAIN_REJECTION = "domain_rejection"
    INFEASIBLE_SOLVE = "infeasible_solve"
    INTERNAL_ERROR = "internal_error"


class ErrorCode(str, Enum):
    """Stable public error codes independent of human-readable messages."""

    MALFORMED_JSON = "malformed_json"
    SCHEMA_VIOLATION = "schema_violation"
    UNSUPPORTED_CONTRACT_VERSION = "unsupported_contract_version"
    DUPLICATE_NODE_ID = "duplicate_node_id"
    DUPLICATE_VEHICLE_ID = "duplicate_vehicle_id"
    DUPLICATE_PRIOR_ASSIGNMENT = "duplicate_prior_assignment"
    NODE_ID_MISMATCH = "node_id_mismatch"
    VEHICLE_ID_MISMATCH = "vehicle_id_mismatch"
    UNKNOWN_DEPOT = "unknown_depot"
    DEPOT_NOT_DEPOT = "depot_not_depot"
    INVALID_LOCK_ENDPOINT = "invalid_lock_endpoint"
    LOCK_SELF_LOOP = "lock_self_loop"
    LOCK_CONFLICT = "lock_conflict"
    DANGLING_PRIOR_ASSIGNMENT = "dangling_prior_assignment"
    UNKNOWN_PRIOR_VEHICLE = "unknown_prior_vehicle"
    INFEASIBLE_SOLVE = "infeasible_solve"
    MAPPING_FAILURE = "mapping_failure"
    INTERNAL_ERROR = "internal_error"


_CODE_CATEGORIES: Dict[ErrorCode, ErrorCategory] = {
    ErrorCode.MALFORMED_JSON: ErrorCategory.MALFORMED_MESSAGE,
    ErrorCode.SCHEMA_VIOLATION: ErrorCategory.MALFORMED_MESSAGE,
    ErrorCode.UNSUPPORTED_CONTRACT_VERSION: ErrorCategory.MALFORMED_MESSAGE,
    ErrorCode.DUPLICATE_NODE_ID: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.DUPLICATE_VEHICLE_ID: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.DUPLICATE_PRIOR_ASSIGNMENT: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.NODE_ID_MISMATCH: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.VEHICLE_ID_MISMATCH: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.UNKNOWN_DEPOT: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.DEPOT_NOT_DEPOT: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.INVALID_LOCK_ENDPOINT: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.LOCK_SELF_LOOP: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.LOCK_CONFLICT: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.DANGLING_PRIOR_ASSIGNMENT: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.UNKNOWN_PRIOR_VEHICLE: ErrorCategory.DOMAIN_REJECTION,
    ErrorCode.INFEASIBLE_SOLVE: ErrorCategory.INFEASIBLE_SOLVE,
    ErrorCode.MAPPING_FAILURE: ErrorCategory.INTERNAL_ERROR,
    ErrorCode.INTERNAL_ERROR: ErrorCategory.INTERNAL_ERROR,
}


def error_category_for_code(code: ErrorCode) -> ErrorCategory:
    """Return the stable public category for an error code.

    Parameters
    ----------
    code : ErrorCode
        Public error code.

    Returns
    -------
    ErrorCategory
        Category that owns the code.
    """
    return _CODE_CATEGORIES[code]


class PublicErrorDTO(ContractModel):
    """Stable public error payload without raw internal exception details.

    Parameters
    ----------
    category : ErrorCategory
        Coarse public failure category.
    code : ErrorCode
        Stable machine-readable code.
    message : str
        Human-readable public explanation; may change independently of codes.
    """

    category: ErrorCategory
    code: ErrorCode
    message: NonEmptyStr

    @model_validator(mode="after")
    def _validate_category(self) -> "PublicErrorDTO":
        """Ensure the category matches the stable code."""
        expected = error_category_for_code(self.code)
        if self.category is not expected:
            raise ValueError(
                f"error code {self.code.value!r} belongs to category "
                f"{expected.value!r}"
            )
        return self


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


def public_error_from_infeasible_solve() -> PublicErrorDTO:
    """Return the safe public error for an infeasible solve.

    Returns
    -------
    PublicErrorDTO
        Infeasible solve payload.
    """
    return public_error(ErrorCode.INFEASIBLE_SOLVE)
