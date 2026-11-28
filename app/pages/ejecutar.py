"""Ejecutar (UC-5, UC-7): validar y lanzar en segundo plano un escenario, una variante o un
barrido (una ejecución por punto); log en vivo, cancelar e historial."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st
from ui_state import RUN_KEY, job_manager, require_project, require_step, status_label

from milp_energy import api

ACTIVE_KEY = "active_runs"

project = require_project()
require_step("ejecutar")
manager = job_manager(str(project))

st.title("Ejecutar")

scenarios = api.list_scenarios(project)
variants = api.list_variants(project)
sweeps = api.list_sweeps(project)
if not scenarios:
    st.warning("El proyecto no tiene escenarios en `scenarios/`.")
    st.stop()


def file_label(path: Path) -> str:
    if path in variants:
        return f"Variante · {path.stem}"
    if path in sweeps:
        return f"Barrido · {path.stem}"
    return path.name


scenario = st.selectbox(
    "Escenario, variante o barrido",
    [*scenarios, *variants, *sweeps],
    format_func=file_label,
    help="Las variantes y los barridos se crean en la página «Escenario».",
)
points: list[str] = []
if scenario in sweeps:
    try:
        points = api.sweep_points(scenario)
    except api.ScenarioValidationError as exc:
        st.error(f"El barrido no es válido: {'; '.join(exc.problems)}")
        st.stop()
    st.caption("Puntos: " + " · ".join(points))
col_validate, col_run, _ = st.columns([2, 3, 2])

if col_validate.button("Validar", icon=":material/fact_check:"):
    report = api.validate_scenario_file(scenario)
    if report.ok:
        st.success(f"Escenario válido ({len(report.warnings)} aviso(s)).")
    else:
        st.error(f"Escenario NO válido: {len(report.errors)} error(es).")
    for error in report.errors:
        st.markdown(f"- :red[**Error:**] {error}")
    for warning in report.warnings:
        st.markdown(f"- :orange[**Aviso:**] {warning}")

launch = f"Lanzar barrido ({len(points)} ejecuciones)" if points else "Lanzar optimización"
if col_run.button(launch, type="primary", icon=":material/play_arrow:"):
    try:
        run_ids = (
            api.submit_sweep(scenario, manager) if points else [api.submit_run(scenario, manager)]
        )
    except api.ScenarioValidationError as exc:
        st.error("El escenario no es válido; no se ha lanzado:")
        for problem in exc.problems:
            st.markdown(f"- {problem}")
    else:
        st.session_state[RUN_KEY] = run_ids[-1]
        if points:
            st.success(f"{len(run_ids)} ejecuciones en cola; se resuelven una tras otra.")
        else:
            st.success(f"Ejecución {run_ids[0]} enviada.")


@st.fragment(run_every=3)
def live_runs() -> None:
    """Refreshes every 3 s: reaps finished children, shows active runs and the log tail."""
    manager.poll()
    active = manager.active()
    previous = set(st.session_state.get(ACTIVE_KEY, []))
    st.session_state[ACTIVE_KEY] = active
    if previous - set(active):
        st.rerun(scope="app")  # a run finished: refresh the history outside this fragment
    st.subheader("En curso")
    if not active:
        st.caption("No hay ejecuciones en curso.")
        return
    records = {r.run_id: r for r in api.list_runs(project, limit=200)}
    for run_id in active:
        record = records.get(run_id)
        label = status_label(str(record.status)) if record else "—"
        cols = st.columns([3, 2, 2])
        variant = f" · {record.variant}" if record and record.variant else ""
        cols[0].markdown(f"**{run_id}**{variant}")
        cols[1].markdown(label)
        if cols[2].button("Cancelar", key=f"cancel-{run_id}", icon=":material/stop_circle:"):
            api.cancel_run(manager, run_id)
            st.rerun(scope="fragment")
    with st.expander(f"Log de {active[0]}", expanded=True):
        st.code(api.read_run_log(project, active[0]) or "(sin salida todavía)", language=None)


live_runs()

st.subheader("Historial")
runs = api.list_runs(project)
if not runs:
    st.caption("Todavía no hay ejecuciones en este proyecto.")
else:
    table = pd.DataFrame(
        {
            "run_id": [r.run_id for r in runs],
            "estado": [status_label(str(r.status)) for r in runs],
            "objetivo (EUR)": [r.objective for r in runs],
            "gap": [r.mip_gap for r in runs],
            "escenario": [Path(r.scenario).name for r in runs],
            "variante": [r.variant or "" for r in runs],
            "inicio": [r.started_at for r in runs],
            "mensaje": [r.message or "" for r in runs],
        }
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "objetivo (EUR)": st.column_config.NumberColumn(format="%.0f"),
            "gap": st.column_config.NumberColumn(format="percent"),
        },
    )
    finished = [r.run_id for r in runs if r.status.finished]
    if finished:
        col_pick, col_go = st.columns([3, 1])
        chosen = col_pick.selectbox("Abrir resultados de", finished, label_visibility="collapsed")
        if col_go.button("Ver resultados", icon=":material/insights:"):
            st.session_state[RUN_KEY] = chosen
            st.switch_page("pages/resultados.py")
