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
