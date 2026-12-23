"""Shared local scenario contract, loading, and validation."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator
from typing_extensions import TypeAliasType

from routa.io.contracts.snapshot import SimulationPayloadDTO

SCENARIO_VERSION: Literal["1"] = "1"
SAFE_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

NonNegativeFiniteFloat = Annotated[FiniteFloat, Field(ge=0.0)]

ScenarioEventValue = TypeAliasType(
    "ScenarioEventValue",
    Union[
        None,
        bool,
        int,
        float,
        str,
        List["ScenarioEventValue"],
        Tuple["ScenarioEventValue", ...],
        Dict[str, "ScenarioEventValue"],
    ],
)


def _validate_event_tree(value: Any) -> None:
    """Reject non-finite floats in preserved scenario event placeholders.

    Parameters
    ----------
    value : Any
        Candidate event value.

    Raises
    ------
    ValueError
        If a non-finite float is encountered.
    """
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("events must contain finite numbers only")
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _validate_event_tree(item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("event object keys must be strings")
            _validate_event_tree(item)


def validate_run_id(value: str) -> str:
    """Validate that a run identifier is non-empty and filesystem-safe.

    Parameters
    ----------
    value : str
        Candidate run identifier.

    Returns
    -------
    str
        The validated identifier.

    Raises
    ------
    ValueError
        If the identifier is unsafe for use as a directory name.
    """
    if not isinstance(value, str) or not value:
        raise ValueError("run_id must be a non-empty string")
    if not SAFE_RUN_ID_PATTERN.fullmatch(value):
        raise ValueError(
            "run_id must contain only letters, digits, dots, underscores, "
            "or hyphens and must start with a letter or digit"
        )
    return value


class Scenario(BaseModel):
    """Strict local scenario file model.

    Parameters
    ----------
    scenario_version : Literal["1"]
        Supported local scenario version.
    run_id : str
        Required non-empty filesystem-safe run identifier.
    payload : SimulationPayloadDTO
        Strictly validated simulation payload.
    epochs : tuple[float, ...], optional
        Non-negative strictly ascending epoch times; defaults to ``(0.0,)``.
    events : tuple[ScenarioEventValue, ...], optional
        Reserved future event placeholders preserved but not interpreted.
    events_file : str | None, optional
        Opaque future event-file path; never opened or checked.
    """

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        validate_default=True,
    )

    scenario_version: Literal["1"]
    run_id: str
    payload: SimulationPayloadDTO
    epochs: Tuple[NonNegativeFiniteFloat, ...] = (0.0,)
    events: Tuple[ScenarioEventValue, ...] = ()
    events_file: Optional[str] = None

    @field_validator("run_id")
    @classmethod
    def _validate_run_id(cls, value: str) -> str:
        """Validate that run_id is filesystem-safe."""
        return validate_run_id(value)

    @field_validator("epochs")
    @classmethod
    def _validate_epochs(
        cls, value: Tuple[float, ...]
    ) -> Tuple[float, ...]:
        """Validate non-empty, non-negative, strictly ascending epochs."""
        if not value:
            raise ValueError("epochs must contain at least one epoch")
        previous = None
        for epoch in value:
            if previous is not None and epoch <= previous:
                raise ValueError("epochs must be strictly ascending")
            previous = epoch
        return value

    @field_validator("events")
    @classmethod
    def _validate_events(
        cls, value: Tuple[ScenarioEventValue, ...]
    ) -> Tuple[ScenarioEventValue, ...]:
        """Validate finite primitive values in event placeholders."""
        for item in value:
            _validate_event_tree(item)
        return value


SimulationScenario = Scenario


def parse_scenario(text: str) -> Scenario:
    """Parse and validate scenario JSON text.

    Parameters
    ----------
    text : str
        Raw JSON scenario content.

    Returns
    -------
    Scenario
        Validated local scenario.
    """
    return Scenario.model_validate_json(text)


def load_scenario(path: str | Path) -> Scenario:
    """Read and validate a scenario JSON file.

    Parameters
    ----------
    path : str | Path
        Path to the scenario file.

    Returns
    -------
    Scenario
        Validated local scenario.
    """
    text = Path(path).read_text(encoding="utf-8")
    return parse_scenario(text)


__all__ = [
    "SCENARIO_VERSION",
    "SAFE_RUN_ID_PATTERN",
    "Scenario",
    "ScenarioEventValue",
    "SimulationScenario",
    "load_scenario",
    "parse_scenario",
    "validate_run_id",
]
