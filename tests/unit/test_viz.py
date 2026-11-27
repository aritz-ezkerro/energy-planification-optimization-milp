"""viz/: pure Plotly figures (no Streamlit), colour rules of the dataviz method."""

import numpy as np
import pandas as pd

from milp_energy.viz import (
    CATEGORICAL,
    capacities_figure,
    color_map,
    costs_figure,
    dispatch_figure,
    slack_figure,
    storage_figure,
)
from milp_energy.viz.figures import CATEGORICAL_DARK, OTHER, OTHER_COLOR


def _flows(components: list[str], hours: int = 24) -> pd.DataFrame:
    """Bus 'el' with one supplier 'grid' and consumers ``components`` (1 MW each)."""
    rows = []
    for t in range(hours):
        rows.append((t, "grid->el", "grid", "el", "electricity", float(len(components))))
        for c in components:
            rows.append((t, f"el->{c}", "el", c, "electricity", 1.0))
    return pd.DataFrame(rows, columns=["t", "flow_id", "source", "target", "carrier", "value_MW"])


def test_color_map_fixed_order_and_overflow() -> None:
    names = [f"c{i}" for i in range(10)]
    colors = color_map(names)
    assert [colors[n] for n in names[:8]] == list(CATEGORICAL)
    assert colors["c8"] == colors["c9"] == OTHER_COLOR == colors[OTHER]
    assert color_map(["a", "b"], dark=True)["b"] == CATEGORICAL_DARK[1]
    # colour follows the entity: duplicates do not shift later entities
    assert color_map(["a", "a", "b"])["b"] == CATEGORICAL[1]


def test_dispatch_supply_positive_use_negative_and_window() -> None:
    fig = dispatch_figure(
        _flows(["load", "hp"]), "el", start=6, hours=12, order=["grid", "hp", "load"]
    )
    by_name = {trace.name: trace for trace in fig.data}
    assert set(by_name) == {"grid", "hp", "load"}
    assert np.all(np.asarray(by_name["grid"].y) > 0)
    assert np.all(np.asarray(by_name["load"].y) < 0)
    assert list(by_name["grid"].x) == list(range(6, 18))
    assert by_name["hp"].line.color == CATEGORICAL[1]  # scenario order, not plotting order
    assert fig.layout.hovermode == "x unified"


def test_dispatch_storage_both_sides_and_folding() -> None:
    flows = _flows([f"load{i}" for i in range(10)])
    extra = pd.DataFrame(
        [(t, "battery->el", "battery", "el", "electricity", 5.0) for t in range(24)]
        + [(t, "el->battery", "el", "battery", "electricity", 3.0) for t in range(24)],
        columns=flows.columns,
    )
    fig = dispatch_figure(pd.concat([flows, extra]), "el")
    names = [trace.name for trace in fig.data]
    assert "battery (entrega)" in names
    assert "battery (toma)" in names
    assert OTHER in names
    assert len({n.split(" (")[0] for n in names} - {OTHER}) <= len(CATEGORICAL) - 1


def test_storage_capacities_costs_and_slack_figures() -> None:
    storage = pd.DataFrame(
        {
            "t": [0, 1, 0, 1],
            "storage_id": ["bat", "bat", "tes", "tes"],
            "energy_MWh": [1.0, 2.0, 3.0, 4.0],
            "charge_MW": 0.0,
            "discharge_MW": 0.0,
        }
    )
    assert [t.name for t in storage_figure(storage, hours=2).data] == ["bat", "tes"]

    caps = pd.DataFrame(
        {
            "component_id": ["pv", "bat"],
            "flow_id": ["pv->el", None],
            "unit": ["MW", "MWh"],
            "existing": [0.2, 0.0],
            "new": [1.0, 5.0],
            "total": [1.2, 5.0],
            "installed": [True, True],
        }
    )
    fig = capacities_figure(caps, unit="MW")
    assert [t.name for t in fig.data] == ["Existente", "Nueva"]
    assert list(fig.data[1].y) == ["pv->el"]
    assert list(capacities_figure(caps, unit="MWh").data[0].y) == ["bat"]

    costs = pd.DataFrame(
        {
            "component_id": ["pv", "pv", "grid_export"],
            "cost_type": ["capex", "fom", "var"],
            "value_EUR": [100.0, 10.0, -50.0],
        }
    )
    fig = costs_figure(costs)
    assert [t.name for t in fig.data] == ["CAPEX", "O&M fijo", "Variable"]
    assert fig.layout.barmode == "relative"

    slack = pd.DataFrame(
        {"t": [3, 4], "bus": ["el", "el"], "kind": ["shortage", "shortage"], "value_MW": [1.0, 2.0]}
    )
    assert [t.name for t in slack_figure(slack).data] == ["el · déficit"]
