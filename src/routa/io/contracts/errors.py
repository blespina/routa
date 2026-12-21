"""Public error categories, stable codes, and error payloads."""

from enum import Enum
from typing import Dict

from pydantic import model_validator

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
