"""Simulation step result contracts."""

from __future__ import annotations

from typing import Optional

from pydantic import model_validator

from routa.io.contracts.base import ContractModel, ContractVersion
from routa.io.contracts.enums import StepOutcome
from routa.io.contracts.errors import ErrorCategory, PublicErrorDTO
from routa.io.contracts.plan import SchedulePlanDTO


class StepResultDTO(ContractModel):
    """Discriminated outcome of one simulation snapshot step.

    Parameters
    ----------
    contract_version : ContractVersion
        Transport contract version.
    outcome : StepOutcome
        Explicit outcome category distinguishing malformed input, domain
        rejection, infeasible solve, valid plan, and internal errors.
    plan : SchedulePlanDTO | None
        Schedule plan when one was produced; explicit ``null`` otherwise.
    error : PublicErrorDTO | None
        Public error when the step did not produce a valid plan; explicit
        ``null`` otherwise.
    """

    contract_version: ContractVersion
    outcome: StepOutcome
    plan: Optional[SchedulePlanDTO]
    error: Optional[PublicErrorDTO]

    @model_validator(mode="after")
    def _validate_outcome_payload(self) -> "StepResultDTO":
        """Validate outcome-specific presence of plan and error payloads."""
        if self.outcome is StepOutcome.VALID_PLAN:
            if self.plan is None or self.error is not None:
                raise ValueError("valid_plan requires a plan and no error")
        elif self.outcome is StepOutcome.INFEASIBLE:
            if self.plan is None or self.error is None:
                raise ValueError("infeasible requires a plan and a public error")
            if self.error.category is not ErrorCategory.INFEASIBLE_SOLVE:
                raise ValueError("infeasible requires an infeasible_solve error")
        elif self.outcome is StepOutcome.MALFORMED_INPUT:
            if self.plan is not None or self.error is None:
                raise ValueError("malformed_input requires an error and no plan")
            if self.error.category is not ErrorCategory.MALFORMED_MESSAGE:
                raise ValueError("malformed_input requires a malformed error")
        elif self.outcome is StepOutcome.DOMAIN_REJECTED:
            if self.plan is not None or self.error is None:
                raise ValueError("domain_rejected requires an error and no plan")
            if self.error.category is not ErrorCategory.DOMAIN_REJECTION:
                raise ValueError("domain_rejected requires a domain error")
        elif self.outcome is StepOutcome.INTERNAL_ERROR:
            if self.plan is not None or self.error is None:
                raise ValueError("internal_error requires an error and no plan")
            if self.error.category is not ErrorCategory.INTERNAL_ERROR:
                raise ValueError("internal_error requires an internal error")
        return self
