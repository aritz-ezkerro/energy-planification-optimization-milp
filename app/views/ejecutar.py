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
    SOLVER_OPEN_KEY,
    job_manager,
    nav_footer,
    page_header,
    plural,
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
NOT_PHYSICAL_HELP = (
    "El modelo no tenía solución con estas condiciones y se ha resuelto con holguras para "
    "localizar el problema: la solución **no es física**. En Resultados › Holguras verás qué "
    "bus y qué horas carecen (o tienen de más) energía. Revisa capacidades máximas, topes de "
    "CO₂, presupuesto o autosuficiencia."
)
INFEASIBLE_RETRIED_HELP = (
    "El modelo no tiene solución ni siquiera con holguras en todos los buses, así que la causa "
    "no es el balance de energía. Revisa el tope de CO₂, los tamaños mínimos, las cargas "
    "mínimas o los límites de arranques."
)
INFEASIBLE_NO_RETRY_HELP = (
    "El modelo no tiene solución con estas condiciones. Para ver qué bus y qué horas carecen "
    "de energía, activa «Reintentar con holgura si es infactible» en Restricciones › Opciones "
    "del solver y vuelve a lanzarlo."
)

project = require_project()
page_header("ejecutar", "Validación y lanzamiento de la optimización en segundo plano.")
require_step("ejecutar")
path, entry = require_scenario(project)
manager = job_manager(str(project))
step_banner(steps()["ejecutar"])


@st.cache_data(show_spinner="Validando el escenario…", max_entries=16)
def validation(scenario: str, fingerprint: str) -> api.ValidationReport:
    """Validation of the scenario as its inputs are now (ADR 0009 §11): it is redone, on
    entering the page, whenever the fingerprint of the inputs changes."""
    return api.validate_scenario_file(Path(scenario))


def show_report(report: api.ValidationReport) -> None:
    warnings = plural(len(report.warnings), "aviso")
    if report.ok:
        st.success(
            f"Datos validados: el escenario es válido ({warnings}).", icon=":material/check:"
        )
    else:
        st.error(
            f"El escenario no es válido ({plural(len(report.errors), 'error', 'errores')}): "
            "corrígelo antes de lanzar.",
            icon=":material/error:",
        )
    if not report.errors and not report.warnings:
        return
    with st.expander("Detalle de la validación", expanded=not report.ok):
        for error in report.errors:
            st.markdown(f"- :red[**Error:**] {error}")
        for warning in report.warnings:
            st.markdown(f"- :orange[**Aviso:**] {warning}")


def launch(run_ids: list[str], what: str) -> None:
    st.session_state[RUN_KEY] = run_ids[-1]
    st.session_state[BATCH_KEY] = run_ids
    st.success(
        f"{what}: {plural(len(run_ids), 'ejecución', 'ejecuciones')} en cola; se resuelven "
        "una tras otra."
    )


st.subheader(f"Escenario «{entry.title}»")
st.caption(
    "Se optimiza con toda su configuración: consumos, tecnologías, parámetros técnicos y "
    "económicos, restricciones y la duración del proyecto. Los datos se validan al entrar en "
    "esta página y cada vez que cambian."
)
report = validation(str(path), api.scenario_fingerprint(path))
show_report(report)
validated = report.ok
if st.button(
    "Lanzar optimización",
    type="primary",
    icon=":material/play_arrow:",
    disabled=not validated,
    help=None if validated else "Corrige antes los errores de la validación.",
):
    try:
        launch([api.submit_run(path, manager)], f"Escenario «{entry.title}»")
    except api.ScenarioValidationError as exc:
        st.error("El escenario no es válido; no se ha lanzado:")
        for problem in exc.problems:
            st.markdown(f"- {problem}")

cases = api.variability_cases(path)
case_titles = {v.name: v.title for v in cases}
st.subheader("Casos de variabilidad")
if not cases:
    st.caption("No hay casos. Se definen en el paso «Variabilidad» (opcional).")
else:
    chosen = st.multiselect(
        "Casos a ejecutar",
        [v.name for v in cases],
        default=[v.name for v in cases],
        format_func=case_titles.__getitem__,
    )
    if st.button(
        f"Lanzar {plural(len(chosen), 'caso')}",
        icon=":material/stacked_line_chart:",
        disabled=not chosen or not validated,
        help=None if validated else "Corrige antes los errores de la validación.",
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
            st.caption(
                f"Optimizando… {plural(len(active), 'ejecución', 'ejecuciones')} "
                "en curso o en cola."
            )


scenario_titles = {e.id: e.title for e in api.list_scenario_entries(project)}


def run_title(record: api.RunRecord | None) -> str:
    """Readable name of a run: its variability case, variant or sweep point, else its scenario."""
    if record is None:
        return "—"
    if record.variant:
        return case_titles.get(record.variant, record.variant)
    scenario = Path(record.scenario).stem
    return scenario_titles.get(scenario, scenario)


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
        cols[0].markdown(f"**{run_title(record)}**", help=f"Identificador: {run_id}")
        cols[1].markdown(label)
        if cols[2].button("Cancelar", key=f"cancel-{run_id}", icon=":material/stop_circle:"):
            api.cancel_run(manager, run_id)
            st.rerun(scope="fragment")
    first = records.get(active[0])
    with st.expander(f"Registro del solver: {run_title(first)}", expanded=True):
        st.code(api.read_run_log(project, active[0]) or "(sin salida todavía)", language=None)


live_runs()

st.subheader("Historial del escenario")
runs = api.scenario_runs(project, entry.id) + api.variability_runs(project, entry.id)
runs.sort(key=lambda r: r.created_at, reverse=True)
if not runs:
    st.caption("Todavía no hay ejecuciones de este escenario.")
else:
    # Diagnosis of the scenario's own latest run (variability cases have their own status).
    base_runs = [r for r in runs if not r.variant and r.status.finished]
    last = base_runs[0] if base_runs else None
    status = str(last.status) if last is not None else ""
    if status in ("succeeded_with_slack", "infeasible"):
        solver = dict(api.load_scenario_raw(path).get("solver") or {})
        slack = dict(solver.get("slack") or {})
        auto_retry = bool(slack.get("auto_retry", api.defaults.SOLVER_FORM["auto_retry"]))
        if status == "succeeded_with_slack":
            st.warning(NOT_PHYSICAL_HELP, icon=":material/warning:")
        elif auto_retry:
            st.error(INFEASIBLE_RETRIED_HELP, icon=":material/error:")
        else:
            st.error(INFEASIBLE_NO_RETRY_HELP, icon=":material/error:")
        if st.button("Ir a Restricciones › Opciones del solver", icon=":material/settings:"):
            st.session_state[SOLVER_OPEN_KEY] = True
            st.switch_page(PAGE_FILES["restricciones"])
    elif last is not None and status in ("failed", "timeout"):
        reason = last.message or status_label(status)
        st.error(f"La última ejecución del escenario ha terminado mal: {reason}")
    table = pd.DataFrame(
        {
            "ejecucion": [run_title(r) for r in runs],
            "tipo": ["Variabilidad" if r.variant else "Escenario" for r in runs],
            "estado": [status_label(str(r.status)) for r in runs],
            "objetivo": [r.objective for r in runs],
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
            "ejecucion": st.column_config.TextColumn("Ejecución"),
            "tipo": st.column_config.TextColumn("Tipo"),
            "estado": st.column_config.TextColumn("Estado"),
            "objetivo": st.column_config.NumberColumn("Coste objetivo (EUR)", format="%.0f"),
            "gap": st.column_config.NumberColumn("Gap", format="percent"),
            "inicio": st.column_config.TextColumn("Inicio"),
            "mensaje": st.column_config.TextColumn("Mensaje"),
        },
    )
    finished = [r.run_id for r in runs if r.status.finished]
    if finished and st.button("Ver resultados", icon=":material/insights:"):
        st.session_state[RUN_KEY] = finished[0]
        st.switch_page(PAGE_FILES["resultados"])

nav_footer("ejecutar")
