"""Default scenario document used to seed the HMI editor."""

from __future__ import annotations

from typing import Any

DEFAULT_SCENARIO_DICT: dict[str, Any] = {
    "scenario_version": "1",
    "run_id": "sample",
    "payload": {
        "contract_version": "1",
        "simulation_id": "sim-1",
        "nodes": [
            {
                "id": 0,
                "x": 0.0,
                "y": 0.0,
                "demand": 0.0,
                "time_window": {"earliest": 0.0, "latest": 200.0},
                "service_time": 0.0,
                "node_kind": "depot",
                "deferral_penalty": 1000.0,
                "is_mandatory": False,
            },
            {
                "id": 1,
                "x": 3.0,
                "y": 4.0,
                "demand": 10.0,
                "time_window": {"earliest": 0.0, "latest": 100.0},
                "service_time": 1.0,
                "node_kind": "customer",
                "deferral_penalty": 1000.0,
                "is_mandatory": True,
            },
            {
                "id": 2,
                "x": 6.0,
                "y": 8.0,
                "demand": 20.0,
                "time_window": {"earliest": 0.0, "latest": 150.0},
                "service_time": 1.0,
                "node_kind": "customer",
                "deferral_penalty": 1000.0,
                "is_mandatory": True,
            },
        ],
        "vehicles": [
            {
                "id": 1,
                "capacity": 50.0,
                "depot_id": 0,
                "max_route_duration": 200.0,
                "resource_min": 0.0,
                "resource_max": 1000.0,
                "time_cost_rate": 0.0,
                "time_proportional_resource_rate": 0.0,
            },
        ],
        "locked_arcs": [],
        "time_horizon": 200.0,
        "reassignment_weight": 0.0,
        "prior_assignments": [],
        "solver_config": {
            "max_iterations": 10,
            "time_limit": 30.0,
            "random_seed": 7,
            "mip_rel_gap": 1e-4,
            "algorithm_params": [],
        },
    },
    "epochs": [0.0],
}
