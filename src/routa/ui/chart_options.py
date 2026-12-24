"""Fixed (x, y) coordinate chart construction for the HMI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from routa.io.contracts import (
    NodeDTO,
    NodeKind,
    Scenario,
    SchedulePlanDTO,
)

_NODE_KIND_ORDER = (NodeKind.DEPOT, NodeKind.CUSTOMER, NodeKind.STATION)


@dataclass(frozen=True)
class CoordinateBounds:
    """Fixed Cartesian plot bounds for one scenario.

    Parameters
    ----------
    min_x : float
        Minimum x coordinate.
    max_x : float
        Maximum x coordinate.
    min_y : float
        Minimum y coordinate.
    max_y : float
        Maximum y coordinate.
    """

    min_x: float
    max_x: float
    min_y: float
    max_y: float


def compute_coordinate_bounds(nodes: Sequence[NodeDTO]) -> CoordinateBounds:
    """Compute fixed bounds padded to an equal-unit square span.

    Parameters
    ----------
    nodes : Sequence[NodeDTO]
        Node records providing the raw coordinate extents.

    Returns
    -------
    CoordinateBounds
        Padded bounds with equal x and y spans.
    """
    if not nodes:
        return CoordinateBounds(min_x=0.0, max_x=0.0, min_y=0.0, max_y=0.0)
    xs = [node.x for node in nodes]
    ys = [node.y for node in nodes]
    x_min = min(xs)
    x_max = max(xs)
    y_min = min(ys)
    y_max = max(ys)
    span = max(x_max - x_min, y_max - y_min) * 1.1
    center_x = (x_min + x_max) / 2.0
    center_y = (y_min + y_max) / 2.0
    return CoordinateBounds(
        min_x=center_x - span / 2.0,
        max_x=center_x + span / 2.0,
        min_y=center_y - span / 2.0,
        max_y=center_y + span / 2.0,
    )


def build_route_chart_options(
    scenario: Scenario,
    plan: Optional[SchedulePlanDTO],
) -> Dict[str, Any]:
    """Build ECharts options for the fixed (x, y) route visualization.

    Parameters
    ----------
    scenario : Scenario
        Valid scenario; node coordinates define the fixed axis bounds.
    plan : SchedulePlanDTO | None
        Optional schedule plan; route, deferred, and arc data are omitted
        when ``None``.

    Returns
    -------
    dict[str, Any]
        ECharts options mapping.
    """
    nodes = list(scenario.payload.nodes)
    bounds = compute_coordinate_bounds(nodes)
    node_by_id: Dict[int, NodeDTO] = {node.id: node for node in nodes}
    series: List[Dict[str, Any]] = []
    if plan is not None:
        for route in sorted(plan.routes, key=lambda item: item.vehicle_id):
            data: List[List[float]] = []
            arrival_times: List[float] = []
            departure_times: List[float] = []
            for stop_id, arrival, departure in zip(
                route.stops, route.arrival_times, route.departure_times
            ):
                node = node_by_id.get(stop_id)
                if node is None:
                    continue
                data.append([node.x, node.y])
                arrival_times.append(arrival)
                departure_times.append(departure)
            series.append(
                {
                    "name": f"Route vehicle {route.vehicle_id}",
                    "type": "line",
                    "data": data,
                    "symbol": ["none", "arrow"],
                    "arrival_times": arrival_times,
                    "departure_times": departure_times,
                }
            )
    for kind in _NODE_KIND_ORDER:
        kind_nodes = sorted(
            (node for node in nodes if node.node_kind is kind),
            key=lambda node: node.id,
        )
        if not kind_nodes:
            continue
        series.append(
            {
                "name": kind.value,
                "type": "scatter",
                "data": [
                    {"value": [node.x, node.y], "id": node.id} for node in kind_nodes
                ],
                "label": {"formatter": "function (params) { return params.id; }"},
            }
        )
    if plan is not None:
        deferred_nodes = [
            node_by_id[stop_id]
            for stop_id in sorted(set(plan.deferred_customers))
            if stop_id in node_by_id
        ]
        if deferred_nodes:
            series.append(
                {
                    "name": "Deferred",
                    "type": "scatter",
                    "data": [
                        {"value": [node.x, node.y], "id": node.id}
                        for node in deferred_nodes
                    ],
                    "symbol": "diamond",
                }
            )
    for arc in sorted(
        scenario.payload.locked_arcs,
        key=lambda arc: (arc.from_node_id, arc.to_node_id),
    ):
        source = node_by_id.get(arc.from_node_id)
        target = node_by_id.get(arc.to_node_id)
        if source is None or target is None:
            continue
        series.append(
            {
                "name": f"Locked arc {arc.from_node_id}->{arc.to_node_id}",
                "type": "line",
                "data": [[source.x, source.y], [target.x, target.y]],
                "lineStyle": {"type": "dashed"},
            }
        )
    return {
        "animation": False,
        "grid": {"left": 40, "right": 20, "top": 24, "bottom": 32},
        "xAxis": {
            "type": "value",
            "min": bounds.min_x,
            "max": bounds.max_x,
            "scale": True,
            "name": "x",
        },
        "yAxis": {
            "type": "value",
            "min": bounds.min_y,
            "max": bounds.max_y,
            "scale": True,
            "name": "y",
        },
        "tooltip": {"trigger": "item"},
        "legend": {"show": True},
        "series": series,
    }


__all__ = [
    "CoordinateBounds",
    "build_route_chart_options",
    "compute_coordinate_bounds",
]
