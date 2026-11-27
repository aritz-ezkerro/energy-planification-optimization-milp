"""Pure functions: persisted results -> plotly.graph_objects.Figure (no Streamlit, no state)."""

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
from milp_energy.viz.topology import topology_dot

__all__ = [
    "CATEGORICAL",
    "capacities_figure",
    "color_map",
    "costs_figure",
    "dispatch_figure",
    "heatmap_figure",
    "slack_figure",
    "storage_figure",
    "timeseries_figure",
    "topology_dot",
]
