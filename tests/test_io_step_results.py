"""Tests for step outcomes and public error contracts."""

import json

import pytest
from pydantic import ValidationError

from routa.io.contracts import (
    ErrorCategory,
    ErrorCode,
    ParameterDTO,
    PublicErrorDTO,
    SimulationPayloadDTO,
    StepOutcome,
    StepResultDTO,
)
from routa.io.mapping import (
    payload_to_domain,
    plan_to_dto,
    public_error,
    public_error_from_domain_error,
)
from routa.runner.step import (
    solve_snapshot,
    step_result_from_internal_error,
    step_result_from_solution,
    step_result_from_validation_error,
)
from routa.schemas.instance import InstanceValidationError, InstanceViolation
from routa.schemas.solution import SolverConfig
from routa.solvers.alns_solver import ALNSSolver


def test_four_step_outcomes_are_distinguishable(
    payload_factory, domain_solution_factory
) -> None:
    """Malformed, rejected, infeasible, and valid outcomes never collapse."""
    valid_solution = domain_solution_factory(feasible=True)
    valid = step_result_from_solution(valid_solution)
    assert valid.outcome is StepOutcome.VALID_PLAN
    assert valid.plan is not None
    assert valid.error is None

    infeasible_solution = domain_solution_factory(feasible=False)
    infeasible = step_result_from_solution(infeasible_solution)
    assert infeasible.outcome is StepOutcome.INFEASIBLE
    assert infeasible.plan is not None
    assert infeasible.error is not None
    assert infeasible.error.category is ErrorCategory.INFEASIBLE_SOLVE
    assert infeasible.error.code is ErrorCode.INFEASIBLE_SOLVE

    malformed_data = payload_factory().model_dump(mode="json")
    del malformed_data["simulation_id"]
    with pytest.raises(ValidationError) as validation_exc:
        SimulationPayloadDTO.model_validate_json(json.dumps(malformed_data))
    malformed = step_result_from_validation_error(validation_exc.value)
    assert malformed.outcome is StepOutcome.MALFORMED_INPUT
    assert malformed.plan is None
    assert malformed.error is not None
    assert malformed.error.category is ErrorCategory.MALFORMED_MESSAGE
    assert malformed.error.code is ErrorCode.SCHEMA_VIOLATION

    duplicate_data = payload_factory().model_dump(mode="json")
    duplicate_data["nodes"].append(dict(duplicate_data["nodes"][1]))
    duplicate_payload = SimulationPayloadDTO.model_validate_json(
        json.dumps(duplicate_data)
    )
    rejected = solve_snapshot(duplicate_payload, ALNSSolver())
    assert rejected.outcome is StepOutcome.DOMAIN_REJECTED
    assert rejected.plan is None
    assert rejected.error is not None
    assert rejected.error.category is ErrorCategory.DOMAIN_REJECTION
    assert rejected.error.code is ErrorCode.DUPLICATE_NODE_ID

    outcomes = {
        valid.outcome,
        infeasible.outcome,
        malformed.outcome,
        rejected.outcome,
    }
    assert outcomes == {
        StepOutcome.VALID_PLAN,
        StepOutcome.INFEASIBLE,
        StepOutcome.MALFORMED_INPUT,
        StepOutcome.DOMAIN_REJECTED,
    }


def test_malformed_json_and_version_fail_under_malformed_category(
    payload_factory,
) -> None:
    """Malformed JSON and unsupported contract versions have stable codes."""
    with pytest.raises(ValidationError) as json_exc:
        SimulationPayloadDTO.model_validate_json("{not json")
    result = step_result_from_validation_error(json_exc.value)
    assert result.outcome is StepOutcome.MALFORMED_INPUT
    assert result.error is not None
    assert result.error.category is ErrorCategory.MALFORMED_MESSAGE
    assert result.error.code is ErrorCode.MALFORMED_JSON

    data = payload_factory().model_dump(mode="json")
    data["contract_version"] = "2"
    with pytest.raises(ValidationError) as version_exc:
        SimulationPayloadDTO.model_validate_json(json.dumps(data))
    version_result = step_result_from_validation_error(version_exc.value)
    assert version_result.outcome is StepOutcome.MALFORMED_INPUT
    assert version_result.error is not None
    assert version_result.error.category is ErrorCategory.MALFORMED_MESSAGE
    assert version_result.error.code is ErrorCode.UNSUPPORTED_CONTRACT_VERSION

    missing = payload_factory().model_dump(mode="json")
    del missing["contract_version"]
    with pytest.raises(ValidationError) as missing_exc:
        SimulationPayloadDTO.model_validate_json(json.dumps(missing))
    missing_result = step_result_from_validation_error(missing_exc.value)
    assert missing_result.error is not None
    assert missing_result.error.code is ErrorCode.SCHEMA_VIOLATION


def test_public_error_hides_raw_details_and_has_stable_code() -> None:
    """Public messages can change without changing category or code."""
    first = public_error(ErrorCode.UNKNOWN_DEPOT)
    second = PublicErrorDTO(
        category=first.category,
        code=first.code,
        message="A different public explanation.",
    )
    assert first.code is ErrorCode.UNKNOWN_DEPOT
    assert second.code is first.code
    assert second.category is first.category
    assert "Traceback" not in first.message
    assert "input_value" not in first.message

    domain_error = InstanceValidationError(
        InstanceViolation.UNKNOWN_DEPOT, "internal vehicle 9 references missing depot"
    )
    mapped = public_error_from_domain_error(domain_error)
    assert mapped.code is ErrorCode.UNKNOWN_DEPOT
    assert "internal vehicle 9" not in mapped.message


def test_internal_error_is_public_and_stable(payload_factory) -> None:
    """Internal mapping and solver failures produce a stable public error."""
    result = step_result_from_internal_error()
    assert result.outcome is StepOutcome.INTERNAL_ERROR
    assert result.plan is None
    assert result.error is not None
    assert result.error.category is ErrorCategory.INTERNAL_ERROR
    assert result.error.code in {
        ErrorCode.INTERNAL_ERROR,
        ErrorCode.MAPPING_FAILURE,
    }

    class FailingSolver(ALNSSolver):
        """Solver stub that leaks no raw failure detail through the boundary."""

        def solve(self, instance, config):
            """Raise an internal exception for boundary translation tests."""
            raise RuntimeError("sensitive internal solver detail")

    failed = solve_snapshot(payload_factory(), FailingSolver())
    assert failed.outcome is StepOutcome.INTERNAL_ERROR
    assert failed.plan is None
    assert failed.error is not None
    assert "sensitive" not in failed.error.message


def test_step_result_cross_field_consistency_validation(
    domain_solution_factory,
) -> None:
    """Outcome/error category combinations are checked server-side."""
    with pytest.raises(ValidationError):
        StepResultDTO(
            contract_version="1",
            outcome=StepOutcome.DOMAIN_REJECTED,
            plan=None,
            error=public_error(ErrorCode.MALFORMED_JSON),
        )
    with pytest.raises(ValidationError):
        StepResultDTO(
            contract_version="1",
            outcome=StepOutcome.VALID_PLAN,
            plan=None,
            error=public_error(ErrorCode.INFEASIBLE_SOLVE),
        )
    plan = plan_to_dto(domain_solution_factory())
    with pytest.raises(ValidationError):
        StepResultDTO(
            contract_version="1",
            outcome=StepOutcome.VALID_PLAN,
            plan=plan,
            error=public_error(ErrorCode.INFEASIBLE_SOLVE),
        )
    with pytest.raises(ValidationError):
        StepResultDTO(
            contract_version="1",
            outcome=StepOutcome.INFEASIBLE,
            plan=None,
            error=public_error(ErrorCode.INFEASIBLE_SOLVE),
        )


def test_solver_config_is_not_reinterpreted_by_domain_mapping(
    payload_factory,
) -> None:
    """The transport validates config structurally without evaluate semantics."""
    payload = payload_factory(
        parameters=(
            ParameterDTO(name="unknown_solver_option", value="kept"),
        )
    )
    mapped = payload_to_domain(payload)
    assert isinstance(mapped.config, SolverConfig)
    assert mapped.config.algorithm_params["unknown_solver_option"] == "kept"
