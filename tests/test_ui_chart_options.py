"""Tests for fixed-axis chart option construction."""

import json

from routa.io.contracts.plan import (
    RouteDTO,
    SchedulePlanDTO,
    compute_plan_id,
)
from routa.sim.scenario import parse_scenario
from routa.ui.chart_options import build_route_chart_options, compute_coordinate_bounds
from routa.ui.sample_scenario import DEFAULT_SCENARIO_DICT


def _scenario() -> object:
    return parse_scenario(json.dumps(DEFAULT_SCENARIO_DICT))


def _route(
    *,
    vehicle_id: int = 1,
    stops: tuple,
    arrival_times: tuple,
    departure_times: tuple,
) -> RouteDTO:
    return RouteDTO(
        vehicle_id=vehicle_id,
        stops=stops,
        arrival_times=arrival_times,
        departure_times=departure_times,
    )


def _plan(
    *,
    routes=None,
    deferred_customers=None,
) -> SchedulePlanDTO:
    if routes is None:
        routes = [
            _route(
                vehicle_id=1,
                stops=(0, 1, 0),
                arrival_times=(0.0, 5.0, 10.0),
                departure_times=(0.0, 6.0, 10.0),
            )
        ]
    if deferred_customers is None:
        deferred_customers = []
    plan_id = compute_plan_id(
        DEFAULT_SCENARIO_DICT["payload"]["simulation_id"],
        routes,
        deferred_customers,
    )
    return SchedulePlanDTO(
        contract_version="1",
        simulation_id=DEFAULT_SCENARIO_DICT["payload"]["simulation_id"],
        plan_id=plan_id,
        routes=tuple(routes),
        deferred_customers=tuple(deferred_customers),
    )


def _bounds() -> object:
    nodes = parse_scenario(json.dumps(DEFAULT_SCENARIO_DICT)).payload.nodes
    return compute_coordinate_bounds(nodes)


def test_coordinate_bounds_form_equal_square_span() -> None:
    """Bounds pad to an equal-unit square span centered on the data."""
    bounds = _bounds()
    x_span = bounds.max_x - bounds.min_x
    y_span = bounds.max_y - bounds.min_y
    assert x_span == y_span
    assert abs(x_span - 8.8) < 1e-9


def test_route_chart_options_fixed_axes() -> None:
    """Axis options carry explicit fixed bounds with value type and scale."""
    scenario = _scenario()
    options = build_route_chart_options(scenario, _plan())
    assert options["xAxis"]["type"] == "value"
    assert options["xAxis"]["name"] == "x"
    assert options["xAxis"]["scale"] is True
    assert options["yAxis"]["type"] == "value"
    assert options["yAxis"]["name"] == "y"
    assert options["yAxis"]["scale"] is True
    bounds = _bounds()
    assert options["xAxis"]["min"] == bounds.min_x
    assert options["xAxis"]["max"] == bounds.max_x
    assert options["yAxis"]["min"] == bounds.min_y
    assert options["yAxis"]["max"] == bounds.max_y
    assert options["animation"] is False
    assert options["grid"] == {"left": 40, "right": 20, "top": 24, "bottom": 32}
    assert options["tooltip"] == {"trigger": "item"}
    assert options["legend"] == {"show": True}


def test_route_series_data_ordering() -> None:
    """Route line data follows stop order and carries aligned timings."""
    scenario = _scenario()
    options = build_route_chart_options(scenario, _plan())
    route_series = [item for item in options["series"] if item["type"] == "line"]
    assert len(route_series) == 1
    assert route_series[0]["data"] == [[0.0, 0.0], [3.0, 4.0], [0.0, 0.0]]
    assert route_series[0]["symbol"] == ["none", "arrow"]
    assert route_series[0]["arrival_times"] == [0.0, 5.0, 10.0]
    assert route_series[0]["departure_times"] == [0.0, 6.0, 10.0]


def test_node_scatter_grouped_by_kind() -> None:
    """Node scatter series are grouped by node kind with node ids as labels."""
    scenario = _scenario()
    options = build_route_chart_options(scenario, _plan())
    scatter_series = [item for item in options["series"] if item["type"] == "scatter"]
    names = [item["name"] for item in scatter_series]
    assert names == ["depot", "customer"]
    depot_data = scatter_series[0]["data"]
    assert depot_data == [{"value": [0.0, 0.0], "id": 0}]
    customer_data = scatter_series[1]["data"]
    assert customer_data == [
        {"value": [3.0, 4.0], "id": 1},
        {"value": [6.0, 8.0], "id": 2},
    ]


def test_deferred_customers_styled_distinctly() -> None:
    """Deferred customers get their own distinctly styled series."""
    scenario = _scenario()
    options = build_route_chart_options(
        scenario, _plan(deferred_customers=[2])
    )
    deferred = [item for item in options["series"] if item["name"] == "Deferred"]
    assert len(deferred) == 1
    assert deferred[0]["type"] == "scatter"
    assert deferred[0]["symbol"] == "diamond"
    assert deferred[0]["data"] == [{"value": [6.0, 8.0], "id": 2}]


def test_locked_arcs_as_dashed_segments() -> None:
    """Locked arcs render as dashed line segments between node coordinates."""
    scenario = _scenario()
    options = build_route_chart_options(scenario, None)
    assert not [item for item in options["series"] if "Locked" in item["name"]]
    scenario_dict = json.loads(json.dumps(DEFAULT_SCENARIO_DICT))
    scenario_dict["payload"]["locked_arcs"] = [
        {"from_node_id": 0, "to_node_id": 1},
        {"from_node_id": 1, "to_node_id": 99},
    ]
    scenario2 = parse_scenario(json.dumps(scenario_dict))
    options2 = build_route_chart_options(scenario2, None)
    locked = [
        item for item in options2["series"] if item["name"].startswith("Locked arc")
    ]
    assert len(locked) == 1
    assert locked[0]["data"] == [[0.0, 0.0], [3.0, 4.0]]
    assert locked[0]["lineStyle"] == {"type": "dashed"}


def test_missing_route_node_is_skipped() -> None:
    """Route stops that reference unknown nodes are skipped safely."""
    scenario = _scenario()
    plan = _plan(
        routes=[
            _route(
                vehicle_id=1,
                stops=(0, 99, 0),
                arrival_times=(0.0, 1.0, 2.0),
                departure_times=(0.0, 1.0, 2.0),
            )
        ]
    )
    options = build_route_chart_options(scenario, plan)
    route_series = [item for item in options["series"] if item["type"] == "line"]
    assert route_series[0]["data"] == [[0.0, 0.0], [0.0, 0.0]]
    assert route_series[0]["arrival_times"] == [0.0, 2.0]


def test_plan_none_clears_route_series() -> None:
    """Without a plan, route series are cleared but node scatter remains."""
    scenario = _scenario()
    options = build_route_chart_options(scenario, None)
    assert not [item for item in options["series"] if item["type"] == "line"]
    assert not [item for item in options["series"] if item["name"] == "Deferred"]
    assert [item["type"] for item in options["series"]] == ["scatter", "scatter"]


def test_options_are_deterministic() -> None:
    """Repeated construction yields identical options."""
    scenario = _scenario()
    plan = _plan()
    first = build_route_chart_options(scenario, plan)
    second = build_route_chart_options(scenario, plan)
    assert first == second


def test_options_contain_no_geo() -> None:
    """The options never request a geographic map."""
    scenario = _scenario()
    options = build_route_chart_options(scenario, _plan())
    text = json.dumps(options)
    assert "geo" not in text
    assert '"map"' not in text


def test_compute_coordinate_bounds_empty() -> None:
    """Empty node lists yield zero bounds."""
    from routa.ui.chart_options import CoordinateBounds

    bounds = compute_coordinate_bounds([])
    assert bounds == CoordinateBounds(min_x=0.0, max_x=0.0, min_y=0.0, max_y=0.0)
