"""Ejecutar: validar y lanzar en segundo plano el escenario seleccionado y sus casos de
variabilidad (o, en avanzado, variantes y barridos); estado, log en vivo, cancelar e historial."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st
from branding import BACKGROUND
from ui_state import (
    PAGE_FILES,
    RUN_KEY,
    job_manager,
    nav_footer,
    page_header,
    require_project,
    require_scenario,
    require_step,
    status_label,
    step_banner,
    steps,
)

from milp_energy import api

ACTIVE_KEY = "active_runs"
BATCH_KEY = "run_batch"
#: Fingerprint of the inputs that passed «Validar» (per scenario path) and the last report.
VALIDATED_KEY = "validated"
REPORT_KEY = "validation_report"
INFEASIBLE_HELP = (
    "El modelo no tiene solución con estas condiciones. La ejecución se ha repetido con "
    "holguras para localizar el problema: en Resultados › Holguras verás qué bus y qué horas "
    "carecen de energía. Revisa capacidades máximas, topes de CO₂, presupuesto o autosuficiencia."
)

project = require_project()
require_step("ejecutar")
path, entry = require_scenario(project)
manager = job_manager(str(project))
page_header("ejecutar", "Ejecutar", scenario=entry)
step_banner(steps()["ejecutar"])


def show_report(report: api.ValidationReport) -> None:
    if report.ok:
        st.success(f"Escenario válido ({len(report.warnings)} aviso(s)).")
    else:
        st.error(f"Escenario NO válido: {len(report.errors)} error(es).")
    for error in report.errors:
        st.markdown(f"- :red[**Error:**] {error}")
    for warning in report.warnings:
        st.markdown(f"- :orange[**Aviso:**] {warning}")


def launch(run_ids: list[str], what: str) -> None:
    st.session_state[RUN_KEY] = run_ids[-1]
    st.session_state[BATCH_KEY] = run_ids
    st.success(f"{what}: {len(run_ids)} ejecución(es) en cola; se resuelven una tras otra.")


st.subheader(f"Escenario «{entry.title}»")
st.caption(
    "Se optimiza con toda su configuración: consumos, tecnologías, parámetros técnicos y "
    "económicos, restricciones y la duración del proyecto."
)
fingerprint = api.scenario_fingerprint(path)
validated_key = f"{VALIDATED_KEY}:{path}"
c1, c2, _ = st.columns([1, 2, 2])
if c1.button("Validar", icon=":material/fact_check:"):
    report = api.validate_scenario_file(path)
    st.session_state[REPORT_KEY] = {"fingerprint": fingerprint, "report": report}
    if report.ok:
        st.session_state[validated_key] = fingerprint
    else:
        st.session_state.pop(validated_key, None)
last = st.session_state.get(REPORT_KEY)
if isinstance(last, dict) and last.get("fingerprint") == fingerprint:
    show_report(last["report"])
validated = st.session_state.get(validated_key) == fingerprint
if not validated:
    stale = validated_key in st.session_state
    st.caption(
        ":orange[:material/lock: "
        + (
            "Los datos han cambiado desde la última validación: valídalos de nuevo para lanzar."
            if stale
            else "Valida los datos antes de lanzar la optimización."
        )
        + "]"
    )
if c2.button(
    "Lanzar optimización",
    type="primary",
    icon=":material/play_arrow:",
    disabled=not validated,
):
    try:
        launch([api.submit_run(path, manager)], f"Escenario «{entry.title}»")
    except api.ScenarioValidationError as exc:
        st.error("El escenario no es válido; no se ha lanzado:")
        for problem in exc.problems:
            st.markdown(f"- {problem}")

cases = api.variability_cases(path)
st.subheader("Casos de variabilidad")
if not cases:
    st.caption("No hay casos. Se definen en el paso «Variabilidad» (opcional).")
else:
    chosen = st.multiselect(
        "Casos a ejecutar",
        [v.name for v in cases],
        default=[v.name for v in cases],
        format_func={v.name: v.title for v in cases}.__getitem__,
    )
    if st.button(
        f"Lanzar {len(chosen)} caso(s)",
        icon=":material/stacked_line_chart:",
        disabled=not chosen or not validated,
        help=None if validated else "Valida antes los datos del escenario.",
    ):
        try:
            launch(api.submit_variability(path, manager, chosen), "Variabilidad")
        except (api.ScenarioValidationError, api.MilpEnergyError) as exc:
            st.error("No se ha lanzado ningún caso:")
            for problem in getattr(exc, "problems", [str(exc)]):
                st.markdown(f"- {problem}")

with st.expander("Avanzado: variantes y barridos", icon=":material/science:"):
    derived = [
        p
        for p in [*api.list_variants(project), *api.list_sweeps(project)]
        if api.derived_base(p) == path.resolve()
    ]
    if not derived:
        st.caption("Este escenario no tiene variantes ni barridos (se crean en «Variabilidad»).")
    else:
        target = st.selectbox("Variante o barrido", derived, format_func=lambda p: p.stem)
        is_sweep = target in api.list_sweeps(project)
        if st.button(
            "Lanzar", icon=":material/play_arrow:", key="launch-derived", disabled=not validated
        ):
            try:
                ids = (
                    api.submit_sweep(target, manager)
                    if is_sweep
                    else [api.submit_run(target, manager)]
                )
                launch(ids, target.stem)
            except api.ScenarioValidationError as exc:
                for problem in exc.problems:
                    st.markdown(f"- {problem}")


def waiting_banner(active: list[str]) -> None:
    """Brand background while the solver works, with the progress of the batch launched here."""
    with st.container(horizontal_alignment="center"):
        if BACKGROUND.is_file():
            st.image(str(BACKGROUND), width=560, alt="MILP Energy: optimización en curso")
        batch = [r for r in st.session_state.get(BATCH_KEY, []) if isinstance(r, str)]
        if len(batch) > 1 and any(r in active for r in batch):
            done = sum(r not in active for r in batch)
            st.progress(
                done / len(batch), text=f"{done} de {len(batch)} ejecuciones terminadas", width=560
            )
        else:
            st.caption(f"Optimizando… {len(active)} ejecución(es) en curso o en cola.")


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
    waiting_banner(active)
    records = {r.run_id: r for r in api.list_runs(project, limit=200)}
    for run_id in active:
        record = records.get(run_id)
        label = status_label(str(record.status)) if record else "—"
        cols = st.columns([3, 2, 2])
        what = Path(record.scenario).stem if record else ""
        variant = f" · {record.variant}" if record and record.variant else ""
        cols[0].markdown(f"**{what}**{variant}  \n`{run_id}`")
        cols[1].markdown(label)
        if cols[2].button("Cancelar", key=f"cancel-{run_id}", icon=":material/stop_circle:"):
            api.cancel_run(manager, run_id)
            st.rerun(scope="fragment")
    with st.expander(f"Log de {active[0]}", expanded=True):
        st.code(api.read_run_log(project, active[0]) or "(sin salida todavía)", language=None)


live_runs()

st.subheader("Historial del escenario")
runs = api.scenario_runs(project, entry.id) + api.variability_runs(project, entry.id)
runs.sort(key=lambda r: r.created_at, reverse=True)
if not runs:
    st.caption("Todavía no hay ejecuciones de este escenario.")
else:
    last = runs[0]
    if str(last.status) == "infeasible" or str(last.status) == "succeeded_with_slack":
        st.warning(INFEASIBLE_HELP, icon=":material/warning:")
    elif str(last.status) in ("failed", "timeout"):
        reason = last.message or status_label(str(last.status))
        st.error(f"La última ejecución ha terminado mal: {reason}")
    table = pd.DataFrame(
        {
            "run_id": [r.run_id for r in runs],
            "tipo": ["variabilidad" if r.variant else "escenario" for r in runs],
            "caso": [r.variant or "" for r in runs],
            "estado": [status_label(str(r.status)) for r in runs],
            "objetivo (EUR)": [r.objective for r in runs],
            "gap": [r.mip_gap for r in runs],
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
    if finished and st.button("Ver resultados", icon=":material/insights:"):
        st.session_state[RUN_KEY] = finished[0]
        st.switch_page(PAGE_FILES["resultados"])

nav_footer("ejecutar")
