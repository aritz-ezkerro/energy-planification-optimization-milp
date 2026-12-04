"""Annual energy Sankey of a run (Resultados page, UC-6). Pure function over ``flows.parquet``.

Nodes are components and buses; links carry the energy of each flow over the horizon divided
by the annual weight (MWh/a). Links take the colour of their energy carrier (the same fixed
order as the topology graph); buses are filled with it and components stay muted. A storage
appears twice, as "(carga)" on the way in and "(descarga)" on the way out, so the diagram has
no loops.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

import pandas as pd
import plotly.graph_objects as go

from milp_energy.scenarios.diagram import CARRIER_LABELS
from milp_energy.viz.figures import CATEGORICAL, CATEGORICAL_DARK, OTHER_COLOR, _layout
from milp_energy.viz.topology import CARRIER_ORDER

#: Slack node prefixes, equal to ``compiler.SLACK_*_PREFIX`` (viz must not import the compiler,
#: which imports solph; tests/unit/test_viz.py checks they match).
SHORTAGE_PREFIX = "_slack_shortage__"
EXCESS_PREFIX = "_slack_excess__"
_LINK_ALPHA = 0.45
#: Height per node (px), so that the labels of a large system do not overlap.
_NODE_HEIGHT = 18
_MIN_HEIGHT = 450


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


def _node_label(node: str, names: Mapping[str, str]) -> str:
    for prefix, text in ((SHORTAGE_PREFIX, "déficit"), (EXCESS_PREFIX, "exceso")):
        if node.startswith(prefix):
            bus = node.removeprefix(prefix)
            return f"{text} no físico ({names.get(bus, bus)})"
    for suffix in (" (carga)", " (descarga)"):
        if node.endswith(suffix):
            storage = node.removesuffix(suffix)
            return names.get(storage, storage) + suffix
    return names.get(node, node)


def sankey_figure(
    flows: pd.DataFrame,
    *,
    buses: dict[str, str],
    storages: Iterable[str] = (),
    dt_h: float = 1.0,
    annual_weight: float = 1.0,
    min_mwh: float = 1e-6,
    names: Mapping[str, str] | None = None,
    dark: bool = False,
) -> go.Figure:
    """Energy Sankey (MWh/a). ``buses`` maps bus id -> carrier; ``storages`` lists storage ids.

    Flows below ``min_mwh`` per year are left out. Slack flows, if any, show as "no físico"
    nodes so that a non-physical solution is visible in the diagram. ``names`` maps ids to the
    names shown.
    """
    names = names or {}
    palette = CATEGORICAL_DARK if dark else CATEGORICAL
    carrier_color = {c: palette[i] for i, c in enumerate(CARRIER_ORDER)}
    storage_ids = set(storages)
    energy = (
        flows.groupby(["source", "target", "carrier"], sort=False)["value_MW"].sum()
        * dt_h
        / annual_weight
    ).reset_index(name="MWh")
    energy = energy[energy["MWh"].abs() > min_mwh]

    def node_id(name: str, *, as_source: bool) -> str:
        if name in storage_ids:
            return f"{name} (descarga)" if as_source else f"{name} (carga)"
        return name

    links = energy.assign(
        src=[node_id(s, as_source=True) for s in energy["source"]],
        dst=[node_id(t, as_source=False) for t in energy["target"]],
    )
    nodes = list(dict.fromkeys([*links["src"], *links["dst"]]))
    index = {n: i for i, n in enumerate(nodes)}
    node_colors = [
        carrier_color.get(buses[n], OTHER_COLOR) if n in buses else OTHER_COLOR for n in nodes
    ]
    labels = [
        f"{names.get(n, n)} ({CARRIER_LABELS.get(buses[n], buses[n])})"
        if n in buses
        else _node_label(n, names)
        for n in nodes
    ]
    link_colors = [
        _rgba(carrier_color.get(str(c), OTHER_COLOR), _LINK_ALPHA) for c in links["carrier"]
    ]
    fig = go.Figure(
        go.Sankey(
            arrangement="snap",
            valueformat=",.1f",
            valuesuffix=" MWh/a",
            node={
                "label": labels,
                "color": node_colors,
                "pad": 18,
                "thickness": 14,
                "line": {"width": 0},
                "hovertemplate": "%{label}: %{value} <extra></extra>",
            },
            link={
                "source": [index[s] for s in links["src"]],
                "target": [index[t] for t in links["dst"]],
                "value": links["MWh"].abs().to_list(),
                "color": link_colors,
                "hovertemplate": ("%{source.label} → %{target.label}: %{value}<extra></extra>"),
            },
        )
    )
    fig.update_layout(height=max(_MIN_HEIGHT, _NODE_HEIGHT * len(nodes)))
    return _layout(fig, "Flujos de energía anuales", "")
