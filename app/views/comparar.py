"""Comparar escenarios (UC-7): apartado del proyecto. Por defecto, la última ejecución válida de
cada escenario simulado, con el escenario actual como referencia del coste de abatimiento
(K-ABAT). Se pueden añadir otras ejecuciones (variabilidad, variantes, barridos)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from cells_view import power_text
from results_dashboard import comparison_html
from style import empty_state, how_it_works
from ui_state import (
    fmt,
    is_dark,
    nav_footer,
    page_header,
    require_project,
    require_step,
    status_label,
)

from milp_energy import api, viz

MAX_RUNS = 8  # one categorical hue per run
SELECT_KEY = "compare_runs"
PRESET_KEY = "compare_preset"
NONE = "—"
#: Only complete and valid runs are comparable (slack runs are not physical).
WITH_RESULTS = {"succeeded", "succeeded_suboptimal"}
#: (row label, kpis column, number format) for the comparison table.
ROWS: list[tuple[str, str, dict[str, Any]]] = [
    ("Coste anualizado (EUR/a)", "cost_EUR_per_a", {}),
    ("Coste sin el pago de CO₂ (EUR/a)", "cost_ex_co2_EUR_per_a", {}),
    ("Δ coste sin CO₂ frente a la referencia (EUR/a)", "delta_cost", {}),
    ("Emisiones (tCO₂/a)", "co2_t_per_a", {"digits": 1}),
    ("Δ emisiones frente a la referencia (tCO₂/a)", "delta_co2", {"digits": 1}),
    ("Coste de abatimiento (EUR/tCO₂)", "abatement_EUR_per_t", {"digits": 1}),
    ("LCOE (EUR/MWh)", "lcoe_EUR_per_MWh", {"digits": 1}),
    ("LCOH (EUR/MWh)", "lcoh_EUR_per_MWh", {"digits": 1}),
    ("Autoconsumo", "self_consumption", {"percent": True}),
    ("Autosuficiencia", "self_sufficiency", {"percent": True}),
    ("Parte renovable", "renewable_share", {"percent": True}),
    ("Vertido renovable (MWh/a)", "curtailment_MWh", {"digits": 2}),
]
#: Rows about how the solver did, folded under «Detalles del solver».
SOLVER_ROWS: list[tuple[str, str, dict[str, Any]]] = [
    ("Holgura (MWh/a)", "slack_MWh", {"digits": 2}),
    ("Gap MIP", "gap", {"percent": True}),
    ("Tiempo de resolución (s)", "solve_s", {}),
]
#: KPIs offered in the single-KPI bar chart: column -> (title, unit, scale).
BAR_KPIS = {
    "cost_EUR_per_a": ("Coste anualizado", "EUR/a", 1.0),
    "co2_t_per_a": ("Emisiones", "tCO₂/a", 1.0),
    "abatement_EUR_per_t": ("Coste de abatimiento", "EUR/tCO₂", 1.0),
    "lcoe_EUR_per_MWh": ("LCOE", "EUR/MWh", 1.0),
    "lcoh_EUR_per_MWh": ("LCOH", "EUR/MWh", 1.0),
    "self_consumption": ("Autoconsumo", "%", 100.0),
    "self_sufficiency": ("Autosuficiencia", "%", 100.0),
    "renewable_share": ("Parte renovable", "%", 100.0),
    "curtailment_MWh": ("Vertido renovable", "MWh/a", 1.0),
}


@st.cache_data(show_spinner="Cargando ejecuciones…")
def comparison(project: str, run_ids: tuple[str, ...]) -> api.RunComparison:
    return api.compare_runs(Path(project), list(run_ids))


@st.cache_data(show_spinner=False)
def cell_comparison(project: str, run_ids: tuple[str, ...]) -> pd.DataFrame:
    return api.compare_cells(Path(project), list(run_ids))


def cell_table(table: pd.DataFrame, labels: dict[str, str]) -> pd.DataFrame:
    """Installed equipment per cell, one column per run, as text (kW/MW by size)."""
    runs = [c for c in table.columns if c in labels]
    out = table[["section", "cell", "equipment"]].rename(
        columns={"section": "Sector", "cell": "Celda", "equipment": "Equipo"}
    )
    for run_id in runs:
        out[labels[run_id]] = [
            "—" if pd.isna(v) else power_text(float(v), str(u))
            for v, u in zip(table[run_id], table["unit"], strict=True)
        ]
    return out


@st.cache_data(show_spinner=False)
def overview(project: str, run_id: str) -> api.RunOverview:
    return api.run_overview(api.load_run(Path(project), run_id))


def short_variant(variant: str) -> str:
    """``"precio: economics.co2_price=50 EUR/t"`` -> ``"precio · co2_price=50 EUR/t"``."""
    if ": " not in variant or "=" not in variant:
        return variant
    name, point = variant.split(": ", 1)
    parameter, value = point.split("=", 1)
    return f"{name} · {parameter.rsplit('.', 1)[-1]}={value}"


def run_labels(records: list[Any], titles: dict[str, str], latest: set[str]) -> dict[str, str]:
    """Short unique label per run: the scenario title (its latest valid run), the variability
    case, variant or sweep point, else title · dd/mm hh:mm (input hash added on clashes)."""
    labels: dict[str, str] = {}
    for r in records:
        i = r.run_id
        scenario = Path(r.scenario)
        case = scenario.parent.parent.name == "variability"
        sid = scenario.parent.name if case else scenario.stem
        title = titles.get(sid, sid)
        if i in latest:
            labels[i] = title
        elif r.variant:
            variant = short_variant(r.variant)
            labels[i] = f"{title} · {variant}" if case else variant
        else:
            labels[i] = f"{title} · {i[6:8]}/{i[4:6]} {i[9:11]}:{i[11:13]}"
    counts = pd.Series(list(labels.values())).value_counts()
    return {i: (f"{lab} ({i[-8:]})" if counts[lab] > 1 else lab) for i, lab in labels.items()}


def sweep_runs(records: list[Any]) -> dict[str, list[str]]:
    """Sweep name -> its latest run per point, in point order (at most MAX_RUNS)."""
    out: dict[str, list[str]] = {}
    for sweep in api.list_sweeps(project):
        try:
            labels = api.sweep_run_labels(sweep)
        except api.ScenarioValidationError:
            continue
        latest: dict[str, str] = {}
        for r in records:  # newest first
            if Path(r.scenario).resolve() == sweep.resolve() and r.variant in labels:
                latest.setdefault(r.variant, r.run_id)
        ids = [latest[label] for label in labels if label in latest]
        if ids:
            out[sweep.stem] = ids[:MAX_RUNS]
    return out


def kpi_table(
    kpis: pd.DataFrame,
    labels: dict[str, str],
    rows: list[tuple[str, str, dict[str, Any]]] = ROWS,
    *,
    head: bool = True,
) -> pd.DataFrame:
    """KPIs as rows and runs as columns, formatted as text (mixed units per row)."""
    table: dict[str, list[str]] = {}
    for run_id in kpis.index:
        row = kpis.loc[run_id]
        column = (
            [
                str(row["scenario"]),
                str(row["variant"] or "—"),
                status_label(str(row["status"])),
            ]
            if head
            else []
        )
        column += [fmt(row[col], **options) for _, col, options in rows]
        table[labels[run_id]] = column
    index = (["Escenario", "Variante", "Estado"] if head else []) + [label for label, _, _ in rows]
    return pd.DataFrame(table, index=index)


project = require_project()
page_header("comparar", "Escenarios simulados del proyecto, lado a lado.")
require_step("comparar")
dark = is_dark()
how_it_works(
    "Compara los escenarios simulados del proyecto sin abrir sus resultados uno a uno. Solo "
    "aparecen ejecuciones completadas y válidas; por defecto, la última de cada escenario."
)

records = [r for r in api.list_runs(project, limit=500) if str(r.status) in WITH_RESULTS]
if not records:
    empty_state(
        "empty_compare",
        "Todavía no hay nada que comparar",
        "No hay ejecuciones válidas. Lanza alguna en la página «Ejecutar».",
        dark=is_dark(),
    )
    st.stop()
entries = api.list_scenario_entries(project)
titles = {e.id: e.title for e in entries}
latest_runs = api.scenario_latest_runs(project)
reference_id = next((e.id for e in entries if e.is_reference), None)
labels_all = run_labels(records, titles, set(latest_runs.values()))
sweeps = sweep_runs(records)
valid_ids = {r.run_id for r in records}
if SELECT_KEY in st.session_state:  # drop runs of another project or deleted since
    st.session_state[SELECT_KEY] = [i for i in st.session_state[SELECT_KEY] if i in valid_ids]
else:
    st.session_state[SELECT_KEY] = list(latest_runs.values())[:MAX_RUNS]
if sweeps:
    st.selectbox(
        "Seleccionar las ejecuciones de un barrido",
        [NONE, *sweeps],
        key=PRESET_KEY,
        on_change=lambda: st.session_state.__setitem__(
            SELECT_KEY, sweeps.get(st.session_state[PRESET_KEY], st.session_state[SELECT_KEY])
        ),
        help="La última ejecución de cada punto, en el orden del barrido.",
    )
selected = st.multiselect(
    "Escenarios y ejecuciones a comparar",
    [r.run_id for r in records],
    format_func=labels_all.__getitem__,
    max_selections=MAX_RUNS,
    key=SELECT_KEY,
    help=f"Hasta {MAX_RUNS} ejecuciones con resultados.",
)
if not selected:
    st.info("Elige al menos una ejecución.")
    st.stop()

data = comparison(str(project), tuple(selected))
for run_id in data.skipped:
    st.warning(f"{labels_all[run_id]}: no tiene resultados y se omite.")
kpis = data.kpis.copy()
if kpis.empty:
    st.stop()
labels = {i: labels_all[i] for i in kpis.index}
reference_run = latest_runs.get(reference_id or "")
options = list(kpis.index)
reference = st.selectbox(
    "Referencia para el coste de abatimiento",
    options,
    index=options.index(reference_run) if reference_run in options else 0,
    format_func=labels.__getitem__,
    help=(
        "K-ABAT = (coste sin CO₂ - el de la referencia) / (emisiones de la referencia - "
        "emisiones). Se excluye el pago por CO₂ para comparar ejecuciones con precios distintos."
    ),
)
kpis["delta_cost"] = kpis["cost_ex_co2_EUR_per_a"] - kpis.at[reference, "cost_ex_co2_EUR_per_a"]
kpis["delta_co2"] = kpis["co2_t_per_a"] - kpis.at[reference, "co2_t_per_a"]
kpis["abatement_EUR_per_t"] = api.abatement_costs(kpis, reference)

non_physical = [labels[i] for i in kpis.index if kpis.at[i, "status"] == "succeeded_with_slack"]
if non_physical:
    st.warning(
        "Usan holgura (solución NO física): " + ", ".join(non_physical),
        icon=":material/warning:",
    )

overviews = {i: overview(str(project), i) for i in kpis.index}
kpis["renewable_share"] = pd.Series(
    {i: o.renewable_share for i, o in overviews.items()}, dtype=float
)

st.subheader("Parámetros clave")
st.html(comparison_html({labels[i]: o for i, o in overviews.items()}, labels[reference]))
share = fmt(next(iter(overviews.values())).grid_renewable_share, percent=True)
st.caption(
    "Las variaciones de coste y emisiones son frente a la referencia elegida. La parte "
    f"renovable cuenta la compra a la red como {share} renovable."
)

st.subheader("Detalle")
st.dataframe(kpi_table(kpis, labels), width="stretch")
with st.expander("Detalles del solver", icon=":material/settings:"):
    st.dataframe(kpi_table(kpis, labels, SOLVER_ROWS, head=False), width="stretch")
st.caption(
    "El coste de abatimiento queda vacío para la referencia y para las ejecuciones que no "
    "reducen emisiones respecto a ella."
)
st.download_button(
    "Descargar tabla (CSV)",
    kpis.assign(label=pd.Series(labels)).to_csv().encode("utf-8"),
    file_name="comparacion.csv",
    mime="text/csv",
    icon=":material/download:",
)

tabs = st.tabs(["Coste y emisiones", "Capacidades", "Por celda", "Un KPI"])
with tabs[0]:
    st.plotly_chart(viz.tradeoff_figure(kpis, labels, dark=dark), width="stretch")
    st.plotly_chart(viz.comparison_costs_figure(data.costs, labels, dark=dark), width="stretch")
with tabs[1]:
    caps = data.capacities
    if caps.empty:
        st.info("Ninguna de las ejecuciones tiene capacidades que mostrar.")
    for unit in ("MW", "MWh"):
        if (caps["unit"] == unit).any():
            st.plotly_chart(
                viz.comparison_capacities_figure(caps, labels, unit=unit, dark=dark),
                width="stretch",
            )
with tabs[2]:
    by_cell = cell_comparison(str(project), tuple(kpis.index))
    if by_cell.empty:
        st.info("Ninguna de las ejecuciones tiene equipos instalados que mostrar.")
    else:
        st.caption(
            "Capacidad total instalada (existente + nueva) de cada equipo en cada celda; «—» si "
            "la ejecución no lo tiene. Los equipos comunes y externos van en su propia sección. "
            "Las filas se identifican por el nombre de la celda: una entidad renombrada entre "
            "ejecuciones aparece en dos filas."
        )
        st.dataframe(cell_table(by_cell, labels), hide_index=True, width="stretch")
with tabs[3]:
    column = st.selectbox(
        "KPI", list(BAR_KPIS), format_func=lambda c: f"{BAR_KPIS[c][0]} ({BAR_KPIS[c][1]})"
    )
    title, unit, scale = BAR_KPIS[column]
    values = kpis[column].astype(float) * scale
    st.plotly_chart(
        viz.comparison_bar_figure(values, labels, title=title, unit=unit, dark=dark),
        width="stretch",
    )

nav_footer("comparar")
