"""Pure Plotly figures built from persisted run tables (docs/ARCHITECTURE.md §2, rule 3).

Colour rules (dataviz method): categorical hues assigned in a fixed order to the entity (a
component keeps its colour within a chart whatever the window shown), at most eight hues with
the rest folded into "Otros"; light and dark steps selected for each surface; one y-axis per
chart; units in the axis titles; legend below the plot; hover tooltips on every mark.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

import pandas as pd
import plotly.graph_objects as go

#: Validated categorical palette, fixed order (never cycled): light and dark steps.
CATEGORICAL = (
    "#2a78d6",
    "#eb6834",
    "#1baf7a",
    "#eda100",
    "#e87ba4",
    "#008300",
    "#6250d6",
    "#e34948",
)
CATEGORICAL_DARK = (
    "#3987e5",
    "#d95926",
    "#199e70",
    "#c98500",
    "#d55181",
    "#0ca30c",
    "#9085e9",
    "#e66767",
)
OTHER = "Otros"
OTHER_COLOR = "#898781"  # muted ink, never a series hue
SURFACE = {False: "#fcfcfb", True: "#1a1a19"}
SLACK_KINDS_ES = {"shortage": "déficit", "excess": "exceso"}
COST_TYPES_ES = {
    "capex": "CAPEX",
    "fom": "O&M fijo",
    "var": "Variable",
    "co2": "CO₂",
    "startup": "Arranques",
    "slack": "Holgura",
}


def color_map(entities: Iterable[str], *, dark: bool = False) -> dict[str, str]:
    """Fixed-order hues for up to eight entities; the rest map to the muted "Otros" colour."""
    palette = CATEGORICAL_DARK if dark else CATEGORICAL
    out: dict[str, str] = {}
    for i, name in enumerate(dict.fromkeys(entities)):
        out[name] = palette[i] if i < len(palette) else OTHER_COLOR
    out[OTHER] = OTHER_COLOR
    return out


def _layout(fig: go.Figure, title: str, y_title: str, x_title: str = "") -> go.Figure:
    fig.update_layout(
        title={"text": title, "x": 0, "xanchor": "left"},
        legend={"orientation": "h", "yanchor": "top", "y": -0.2, "x": 0, "traceorder": "normal"},
        margin={"l": 10, "r": 10, "t": 50, "b": 10},
        hoverlabel={"namelength": -1},
    )
    fig.update_yaxes(title_text=y_title, zeroline=True)
    fig.update_xaxes(title_text=x_title)
    return fig


def _entities_on_bus(flows: pd.DataFrame, bus: str, order: Sequence[str]) -> list[str]:
    present = set(flows.loc[flows["target"] == bus, "source"]) | set(
        flows.loc[flows["source"] == bus, "target"]
    )
    ordered = [c for c in order if c in present]
    return ordered + sorted(present - set(ordered))


def dispatch_figure(
    flows: pd.DataFrame,
    bus: str,
    *,
    start: int = 0,
    hours: int = 168,
    order: Sequence[str] = (),
    names: Mapping[str, str] | None = None,
    dark: bool = False,
) -> go.Figure:
    """Stacked hourly dispatch of one bus: supply above zero, consumption below (MW).

    ``flows`` is ``flows.parquet`` (long format). Each series is the component at the other
    end of a flow; a component on both sides (storage) gets "(entrega)" / "(toma)". Colours
    follow the component in ``order`` (scenario order); beyond eight components with energy
    on this bus, the smallest are folded into "Otros". ``names`` maps ids to the names shown.
    """
    names = names or {}
    window = flows[(flows["t"] >= start) & (flows["t"] < start + hours)]
    supply = window[window["target"] == bus].pivot_table(
        index="t", columns="source", values="value_MW", aggfunc="sum"
    )
    use = window[window["source"] == bus].pivot_table(
        index="t", columns="target", values="value_MW", aggfunc="sum"
    )
    sides = {
        "supply": {c: supply[c] for c in supply.columns if supply[c].abs().max() > 1e-6},
        "use": {c: -use[c] for c in use.columns if use[c].abs().max() > 1e-6},
    }
    entities = [
        e for e in _entities_on_bus(flows, bus, order) if e in sides["supply"] or e in sides["use"]
    ]
    if len(entities) > len(CATEGORICAL):
        energy = {
            e: float(sides["supply"].get(e, pd.Series(dtype=float)).abs().sum())
            + float(sides["use"].get(e, pd.Series(dtype=float)).abs().sum())
            for e in entities
        }
        kept = set(sorted(entities, key=energy.__getitem__, reverse=True)[: len(CATEGORICAL) - 1])
        for side in sides.values():
            folded = [e for e in side if e not in kept]
            if folded:
                total = sum(
                    (side.pop(e) for e in folded), start=pd.Series(0.0, index=window["t"].unique())
                )
                side[OTHER] = total
        entities = [e for e in entities if e in kept]
    colors = color_map(entities, dark=dark)
    both = set(sides["supply"]) & set(sides["use"])
    fig = go.Figure()
    for group, suffix in (("supply", " (entrega)"), ("use", " (toma)")):
        for entity, values in sides[group].items():
            name = names.get(entity, entity) + (suffix if entity in both else "")
            fig.add_trace(
                go.Scatter(
                    x=values.index,
                    y=values.to_numpy(),
                    name=name,
                    legendgroup=entity,
                    stackgroup=group,
                    mode="lines",
                    line={"width": 0.5, "color": colors.get(entity, OTHER_COLOR)},
                    hovertemplate="%{y:.3f} MW",
                )
            )
    fig.update_layout(hovermode="x unified")
    return _layout(
        fig, f"Despacho de «{names.get(bus, bus)}»", "MW (+ aporta, - consume)", "hora del año"
    )


def storage_figure(
    storage: pd.DataFrame,
    *,
    start: int = 0,
    hours: int = 168,
    names: Mapping[str, str] | None = None,
    dark: bool = False,
) -> go.Figure:
    """Energy content of each storage at the end of every step (MWh)."""
    window = storage[(storage["t"] >= start) & (storage["t"] < start + hours)]
    ids = list(dict.fromkeys(storage["storage_id"]))
    colors = color_map(ids, dark=dark)
    fig = go.Figure()
    for sid in ids:
        rows = window[window["storage_id"] == sid]
        fig.add_trace(
            go.Scatter(
                x=rows["t"],
                y=rows["energy_MWh"],
                name=(names or {}).get(sid, sid),
                mode="lines",
                line={"width": 2, "color": colors.get(sid, OTHER_COLOR)},
                hovertemplate="%{y:.3f} MWh",
            )
        )
    fig.update_layout(hovermode="x unified")
    return _layout(fig, "Estado de carga", "MWh", "hora del año")


def capacities_figure(
    capacities: pd.DataFrame, *, unit: str = "MW", dark: bool = False
) -> go.Figure:
    """Existing and new capacity per flow (one unit per chart: MW or MWh)."""
    rows = capacities[capacities["unit"] == unit].copy()
    rows["label"] = rows["flow_id"].fillna(rows["component_id"]).astype(str)
    rows = rows.sort_values("total")
    colors = color_map(["Existente", "Nueva"], dark=dark)
    fig = go.Figure()
    for column, name in (("existing", "Existente"), ("new", "Nueva")):
        fig.add_trace(
            go.Bar(
                y=rows["label"],
                x=rows[column],
                name=name,
                orientation="h",
                marker={"color": colors[name], "line": {"width": 2, "color": SURFACE[dark]}},
                hovertemplate=f"%{{y}}: %{{x:.3f}} {unit}<extra>{name}</extra>",
            )
        )
    fig.update_layout(barmode="stack", bargap=0.35)
    title = "Capacidades (potencia)" if unit == "MW" else "Capacidades (energía)"
    return _layout(fig, title, "", unit)


def costs_figure(costs: pd.DataFrame, *, dark: bool = False) -> go.Figure:
    """Costs by component, stacked by type (EUR over the horizon; export revenue negative)."""
    present = set(costs["cost_type"])
    colors = color_map(COST_TYPES_ES.values(), dark=dark)
    totals = costs.groupby("component_id")["value_EUR"].sum().sort_values()
    fig = go.Figure()
    for cost_type, name in COST_TYPES_ES.items():
        if cost_type not in present:
            continue
        rows = costs[costs["cost_type"] == cost_type].set_index("component_id")["value_EUR"]
        rows = rows.reindex(totals.index).fillna(0.0)
        fig.add_trace(
            go.Bar(
                y=rows.index,
                x=rows.to_numpy(),
                name=name,
                orientation="h",
                marker={"color": colors[name], "line": {"width": 2, "color": SURFACE[dark]}},
                hovertemplate=f"%{{y}}: %{{x:,.0f}} EUR<extra>{name}</extra>",
            )
        )
    fig.update_layout(barmode="relative", bargap=0.35)
    return _layout(fig, "Costes por componente", "", "EUR")


def slack_figure(
    slack: pd.DataFrame, *, names: Mapping[str, str] | None = None, dark: bool = False
) -> go.Figure:
    """UC-8: slack power per hour, by bus and kind (MW)."""
    buses = slack["bus"].map(lambda b: (names or {}).get(b, b))
    slack = slack.assign(series=buses + " · " + slack["kind"].map(SLACK_KINDS_ES))
    series = sorted(slack["series"].unique())
    colors = color_map(series, dark=dark)
    fig = go.Figure()
    for name in series:
        rows = slack[slack["series"] == name]
        fig.add_trace(
            go.Bar(
                x=rows["t"],
                y=rows["value_MW"],
                name=name,
                marker={"color": colors[name]},
                hovertemplate="hora %{x}: %{y:.3f} MW<extra>" + name + "</extra>",
            )
        )
    fig.update_layout(barmode="stack")
    return _layout(fig, "Holguras por hora (energía no física)", "MW", "hora del año")


#: Sequential ramp (blue, step 100 -> 700). On a dark surface it is reversed so that low values
#: recede toward the surface.
SEQUENTIAL = (
    "#cde2fb",
    "#b7d3f6",
    "#9ec5f4",
    "#86b6ef",
    "#6da7ec",
    "#5598e7",
    "#3987e5",
    "#2a78d6",
    "#256abf",
    "#1c5cab",
    "#184f95",
    "#104281",
    "#0d366b",
)


def timeseries_figure(
    values: pd.Series, *, unit: str, start: int = 0, hours: int = 168, dark: bool = False
) -> go.Figure:
    """One column of a time-series table over a window of hours (single series, single axis)."""
    window = values.iloc[start : start + hours]
    fig = go.Figure(
        go.Scatter(
            x=window.index,
            y=window.to_numpy(),
            name=str(values.name),
            mode="lines",
            line={"width": 2, "color": color_map([str(values.name)], dark=dark)[str(values.name)]},
            hovertemplate=f"hora %{{x}}: %{{y:.4g}} {unit}<extra></extra>",
        )
    )
    fig.update_layout(hovermode="x unified", showlegend=False)
    return _layout(fig, f"{values.name} [{unit}]", unit, "hora")


def heatmap_figure(values: pd.Series, *, unit: str, dark: bool = False) -> go.Figure:
    """Day x hour heatmap of an hourly series (sequential one-hue ramp)."""
    n = (len(values) // 24) * 24
    grid = values.iloc[:n].to_numpy().reshape(-1, 24)
    ramp = SEQUENTIAL[::-1] if dark else SEQUENTIAL
    scale = [[i / (len(ramp) - 1), c] for i, c in enumerate(ramp)]
    fig = go.Figure(
        go.Heatmap(
            z=grid.T,
            x=list(range(1, grid.shape[0] + 1)),
            y=list(range(24)),
            colorscale=scale,
            colorbar={"title": {"text": unit}},
            hovertemplate=f"día %{{x}}, hora %{{y}}: %{{z:.4g}} {unit}<extra></extra>",
        )
    )
    fig.update_yaxes(autorange="reversed", dtick=6)
    return _layout(fig, f"{values.name}: día x hora", "hora del día", "día del año")
