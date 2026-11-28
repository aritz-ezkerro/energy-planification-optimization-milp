"""Shared UI state: selected project, job manager and cached run data.

``st.session_state`` only holds ids (project path, run id), never model data
(docs/ARCHITECTURE.md §5). Everything else is read through ``milp_energy.api``.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import streamlit as st

from milp_energy import api

PROJECTS_DIR = Path(__file__).resolve().parents[1] / "projects"
PROJECT_KEY = "project"
RUN_KEY = "run_id"
SCENARIO_KEY = "scenario"
STATUS_ICONS = {
    api.COMPLETE: ":material/check_circle:",
    api.INCOMPLETE: ":material/error:",
    api.PENDING: ":material/radio_button_unchecked:",
}

STATUS_LABELS = {
    "queued": "En cola",
    "running": "En ejecución",
    "succeeded": "Correcta",
    "succeeded_with_slack": "Con holgura (no física)",
    "succeeded_suboptimal": "Subóptima (gap no alcanzado)",
    "infeasible": "Infactible",
    "failed": "Fallida",
    "cancelled": "Cancelada",
    "timeout": "Tiempo agotado",
}


def project_selector() -> None:
    """Sidebar: choose a project folder (the session keeps only its path)."""
    st.sidebar.header("Proyecto")
    found = api.discover_projects(PROJECTS_DIR)
    options = [str(p) for p in found]
    current = st.session_state.get(PROJECT_KEY)
    if current and current not in options:
        options.append(current)
    if not options:
        st.sidebar.info(f"No hay proyectos en {PROJECTS_DIR}. Crea uno con `milp-energy init`.")
        return
    index = options.index(current) if current in options else 0
    choice = st.sidebar.selectbox(
        "Carpeta del proyecto", options, index=index, format_func=lambda p: Path(p).name
    )
    if choice != current:
        st.session_state[PROJECT_KEY] = choice
        st.session_state.pop(RUN_KEY, None)
        st.session_state.pop(SCENARIO_KEY, None)
    st.sidebar.caption(choice)


def current_project() -> Path | None:
    value = st.session_state.get(PROJECT_KEY)
    return Path(value) if value else None


def require_project() -> Path:
    project = current_project()
    if project is None:
        st.info("Selecciona un proyecto en la barra lateral.")
        st.stop()
    assert project is not None
    return project


def current_scenario(project: Path) -> Path | None:
    """Scenario chosen in the Escenario page (session keeps its path); else the first one."""
    scenarios = api.list_scenarios(project)
    value = st.session_state.get(SCENARIO_KEY)
    if value and Path(value) in scenarios:
        return Path(value)
    return scenarios[0] if scenarios else None


def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_data(show_spinner=False, max_entries=32)
def _cached_steps(
    project: str | None, scenario: str | None, stamp: tuple[float, ...]
) -> dict[str, api.StepState]:
    return api.step_states(Path(project) if project else None, Path(scenario) if scenario else None)


def steps() -> dict[str, api.StepState]:
    """Status of every step for the current project and scenario (cached on file times)."""
    project = current_project()
    scenario = current_scenario(project) if project is not None else None
    stamp: tuple[float, ...] = ()
    if project is not None:
        files = [project / "project.yaml", project / "runs.sqlite", project / "catalog.yaml"]
        files += api.list_timeseries(project)
        if scenario is not None:
            files += [scenario, api.diagram_layout_path(scenario)]
        stamp = (*(_mtime(p) for p in files), len(files))
    return _cached_steps(
        str(project) if project else None, str(scenario) if scenario else None, stamp
    )


def require_step(key: str) -> api.StepState:
    """Stop the page when the step is locked, saying which step to complete first."""
    state = steps()[key]
    if not state.unlocked:
        blocker = next(s for s in steps().values() if s.label == state.blocked_by)
        st.warning(f"Completa «{state.blocked_by}» para continuar.", icon=":material/lock:")
        for item in blocker.missing:
            st.markdown(f"- {item}")
        st.stop()
    return state


def step_banner(state: api.StepState) -> None:
    """Status of a step at the top of its page: what is missing and what changed."""
    if state.status == api.COMPLETE:
        st.success("Paso completo.", icon=":material/check_circle:")
        return
    if state.changed:
        st.warning(
            "Este paso ha dejado de estar completo porque ha cambiado: "
            + ", ".join(f"`{c}`" for c in state.changed),
            icon=":material/history:",
        )
    label = "pendiente" if state.status == api.PENDING else "incompleto"
    with st.expander(f"Paso {label}: falta {len(state.missing)} cosa(s)", expanded=True):
        for item in state.missing:
            st.markdown(f"- {item}")


def step_navigation(pages: dict[str, Any]) -> None:
    """Sidebar links of the steps: locked steps are disabled with a tooltip."""
    st.sidebar.header("Pasos")
    for key, state in steps().items():
        page = pages[key]
        if state.unlocked:
            icon = STATUS_ICONS[state.status]
            help_text = "; ".join(state.missing[:3]) or None
        else:
            icon = ":material/lock:"
            help_text = f"Completa {state.blocked_by} para continuar"
        st.sidebar.page_link(
            page, label=state.label, icon=icon, disabled=not state.unlocked, help=help_text
        )
        if state.unlocked and state.changed and state.status != api.COMPLETE:
            st.sidebar.caption(f":orange[{state.label}: ha cambiado {', '.join(state.changed)}]")


@st.cache_resource
def job_manager(project: str) -> Any:
    """One background job manager per project, alive across reruns (owns child processes).

    It polls from its own thread, so queued runs (e.g. a sweep) keep starting while the user
    is on any page.
    """
    manager = api.job_manager(Path(project))
    manager.start_polling()
    return manager


@st.cache_data(show_spinner="Cargando resultados…")
def load_run(project: str, run_id: str) -> api.RunData:
    return api.load_run(Path(project), run_id)


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def fmt(value: Any, unit: str = "", *, digits: int = 0, percent: bool = False) -> str:
    """Spanish-style number for KPI tiles; '—' when the KPI is undefined."""
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "—"
    if percent:
        return f"{100 * float(value):.1f} %".replace(".", ",")
    text = f"{float(value):,.{digits}f}".replace(",", " ").replace(".", ",")
    return f"{text} {unit}".strip()


def is_dark() -> bool:
    """True when the viewer's Streamlit theme is dark (figures use the dark palette steps)."""
    theme = getattr(st.context, "theme", None)
    return bool(theme is not None and getattr(theme, "type", None) == "dark")
