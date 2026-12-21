"""Step result mapping and snapshot execution helper."""

from pydantic import ValidationError

from routa.io.contracts.base import CURRENT_CONTRACT_VERSION
from routa.io.contracts.enums import StepOutcome
from routa.io.contracts.errors import ErrorCode
from routa.io.contracts.results import StepResultDTO
from routa.io.contracts.snapshot import SimulationPayloadDTO
from routa.io.mapping.errors import (
    public_error,
    public_error_from_domain_error,
    public_error_from_infeasible_solve,
    public_error_from_validation_error,
)
from routa.io.mapping.plan import plan_to_dto
from routa.io.mapping.snapshot import payload_to_domain
from routa.schemas.instance import InstanceValidationError
from routa.schemas.solution import RoutingSolution
from routa.solvers.base import BaseSolver


def step_result_from_solution(solution: RoutingSolution) -> StepResultDTO:
    """Map an evaluated domain solution to a public step result.

    Parameters
    ----------
    solution : RoutingSolution
        Evaluated domain routing solution.

    Returns
    -------
    StepResultDTO
        Valid-plan or infeasible outcome carrying the mapped schedule plan.

    Raises
    ------
    MappingError
        If the solution cannot be represented faithfully.
    """
    plan = plan_to_dto(solution)
    if solution.metrics.is_feasible:
        return StepResultDTO(
            contract_version=CURRENT_CONTRACT_VERSION,
            outcome=StepOutcome.VALID_PLAN,
            plan=plan,
            error=None,
        )
    return StepResultDTO(
        contract_version=CURRENT_CONTRACT_VERSION,
        outcome=StepOutcome.INFEASIBLE,
        plan=plan,
        error=public_error_from_infeasible_solve(),
    )


def step_result_from_validation_error(exc: ValidationError) -> StepResultDTO:
    """Map structural validation failure to a malformed-input step result.

    Parameters
    ----------
    exc : ValidationError
        Pydantic validation failure.

    Returns
    -------
    StepResultDTO
        Malformed-input outcome with a safe public error.
    """
    return StepResultDTO(
        contract_version=CURRENT_CONTRACT_VERSION,
        outcome=StepOutcome.MALFORMED_INPUT,
        plan=None,
        error=public_error_from_validation_error(exc),
    )


def step_result_from_domain_error(exc: InstanceValidationError) -> StepResultDTO:
    """Map domain relational rejection to a domain-rejected step result.

    Parameters
    ----------
    exc : InstanceValidationError
        Domain relational validation failure.

    Returns
    -------
    StepResultDTO
        Domain-rejected outcome with a safe public error.
    """
    return StepResultDTO(
        contract_version=CURRENT_CONTRACT_VERSION,
        outcome=StepOutcome.DOMAIN_REJECTED,
        plan=None,
        error=public_error_from_domain_error(exc),
    )


def step_result_from_internal_error() -> StepResultDTO:
    """Map an internal mapping failure to an internal-error step result.

    Returns
    -------
    StepResultDTO
        Internal-error outcome with a safe public error.
    """
    return StepResultDTO(
        contract_version=CURRENT_CONTRACT_VERSION,
        outcome=StepOutcome.INTERNAL_ERROR,
        plan=None,
        error=public_error(ErrorCode.INTERNAL_ERROR),
    )


def solve_snapshot(
    payload: SimulationPayloadDTO,
    solver: BaseSolver,
) -> StepResultDTO:
    """Map a snapshot payload, solve it, and return a public step result.

    Parameters
    ----------
    payload : SimulationPayloadDTO
        Validated transport simulation payload.
    solver : BaseSolver
        Solver implementing the existing domain interface.

    Returns
    -------
    StepResultDTO
        Distinguishable public outcome without exposing domain objects.
    """
    try:
        mapped = payload_to_domain(payload)
    except InstanceValidationError as exc:
        return step_result_from_domain_error(exc)
    except Exception:
        return step_result_from_internal_error()

    try:
        solution = solver.solve(mapped.instance, mapped.config)
        return step_result_from_solution(solution)
    except Exception:
        return step_result_from_internal_error()
