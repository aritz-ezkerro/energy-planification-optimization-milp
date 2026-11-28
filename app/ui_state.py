"""Shared UI state of the guided workflow (ADR 0008): selected project and scenario, step
navigation, save status, job manager and cached run data.

``st.session_state`` only holds ids (project path, scenario id, run id), never model data
(docs/ARCHITECTURE.md §5). Everything else is read through ``milp_energy.api``.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import streamlit as st
from branding import symbol

from milp_energy import api

PROJECTS_DIR = Path(__file__).resolve().parents[1] / "projects"
PROJECT_KEY = "project"
RUN_KEY = "run_id"
SCENARIO_KEY = "scenario"
PROJECT_QUERY = "proyecto"
SCENARIO_QUERY = "escenario"
STATUS_ICONS = {
    api.COMPLETE: ":material/check_circle:",
    api.OPTIONAL: ":material/check_circle_outline:",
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
#: Page file of every step, in the order of the workflow.
PAGE_FILES = {
    "inicio": "views/inicio.py",
    "proyectos": "views/proyectos.py",
    "proyecto": "views/proyecto.py",
    "escenarios": "views/escenarios.py",
    "parametros": "views/parametros.py",
    "consumos": "views/consumos.py",
    "diseno": "views/diseno.py",
    "restricciones": "views/restricciones.py",
    "variabilidad": "views/variabilidad.py",
    "ejecutar": "views/ejecutar.py",
    "resultados": "views/resultados.py",
    "comparar": "views/comparar.py",
}
FLOW = list(PAGE_FILES)


# --- project and scenario ------------------------------------------------------------------------


def open_project(root: Path) -> None:
    """Make ``root`` the current project (migrated to schema 2) and go to its settings."""
    api.migrate_project(root)
    st.session_state[PROJECT_KEY] = str(root)
    st.session_state.pop(RUN_KEY, None)
    st.session_state.pop(SCENARIO_KEY, None)


def close_project() -> None:
    for key in (PROJECT_KEY, RUN_KEY, SCENARIO_KEY):
        st.session_state.pop(key, None)


def current_project() -> Path | None:
    """The open project; after a page reload it is recovered from the URL (``?proyecto=``)."""
    value = st.session_state.get(PROJECT_KEY)
    if not value:
        name = st.query_params.get(PROJECT_QUERY)
        folder = PROJECTS_DIR / str(name) if name else None
        if (
            folder is not None
            and folder.parent == PROJECTS_DIR
            and (folder / "project.yaml").is_file()
        ):
            st.session_state[PROJECT_KEY] = value = str(folder)
            st.session_state.setdefault(SCENARIO_KEY, st.query_params.get(SCENARIO_QUERY))
    if value and (Path(value) / "project.yaml").is_file():
        return Path(value)
    return None


def sync_url() -> None:
    """Keep the open project and scenario in the URL so that a reload keeps working on them."""
    project = current_project()
    if project is None:
        for key in (PROJECT_QUERY, SCENARIO_QUERY):
            st.query_params.pop(key, None)
        return
    st.query_params[PROJECT_QUERY] = project.name
    scenario = current_scenario_id(project)
    if scenario:
        st.query_params[SCENARIO_QUERY] = scenario


def require_project() -> Path:
    project = current_project()
    if project is None:
        st.info("Abre o crea un proyecto para continuar.", icon=":material/folder_open:")
        if st.button("Ir a «Mis proyectos»", icon=":material/folder:"):
            st.switch_page(PAGE_FILES["proyectos"])
        st.stop()
    assert project is not None
    return project


def scenario_entries(project: Path) -> list[api.ScenarioEntry]:
    try:
        return api.list_scenario_entries(project)
    except api.MilpEnergyError:
        return []


def current_scenario_id(project: Path) -> str | None:
    """Scenario chosen in «Escenarios» (session keeps its id); else the reference one."""
    entries = scenario_entries(project)
    ids = [e.id for e in entries]
    value = st.session_state.get(SCENARIO_KEY)
    if value in ids:
        return str(value)
    reference = next((e.id for e in entries if e.is_reference), None)
    return reference or (ids[0] if ids else None)


def current_scenario(project: Path) -> Path | None:
    sid = current_scenario_id(project)
    return api.scenario_file(project, sid) if sid else None


def current_entry(project: Path) -> api.ScenarioEntry | None:
    sid = current_scenario_id(project)
    return next((e for e in scenario_entries(project) if e.id == sid), None)


def require_scenario(project: Path) -> tuple[Path, api.ScenarioEntry]:
    entry = current_entry(project)
    if entry is None:
        st.info("Crea o elige un escenario en «Escenarios».", icon=":material/layers:")
        st.stop()
    assert entry is not None
    return entry.path, entry


# --- steps ---------------------------------------------------------------------------------------


def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_data(show_spinner=False, max_entries=64)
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
        files += sorted((project / "scenarios").rglob("*.yaml"))
        files += sorted((project / "timeseries").glob("*.parquet"))
        stamp = (*(_mtime(p) for p in files), len(files))
    return _cached_steps(
        str(project) if project else None, str(scenario) if scenario else None, stamp
    )


def require_step(key: str) -> api.StepState:
    """Stop the page when the step is locked, saying which step to complete first."""
    states = steps()
    state = states[key]
    if not state.unlocked:
        blocker = next((s for s in states.values() if s.label == state.blocked_by), None)
        st.warning(f"Completa «{state.blocked_by}» para continuar.", icon=":material/lock:")
        for item in blocker.missing if blocker else []:
            st.markdown(f"- {item}")
        if blocker is not None and st.button(f"Ir a «{blocker.label}»", icon=":material/undo:"):
            st.switch_page(PAGE_FILES[blocker.key])
        st.stop()
    return state


def step_banner(state: api.StepState) -> None:
    """Top of a step page: only a warning when the step stopped being complete because an
    input changed. What is missing goes, folded, at the bottom (:func:`step_status`), so the
    user first explores the page and then sees what is left."""
    if state.status in (api.COMPLETE, api.OPTIONAL) or not state.changed:
        return
    st.warning(
        "Este paso ha dejado de estar completo porque ha cambiado: "
        + ", ".join(f"`{c}`" for c in state.changed),
        icon=":material/history:",
    )


def step_status(state: api.StepState) -> None:
    """Status of a step at the bottom of its page; what is missing stays folded."""
    if state.status == api.COMPLETE:
        st.caption(":green[:material/check_circle: Paso completo.]")
        return
    if state.status == api.OPTIONAL:
        st.caption(":material/info: Paso opcional: puedes continuar sin añadir nada.")
        return
    label = "pendiente" if state.status == api.PENDING else "incompleto"
    with st.expander(
        f":orange[Paso {label}: falta {len(state.missing)} cosa(s)]",
        icon=":material/pending_actions:",
        expanded=False,
    ):
        for item in state.missing:
            st.markdown(f"- {item}")


def page_header(key: str, title: str, *, scenario: api.ScenarioEntry | None = None) -> None:
    """Title of a step page with the breadcrumb project › scenario."""
    project = current_project()
    crumbs = []
    if project is not None:
        try:
            crumbs.append(f":material/folder: {api.read_settings(project).name}")
        except api.MilpEnergyError:
            crumbs.append(project.name)
    if scenario is not None:
        badge = " · :blue-badge[actual]" if scenario.is_reference else ""
        crumbs.append(f":material/layers: {scenario.title}{badge}")
    if crumbs:
        st.caption("  ›  ".join(crumbs))
    st.title(title)


def nav_footer(key: str, *, next_label: str | None = None) -> None:
    """«Anterior» and «Siguiente» buttons; «Siguiente» needs this step to be done."""
    index = FLOW.index(key)
    previous = FLOW[index - 1] if index > 0 else None
    following = FLOW[index + 1] if index + 1 < len(FLOW) else None
    states = steps()
    st.divider()
    if key in states:
        step_status(states[key])
    left, middle, right = st.columns([1, 2, 1])
    if (
        previous is not None
        and previous != "inicio"
        and left.button("Anterior", icon=":material/arrow_back:", key=f"nav-prev-{key}")
    ):
        st.switch_page(PAGE_FILES[previous])
    if following is None:
        return
    state = states.get(key)
    blocked = state is not None and not state.done
    target = states.get(following)
    locked = target is not None and not target.unlocked
    label = next_label or f"Siguiente: {target.label if target else following.capitalize()}"
    if blocked and state is not None and state.missing:
        middle.caption("Para continuar: " + "; ".join(state.missing[:2]))
    if right.button(
        label,
        type="primary",
        icon=":material/arrow_forward:",
        disabled=blocked or locked,
        key=f"nav-next-{key}",
        width="stretch",
    ):
        st.switch_page(PAGE_FILES[following])


# --- sidebar -------------------------------------------------------------------------------------

_GROUPS: list[tuple[str, list[str]]] = [
    ("Proyecto", ["proyecto", "escenarios"]),
    (
        "Escenario",
        [
            "parametros",
            "consumos",
            "diseno",
            "restricciones",
            "variabilidad",
            "ejecutar",
            "resultados",
        ],
    ),
    ("Análisis del proyecto", ["comparar"]),
]


def sidebar(pages: dict[str, Any]) -> None:
    """Project context, scenario switcher, the steps with their status and the save status."""
    project = current_project()
    sync_url()
    with st.sidebar:
        logo = symbol("dark" if is_dark() else "light")
        if logo.is_file():
            st.logo(str(logo), size="large")
        st.page_link(pages["proyectos"], label="Mis proyectos", icon=":material/folder:")
        if project is None:
            st.caption("Abre o crea un proyecto para ver sus pasos.")
            return
        try:
            settings = api.read_settings(project)
        except api.MilpEnergyError as exc:
            st.error(str(exc))
            return
        st.markdown(f"**{settings.name}**")
        _scenario_switcher(project)
        states = steps()
        for group, keys in _GROUPS:
            entry = current_entry(project) if group == "Escenario" else None
            st.caption((f"Escenario: {entry.title}" if entry else group).upper())
            for key in keys:
                state = states[key]
                if state.unlocked:
                    icon = STATUS_ICONS[state.status]
                    help_text = "; ".join(state.missing[:3]) or None
                else:
                    icon = ":material/lock:"
                    help_text = f"Completa {state.blocked_by} para continuar"
                st.page_link(
                    pages[key],
                    label=state.label,
                    icon=icon,
                    disabled=not state.unlocked,
                    help=help_text,
                )
        _save_status(project)
        if st.button("Cerrar proyecto", icon=":material/logout:", width="stretch"):
            close_project()
            st.switch_page(PAGE_FILES["proyectos"])


def _scenario_switcher(project: Path) -> None:
    entries = scenario_entries(project)
    if not entries:
        return
    ids = [e.id for e in entries]
    titles = {e.id: e.title + (" (actual)" if e.is_reference else "") for e in entries}
    current = current_scenario_id(project)
    choice = st.selectbox(
        "Escenario de trabajo",
        ids,
        index=ids.index(current) if current in ids else 0,
        format_func=titles.__getitem__,
        key=f"sidebar-scenario-{current}",
    )
    if choice != current:
        st.session_state[SCENARIO_KEY] = choice
        st.session_state.pop(RUN_KEY, None)
        st.rerun()


def _save_status(project: Path) -> None:
    stamp = api.save_status(project)
    text = stamp.strftime("%d/%m %H:%M:%S") if stamp else "—"
    st.caption(
        f":material/cloud_done: Guardado automático · último cambio {text}",
        help=(
            "Cada formulario se guarda en los ficheros del proyecto al pulsar su botón "
            "«Guardar» o «Aplicar». Puedes cerrar la aplicación y continuar más tarde."
        ),
    )


# --- runs ----------------------------------------------------------------------------------------


@st.cache_resource
def job_manager(project: str) -> Any:
    """One background job manager per project, alive across reruns (owns child processes).

    It polls from its own thread, so queued runs keep starting while the user is on any page.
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
