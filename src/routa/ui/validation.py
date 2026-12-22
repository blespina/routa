"""Strict scenario validation with dotted paths and JSON location mapping."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError

from routa.io.mapping.snapshot import payload_to_domain
from routa.schemas.instance import InstanceValidationError, InstanceViolation
from routa.sim.scenario import Scenario, parse_scenario

_ROOT_PATH = "<root>"
_JSON_PATH = "<json>"

_VIOLATION_PATHS: Dict[InstanceViolation, str] = {
    InstanceViolation.DUPLICATE_NODE_ID: "payload.nodes",
    InstanceViolation.DUPLICATE_VEHICLE_ID: "payload.vehicles",
    InstanceViolation.DUPLICATE_PRIOR_ASSIGNMENT: "payload.prior_assignments",
    InstanceViolation.NODE_ID_MISMATCH: "payload.nodes",
    InstanceViolation.VEHICLE_ID_MISMATCH: "payload.vehicles",
    InstanceViolation.UNKNOWN_DEPOT: "payload.vehicles",
    InstanceViolation.DEPOT_NOT_DEPOT: "payload.vehicles",
    InstanceViolation.INVALID_LOCK_ENDPOINT: "payload.locked_arcs",
    InstanceViolation.LOCK_SELF_LOOP: "payload.locked_arcs",
    InstanceViolation.LOCK_CONFLICT: "payload.locked_arcs",
    InstanceViolation.DANGLING_PRIOR_ASSIGNMENT: "payload.prior_assignments",
    InstanceViolation.UNKNOWN_PRIOR_VEHICLE: "payload.prior_assignments",
}


@dataclass(frozen=True)
class ScenarioIssue:
    """One validation issue with a dotted path and optional JSON location.

    Parameters
    ----------
    path : str
        Dotted path of the offending location, or ``<root>`` when the
        issue is not tied to a specific field.
    message : str
        Human-readable validation message.
    line : int | None, optional
        One-based JSON line number when known, by default ``None``.
    column : int | None, optional
        Zero-based JSON column when known, by default ``None``.
    """

    path: str
    message: str
    line: Optional[int] = None
    column: Optional[int] = None


@dataclass(frozen=True)
class ScenarioValidationResult:
    """Outcome of the shared strict scenario validation pipeline.

    Parameters
    ----------
    valid : bool
        Whether the scenario and all relational checks passed.
    scenario : Scenario | None
        Validated scenario, or ``None`` when validation failed.
    issues : tuple[ScenarioIssue, ...]
        Collected issues in deterministic order.
    """

    valid: bool
    scenario: Optional[Scenario]
    issues: Tuple[ScenarioIssue, ...]


def validate_scenario_text(text: str) -> ScenarioValidationResult:
    """Validate a scenario JSON text with the strict pipeline.

    Parameters
    ----------
    text : str
        Raw scenario JSON content.

    Returns
    -------
    ScenarioValidationResult
        Validation outcome with JSON line/column mapping for syntax errors.
    """
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        return ScenarioValidationResult(
            valid=False,
            scenario=None,
            issues=(
                ScenarioIssue(
                    path=_JSON_PATH,
                    message=str(exc),
                    line=exc.lineno,
                    column=exc.colno,
                ),
            ),
        )
    return validate_scenario_dict(document)


def validate_scenario_dict(document: Any) -> ScenarioValidationResult:
    """Validate a scenario document mapping with the strict pipeline.

    Parameters
    ----------
    document : Any
        Candidate scenario mapping.

    Returns
    -------
    ScenarioValidationResult
        Validation outcome with dotted-path mapping for structural issues.
    """
    if not isinstance(document, dict):
        return ScenarioValidationResult(
            valid=False,
            scenario=None,
            issues=(
                ScenarioIssue(
                    path=_ROOT_PATH,
                    message="scenario must be a JSON object",
                ),
            ),
        )
    issues: List[ScenarioIssue] = []
    scenario: Optional[Scenario] = None
    try:
        text = json.dumps(document)
    except (TypeError, ValueError) as exc:
        return ScenarioValidationResult(
            valid=False,
            scenario=None,
            issues=(
                ScenarioIssue(
                    path=_ROOT_PATH,
                    message=f"scenario document is not JSON serializable: {exc}",
                ),
            ),
        )
    try:
        scenario = parse_scenario(text)
    except ValidationError as exc:
        issues.extend(_pydantic_issues(exc))
    if scenario is not None:
        try:
            payload_to_domain(scenario.payload)
        except InstanceValidationError as exc:
            issues.append(
                ScenarioIssue(
                    path=_VIOLATION_PATHS[exc.violation],
                    message=str(exc),
                )
            )
    valid = scenario is not None and not issues
    return ScenarioValidationResult(
        valid=valid,
        scenario=scenario,
        issues=tuple(issues),
    )


def _pydantic_issues(exc: ValidationError) -> List[ScenarioIssue]:
    """Translate pydantic validation errors into dotted-path issues.

    Parameters
    ----------
    exc : ValidationError
        Pydantic validation failure.

    Returns
    -------
    list[ScenarioIssue]
        One issue per pydantic error.
    """
    issues: List[ScenarioIssue] = []
    for error in exc.errors():
        location = error.get("loc") or ()
        if location:
            path = ".".join(str(part) for part in location)
        else:
            path = _ROOT_PATH
        message = error.get("msg") or error.get("type") or "invalid value"
        issues.append(ScenarioIssue(path=path, message=str(message)))
    return issues


__all__ = [
    "ScenarioIssue",
    "ScenarioValidationResult",
    "validate_scenario_dict",
    "validate_scenario_text",
]
