"""Resultados del escenario seleccionado y, si hay casos ejecutados, resultados de variabilidad
(cada caso por separado y comparado con el resultado base)."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st
from results_dashboard import header_html
from run_view import block_names, render_run
from style import empty_state
from ui_state import (
    RUN_KEY,
    current_entry,
    current_project,
    fmt,
    is_dark,
    load_run,
    nav_footer,
    require_project,
    require_scenario,
    require_step,
    status_label,
    steps,
)

from milp_energy import api

WITH_RESULTS = {"succeeded", "succeeded_with_slack", "succeeded_suboptimal"}
#: (label, kpis column, format options) of the variability table.
ROWS = [
    ("Coste anualizado (EUR/a)", "cost_EUR_per_a", {}),
    ("Coste sin CO₂ (EUR/a)", "cost_ex_co2_EUR_per_a", {}),
    ("Emisiones (tCO₂/a)", "co2_t_per_a", {"digits": 1}),
    ("LCOE (EUR/MWh)", "lcoe_EUR_per_MWh", {"digits": 1}),
    ("LCOH (EUR/MWh)", "lcoh_EUR_per_MWh", {"digits": 1}),
    ("Autosuficiencia", "self_sufficiency", {"percent": True}),
    ("Autoconsumo", "self_consumption", {"percent": True}),
]


def page_title(scenario: str | None, context: str = "") -> str:
    """«Resultados · paso n de m», «escenario · proyecto» and a line of context."""
    keys = [key for key, _ in api.STEPS]
    eyebrow = f"Resultados · paso {keys.index('resultados') + 1} de {len(keys)}"
    names = [scenario] if scenario else []
    folder = current_project()
    if folder is not None:
        try:
            names.append(api.read_settings(folder).name)
        except api.MilpEnergyError:
            names.append(folder.name)
    return header_html(eyebrow, " · ".join(names) or "Resultados", context)


header = st.empty()
selected = current_project()
current = current_entry(selected) if selected is not None else None
header.html(page_title(current.title if current else None))
project = require_project()
require_step("resultados")
path, entry = require_scenario(project)
names = block_names(path)
if steps()["resultados"].status != api.COMPLETE:
    st.warning(
        "Este escenario aún no tiene una ejecución válida: "
        + "; ".join(steps()["resultados"].missing),
        icon=":material/hourglass_empty:",
    )

base_runs = [r for r in api.scenario_runs(project, entry.id) if r.status.finished]
var_runs = [r for r in api.variability_runs(project, entry.id) if str(r.status) in WITH_RESULTS]
sections = ["Resultados del escenario"]
if var_runs:
    sections.append("Resultados de variabilidad")
section = sections[0]
if var_runs:
    section = (
        st.segmented_control(
            "Sección",
            sections,
            default=sections[0],
            label_visibility="collapsed",
            key="results-section",
        )
        or sections[0]
    )


def run_label(record: api.RunRecord) -> str:
    return f"{record.created_at[:16].replace('T', ' ')} · {status_label(str(record.status))}"


if section == "Resultados del escenario":
    if not base_runs:
        empty_state(
            "empty_results",
            "Todavía no hay resultados",
            "Este escenario no tiene ejecuciones terminadas. Lánzala en «Ejecutar».",
            dark=is_dark(),
        )
    else:
        ids = [r.run_id for r in base_runs]
        current = st.session_state.get(RUN_KEY)
        labels = {r.run_id: run_label(r) for r in base_runs}
        run_id = st.selectbox(
            "Ejecución",
            ids,
            width=420,
            index=ids.index(current) if current in ids else 0,
            format_func=labels.__getitem__,
            help=f"Identificador de la ejecución elegida: {current or ids[0]}",
        )
        st.session_state[RUN_KEY] = run_id
        record = next(r for r in base_runs if r.run_id == run_id)
        summary = load_run(str(project), run_id).kpis or {}
        date = datetime.fromisoformat(record.created_at)
        parts = [f"ejecutado el {date:%d/%m/%Y a las %H:%M}"]
        if summary.get("horizon_hours"):
            parts.insert(0, f"{fmt(summary['horizon_hours'])} horas simuladas")
        if entry.is_reference:
            parts.insert(0, "escenario actual")
        header.html(page_title(entry.title, " · ".join(parts)))
        render_run(project, run_id, key="base", names=names)
else:
    latest: dict[str, str] = {}
    for r in var_runs:  # newest first
        if r.variant:
            latest.setdefault(r.variant, r.run_id)
    base = api.latest_valid(api.scenario_runs(project, entry.id))
    titles = {v.name: v.title for v in api.variability_cases(path)}
    run_ids = ([base.run_id] if base else []) + list(latest.values())
    comparison = api.compare_runs(project, run_ids)
    names = {run: name for name, run in latest.items()}
    columns = {
        run: "Resultado base" if base and run == base.run_id else titles.get(names[run], names[run])
        for run in comparison.kpis.index
    }
    st.markdown(
        "Cada caso cambia **un solo parámetro** del escenario. La tabla muestra sus KPIs y, "
        "entre paréntesis, la diferencia con el resultado base."
    )
    table: dict[str, list[str]] = {}
    for run in comparison.kpis.index:
        row = comparison.kpis.loc[run]
        cells = []
        for _, column, options in ROWS:
            text = fmt(row[column], **options)
            if base and run != base.run_id and base.run_id in comparison.kpis.index:
                ref = comparison.kpis.at[base.run_id, column]
                try:
                    delta = float(row[column]) - float(ref)
                except (TypeError, ValueError):
                    delta = float("nan")
                if pd.notna(delta):
                    sign = "+" if delta >= 0 else "−"
                    text += f" ({sign}{fmt(abs(delta), **options)})"
            cells.append(text)
        table[columns[run]] = cells
    st.dataframe(pd.DataFrame(table, index=[r[0] for r in ROWS]), width="stretch")
    if base is None:
        st.caption(":orange[El escenario no tiene una ejecución base válida con la que comparar.]")
    choice = st.selectbox(
        "Ver el detalle de",
        list(latest),
        format_func=lambda n: titles.get(n, n),
    )
    render_run(project, latest[choice], key=f"var-{choice}", names=names)

nav_footer("resultados")
