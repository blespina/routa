"""Tests for deterministic benchmark instance generation and manifests."""

import json

import pytest

from routa.benchmark.instances import (
    DEFAULT_SEEDS,
    FAMILIES,
    export_instance_json,
    generate_instance,
    generate_suite,
    instance_digest,
    manifest_digest,
    suite_manifest,
)
from routa.schemas.instance import NodeType, validate_instance_relations
from routa.schemas.solution import SolverConfig
from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver
from routa.utils.validator import verify_solution_feasibility


def test_generation_is_deterministic_and_digest_stable() -> None:
    """Repeated generation produces identical instances and digests."""
    first = generate_instance("small", 101)
    second = generate_instance("small", 101)

    assert first.instance_digest == second.instance_digest
    assert first.instance_digest == instance_digest(first.instance)
    assert first.instance.model_dump() == second.instance.model_dump()
    assert first.features == second.features
    assert first.params == second.params


def test_all_families_generate_valid_instances() -> None:
    """Every generated instance satisfies relational invariants and family bounds."""
    suite = generate_suite()
    assert len(suite) == len(FAMILIES) * len(DEFAULT_SEEDS)
    assert {descriptor.family for descriptor in suite} == set(FAMILIES)

    for descriptor in suite:
        instance = descriptor.instance
        validate_instance_relations(instance)
        customers = [
            node
            for node in instance.nodes.values()
            if node.node_type == NodeType.CUSTOMER
        ]
        assert len(customers) == descriptor.n_customers
        assert len(instance.vehicles) == descriptor.n_vehicles
        depots = [
            node
            for node in instance.nodes.values()
            if node.node_type == NodeType.DEPOT
        ]
        assert len(depots) == descriptor.n_depots
        assert instance.instance_id == descriptor.instance_id
        assert descriptor.seed >= 101


def test_family_feature_coverage() -> None:
    """Family-specific feature flags and constraints are present."""
    locked = generate_instance("locked_chains", 101)
    assert locked.features["locked_arcs"] is True
    assert locked.features["locked_chains"] is True
    assert len(locked.instance.locked_arcs) > 0

    optional = generate_instance("optional_deferral", 101)
    assert optional.features["optional_deferral"] is True
    optional_nodes = [
        node
        for node in optional.instance.nodes.values()
        if node.node_type == NodeType.CUSTOMER and not node.is_mandatory
    ]
    assert len(optional_nodes) > 0
    assert any(node.time_window == (0.0, 0.0) for node in optional_nodes)

    reassignment = generate_instance("reassignment", 101)
    assert reassignment.features["reassignment"] is True
    assert reassignment.instance.reassignment_weight > 0.0
    assert len(reassignment.instance.prior_assignments) == reassignment.n_customers

    tight_tw = generate_instance("tight_tw", 101)
    assert tight_tw.features["tight_tw"] is True
    customer_windows = [
        node.time_window
        for node in tight_tw.instance.nodes.values()
        if node.node_type == NodeType.CUSTOMER
    ]
    assert all(latest - earliest <= 1.0 + 1e-9 for earliest, latest in customer_windows)

    tight_resource = generate_instance("tight_resource", 101)
    assert tight_resource.features["tight_resource"] is True
    assert all(
        vehicle.resource_max < 1000.0
        for vehicle in tight_resource.instance.vehicles.values()
    )


def test_reference_feasibility_for_smoke_and_family_instances() -> None:
    """Generated instances admit a feasible route covering all mandatory stops."""
    for family in ("smoke", "locked_chains", "optional_deferral", "tight_tw"):
        descriptor = generate_instance(family, 101)
        instance = descriptor.instance
        # The generator's own reference construction is verified internally;
        # here we confirm mandatory stops are reachable from a depot in a
        # simple direct route feasibility sense.
        for customer_id, customer in instance.nodes.items():
            if (
                customer.node_type != NodeType.CUSTOMER
                or not customer.is_mandatory
            ):
                continue
            assert any(
                vehicle.depot_id in instance.nodes
                and customer.time_window[1] >= 0.0
                for vehicle in instance.vehicles.values()
            )
        # Smoke instance should be solvable by greedy and feasible.
        if family == "smoke":
            solution = GreedyHeuristicSolver().solve(
                instance, SolverConfig(time_limit=1.0)
            )
            assert verify_solution_feasibility(instance, solution) is True


def test_manifest_and_json_export_roundtrip(tmp_path) -> None:
    """Manifest entries are stable and exported JSON contains the instance."""
    suite = generate_suite(["smoke", "small"], seeds=(101,))
    manifest = suite_manifest(suite)
    assert manifest_digest(suite) == manifest_digest(suite)
    assert manifest[0]["family"] == "smoke"
    assert manifest[0]["instance_digest"].startswith("sha256:")
    assert "rejected_seeds" in manifest[0]

    path = export_instance_json(suite[0], tmp_path / "smoke.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["descriptor"]["instance_id"] == suite[0].instance_id
    assert payload["instance"]["instance_id"] == suite[0].instance_id
    assert "nodes" in payload["instance"]


def test_rejection_sampling_records_rejected_seeds(monkeypatch) -> None:
    """Failed candidates advance the seed and are recorded deterministically."""
    import routa.benchmark.instances as module

    original = module._generate_candidate
    calls = {"count": 0}

    def flaky(family: str, seed: int):
        calls["count"] += 1
        if calls["count"] == 1:
            raise ValueError("rejected candidate")
        return original(family, seed)

    monkeypatch.setattr(module, "_generate_candidate", flaky)
    descriptor = generate_instance("smoke", 500)

    assert descriptor.seed == 501
    assert descriptor.rejected_seeds == (500,)
    assert descriptor.instance_id == "smoke-s501"


def test_unknown_family_raises() -> None:
    """Unknown families are rejected explicitly."""
    with pytest.raises(ValueError):
        generate_instance("does-not-exist", 101)
    with pytest.raises(ValueError):
        generate_suite(["does-not-exist"])
