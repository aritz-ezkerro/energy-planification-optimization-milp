"""Figures comparing several runs (Comparar page, UC-7). Pure functions over the tables of
``api.compare_runs``.

Each run is an entity with a fixed hue in the order given by ``labels`` (at most eight runs,
enforced by the page); cost types keep the colours of ``costs_figure``. One y-axis per chart.
"""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd
import plotly.graph_objects as go

from milp_energy.viz.figures import COST_TYPES_ES, OTHER_COLOR, SURFACE, _layout, color_map


def _tick(label: str) -> str:
    """Run label on two lines ("precio_co2 · co2_price=50 EUR/t"), so ticks stay horizontal."""
    return label.replace(" · ", "<br>", 1)


def comparison_bar_figure(
    values: pd.Series, labels: Mapping[str, str], *, title: str, unit: str, dark: bool = False
) -> go.Figure:
    """One KPI across runs: a bar per run (index ``run_id``), coloured by run."""
    colors = color_map(labels.values(), dark=dark)
    names = [labels.get(str(i), str(i)) for i in values.index]
    fig = go.Figure(
        go.Bar(
            x=[_tick(n) for n in names],
            y=values.to_numpy(dtype=float),
            marker={
                "color": [colors.get(n, OTHER_COLOR) for n in names],
                "line": {"width": 2, "color": SURFACE[dark]},
            },
            hovertemplate=f"%{{x}}: %{{y:,.4g}} {unit}<extra></extra>",
        )
    )
    fig.update_layout(showlegend=False, bargap=0.4)
    fig.update_xaxes(tickangle=0)
    return _layout(fig, title, unit)


def comparison_costs_figure(
    costs: pd.DataFrame, labels: Mapping[str, str], *, dark: bool = False
) -> go.Figure:
    """Annualised cost of each run, stacked by type (EUR/a; export revenue below zero)."""
    present = set(costs["cost_type"])
    colors = color_map(COST_TYPES_ES.values(), dark=dark)
    order = list(labels)
    fig = go.Figure()
    for cost_type, name in COST_TYPES_ES.items():
        if cost_type not in present:
            continue
        rows = costs[costs["cost_type"] == cost_type].groupby("run_id")["value_EUR_per_a"].sum()
        rows = rows.reindex(order).fillna(0.0)
        fig.add_trace(
            go.Bar(
                x=[_tick(labels[r]) for r in order],
                y=rows.to_numpy(),
                name=name,
                marker={"color": colors[name], "line": {"width": 2, "color": SURFACE[dark]}},
                hovertemplate=f"%{{x}}: %{{y:,.0f}} EUR/a<extra>{name}</extra>",
            )
        )
    fig.update_layout(barmode="relative", bargap=0.4)
    fig.update_xaxes(tickangle=0)
    return _layout(fig, "Coste anualizado por tipo", "EUR/a")


def comparison_capacities_figure(
    capacities: pd.DataFrame, labels: Mapping[str, str], *, unit: str = "MW", dark: bool = False
) -> go.Figure:
    """Installed capacity per component (``unit``: MW or MWh), one bar per run."""
    rows = capacities[capacities["unit"] == unit]
    components = list(dict.fromkeys(rows["component_id"]))
    colors = color_map(labels.values(), dark=dark)
    fig = go.Figure()
    for run_id, name in labels.items():
        values = rows[rows["run_id"] == run_id].set_index("component_id")["total"]
        values = values.reindex(components).fillna(0.0)
        fig.add_trace(
            go.Bar(
                x=components,
                y=values.to_numpy(),
                name=name,
                marker={"color": colors[name], "line": {"width": 2, "color": SURFACE[dark]}},
                hovertemplate=f"%{{x}}: %{{y:.3f}} {unit}<extra>{name}</extra>",
            )
        )
    fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.05)
    title = "Capacidad instalada (potencia)" if unit == "MW" else "Capacidad instalada (energía)"
    return _layout(fig, title, unit)


def tradeoff_figure(
    kpis: pd.DataFrame, labels: Mapping[str, str], *, dark: bool = False
) -> go.Figure:
    """Annualised cost against emissions, one labelled point per run (cost-CO2 trade-off)."""
    colors = color_map(labels.values(), dark=dark)
    points = kpis[["co2_t_per_a", "cost_EUR_per_a"]].astype(float).to_dict("index")
    fig = go.Figure()
    for run_id, name in labels.items():
        if run_id not in points:
            continue
        co2, cost = points[run_id]["co2_t_per_a"], points[run_id]["cost_EUR_per_a"]
        fig.add_trace(
            go.Scatter(
                x=[co2],
                y=[cost],
                name=name,
                mode="markers+text",
                text=[name],
                textposition="top center",
                marker={
                    "size": 12,
                    "color": colors[name],
                    "line": {"width": 2, "color": SURFACE[dark]},
                },
                hovertemplate=(f"{name}<br>%{{x:,.1f}} tCO₂/a<br>%{{y:,.0f}} EUR/a<extra></extra>"),
            )
        )
    fig.update_layout(showlegend=False)
    return _layout(fig, "Coste frente a emisiones", "EUR/a", "tCO₂/a")
