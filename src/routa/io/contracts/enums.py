"""Contract-owned enumerations for published transport semantics."""

from enum import Enum


class NodeKind(str, Enum):
    """External node kind values; independent of domain node enum types."""

    DEPOT = "depot"
    CUSTOMER = "customer"
    STATION = "station"


class StepOutcome(str, Enum):
    """Public outcome categories for a simulation step."""

    MALFORMED_INPUT = "malformed_input"
    DOMAIN_REJECTED = "domain_rejected"
    INFEASIBLE = "infeasible"
    VALID_PLAN = "valid_plan"
    INTERNAL_ERROR = "internal_error"
