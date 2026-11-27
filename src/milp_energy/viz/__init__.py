"""Pure functions: persisted results -> plotly.graph_objects.Figure (no Streamlit, no state)."""

from milp_energy.viz.compare import (
    comparison_bar_figure,
    comparison_capacities_figure,
    comparison_costs_figure,
    tradeoff_figure,
)
from milp_energy.viz.figures import (
    CATEGORICAL,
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
    "CATEGORICAL",
    "capacities_figure",
    "color_map",
    "comparison_bar_figure",
    "comparison_capacities_figure",
    "comparison_costs_figure",
    "costs_figure",
    "dispatch_figure",
    "heatmap_figure",
    "sankey_figure",
    "slack_figure",
    "storage_figure",
    "timeseries_figure",
    "topology_dot",
    "tradeoff_figure",
]
