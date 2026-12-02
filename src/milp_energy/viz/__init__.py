"""Pure functions: persisted results -> plotly.graph_objects.Figure (no Streamlit, no state)."""

from milp_energy.scenarios.diagram import CARRIER_LABELS, block_label
from milp_energy.viz.compare import (
    comparison_bar_figure,
    comparison_capacities_figure,
    comparison_costs_figure,
    tradeoff_figure,
)
from milp_energy.viz.diagram import (
    TYPE_LABELS,
    cells_view,
    diagram_view,
    icon_key,
)
from milp_energy.viz.figures import (
    CATEGORICAL,
    COST_TYPES_ES,
    capacities_figure,
    color_map,
    costs_figure,
    dispatch_figure,
    heatmap_figure,
    slack_figure,
    storage_figure,
    timeseries_figure,
)
from milp_energy.viz.sankey import sankey_figure
from milp_energy.viz.topology import topology_dot

__all__ = [
    "CARRIER_LABELS",
    "CATEGORICAL",
    "COST_TYPES_ES",
    "TYPE_LABELS",
    "block_label",
    "capacities_figure",
    "cells_view",
    "color_map",
    "comparison_bar_figure",
    "comparison_capacities_figure",
    "comparison_costs_figure",
    "costs_figure",
    "diagram_view",
    "dispatch_figure",
    "heatmap_figure",
    "icon_key",
    "sankey_figure",
    "slack_figure",
    "storage_figure",
    "timeseries_figure",
    "topology_dot",
    "tradeoff_figure",
]
