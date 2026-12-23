"""Compatibility re-exports for the shared local scenario contract.

The scenario model and loaders live in :mod:`routa.io.contracts.scenario` so
both the local runner and the UI can share one strict contract without
importing runner or simulation internals.
"""

from routa.io.contracts.scenario import (
    SAFE_RUN_ID_PATTERN,
    SCENARIO_VERSION,
    Scenario,
    ScenarioEventValue,
    SimulationScenario,
    load_scenario,
    parse_scenario,
    validate_run_id,
)

__all__ = [
    "SAFE_RUN_ID_PATTERN",
    "SCENARIO_VERSION",
    "Scenario",
    "ScenarioEventValue",
    "SimulationScenario",
    "load_scenario",
    "parse_scenario",
    "validate_run_id",
]
