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
from style import brand

from milp_energy import api

PROJECTS_DIR = Path(__file__).resolve().parents[1] / "projects"
PROJECT_KEY = "project"
RUN_KEY = "run_id"
SCENARIO_KEY = "scenario"
#: Set before switching to «Restricciones» to open its «Opciones del solver».
SOLVER_OPEN_KEY = "open_solver_options"
#: True while the «Nuevo escenario» form is open in «Escenarios».
NEW_SCENARIO_KEY = "new_scenario_open"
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


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    """``"1 error"`` / ``"3 errores"``: Spanish count with the right noun form."""
    return f"{count} {singular if count == 1 else (plural_form or singular + 's')}"


def first_incomplete(key: str, states: dict[str, api.StepState]) -> api.StepState | None:
    """First step of the workflow, before ``key``, that is not done (the one to complete)."""
    before = FLOW[: FLOW.index(key)]
    if key == "comparar":  # it needs a valid run of any scenario, not this scenario's steps
        before = ["proyecto", "escenarios", "ejecutar"]
    for step in before:
        state = states.get(step)
        if state is not None and not state.done:
            return state
    return None


def require_step(key: str) -> api.StepState:
    """Stop the page when the step is locked, pointing at the first step left to complete
    (not just the previous one) and at what it is missing."""
    states = steps()
    state = states[key]
    if not state.unlocked:
        blocker = first_incomplete(key, states)
        if blocker is None:  # «Comparar» waits for a valid run, not for a step
            blocker = next((s for s in states.values() if s.label == state.blocked_by), None)
        name = blocker.label if blocker is not None else state.blocked_by
        st.warning(
            f"Completa «{name}» para llegar a «{state.label}»"
            + (":" if blocker is not None and blocker.missing else "."),
            icon=":material/lock:",
        )
        for item in blocker.missing if blocker else []:
            st.markdown(f"- {item}")
        if blocker is not None and st.button(f"Ir a «{blocker.label}»", icon=":material/undo:"):
            st.switch_page(PAGE_FILES[blocker.key])
        st.stop()
    return state


def _changed_steps(changed: list[str]) -> list[str]:
    """Step names behind the changed input files (``project.yaml`` -> «Proyecto»...)."""
    names: list[str] = []
    for path in changed:
        parts = path.split("/")
        name = parts[-1]
        if name == "project.yaml":
            step = "Proyecto"
        elif "consumptions" in parts or name == "profiles.parquet":
            step = "Consumos"
        elif "diagrams" in parts:
            step = "Diseño del sistema"
        elif "variability" in parts:
            step = "Variabilidad"
        elif "timeseries" in parts:
            step = "Series de suministro"
        elif name == "catalog.yaml":
            step = "Catálogo de tecnologías"
        else:
            step = "Parámetros, diseño o restricciones del escenario"
        if step not in names:
            names.append(step)
    return names


def step_banner(state: api.StepState) -> None:
    """Top of a step page: only a warning when the step stopped being complete because an
    input changed. What is missing goes, folded, at the bottom (:func:`step_status`), so the
    user first explores the page and then sees what is left."""
    if state.status in (api.COMPLETE, api.OPTIONAL) or not state.changed:
        return
    st.warning(
        "Este paso ha dejado de estar completo por cambios en: "
        + ", ".join(f"«{c}»" for c in _changed_steps(state.changed)),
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
    count = len(state.missing)
    what = f": falta {plural(count, 'cosa')}" if count else ""
    with st.expander(
        f"Paso {label}{what}",
        icon=":material/pending_actions:",
        expanded=False,
    ):
        for item in state.missing:
            st.markdown(f"- {item}")


def page_header(key: str, subtitle: str | None = None) -> None:
    """Title of a step page (the step's name, as in the sidebar), its place in the workflow
    and the breadcrumb project › scenario. Called before :func:`require_step`, so a locked
    page still says where the user is."""
    project = current_project()
    crumbs = []
    if project is not None:
        try:
            crumbs.append(f":material/folder: {api.read_settings(project).name}")
        except api.MilpEnergyError:
            crumbs.append(project.name)
        scenario = current_entry(project) if key in api.SCENARIO_STEPS else None
        if scenario is not None:
            badge = " · :blue-badge[actual]" if scenario.is_reference else ""
            crumbs.append(f":material/layers: {scenario.title}{badge}")
    labels = dict(api.STEPS)
    keys = list(labels)
    if key in labels:
        crumbs.append(f"Paso {keys.index(key) + 1} de {len(keys)}")
    if crumbs:
        st.caption("  ›  ".join(crumbs))
    st.title(labels.get(key, key.capitalize()))
    if subtitle:
        st.caption(subtitle)


def nav_footer(key: str, *, next_label: str | None = None, unsaved: str | None = None) -> None:
    """«Anterior» and «Siguiente» buttons; «Siguiente» needs this step to be done.

    With ``unsaved`` (the reason shown) both are disabled: leaving would drop the edits."""
    index = FLOW.index(key)
    previous = FLOW[index - 1] if index > 0 else None
    following = FLOW[index + 1] if index + 1 < len(FLOW) else None
    states = steps()
    st.divider()
    if key in states:
        step_status(states[key])
    left, right = st.columns([1, 1])
    if (
        previous is not None
        and previous != "inicio"
        and left.button(
            "Anterior",
            icon=":material/arrow_back:",
            key=f"nav-prev-{key}",
            disabled=unsaved is not None,
        )
    ):
        st.switch_page(PAGE_FILES[previous])
    if following is None:
        return
    state = states.get(key)
    blocked = state is not None and not state.done
    target = states.get(following)
    locked = target is not None and not target.unlocked
    label = next_label or f"Siguiente: {target.label if target else following.capitalize()}"
    reason = None
    if blocked and state is not None and state.missing:
        reason = f"Para continuar: {state.missing[0]}" + (
            f" (y {plural(len(state.missing) - 1, 'cosa')} más)" if len(state.missing) > 1 else ""
        )
    elif locked and target is not None:
        blocker = first_incomplete(following, states)
        reason = f"Completa antes «{blocker.label}»" if blocker else None
    if unsaved is not None:
        blocked, reason = True, unsaved
    with right.container(horizontal_alignment="right"):
        if st.button(
            label,
            type="secondary" if blocked or locked else "primary",
            icon=":material/arrow_forward:",
            disabled=blocked or locked,
            key=f"nav-next-{key}",
            help=reason,
        ):
            st.switch_page(PAGE_FILES[following])
        if reason:
            st.caption(reason)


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
    close = False
    switch: tuple[str, str, str] | None = None
    with st.sidebar:
        logo = symbol("dark" if is_dark() else "light")
        if logo.is_file():
            st.logo(str(logo), size="large")
        brand()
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
        switch = _scenario_switcher(project)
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
                    blocker = first_incomplete(key, states)
                    help_text = f"Completa antes «{blocker.label if blocker else state.blocked_by}»"
                st.page_link(
                    pages[key],
                    label=state.label,
                    icon=icon,
                    disabled=not state.unlocked,
                    help=help_text,
                )
        _save_status(project)
        close = st.button("Cerrar proyecto", icon=":material/logout:", width="stretch")
    # Dialogs open outside the sidebar, in the main area.
    if close:
        _confirm_close(settings.name)
    if switch is not None:
        _confirm_switch(*switch)


_UNSAVED = (
    "Lo que no hayas guardado en esta página (formularios sin pulsar «Guardar») se perderá. "
    "Lo guardado sigue en los ficheros del proyecto."
)


@st.dialog("Cerrar el proyecto")
def _confirm_close(name: str) -> None:
    st.markdown(f"¿Cerrar «{name}» y volver a «Mis proyectos»?")
    st.caption(_UNSAVED)
    c1, c2 = st.columns(2)
    if c1.button("Cerrar proyecto", type="primary", icon=":material/logout:", width="stretch"):
        close_project()
        st.switch_page(PAGE_FILES["proyectos"])
    if c2.button("Cancelar", width="stretch"):
        st.rerun()


def _reset_switcher(widget: str) -> None:
    st.session_state.pop(widget, None)


def _confirm_switch(choice: str, title: str, widget: str) -> None:
    @st.dialog("Cambiar de escenario", on_dismiss=lambda: _reset_switcher(widget))
    def dialog() -> None:
        st.markdown(f"¿Pasar a trabajar en «{title}»?")
        st.caption(_UNSAVED)
        c1, c2 = st.columns(2)
        if c1.button("Cambiar", type="primary", icon=":material/swap_horiz:", width="stretch"):
            st.session_state[SCENARIO_KEY] = choice
            st.session_state.pop(RUN_KEY, None)
            st.rerun()
        if c2.button("Cancelar", width="stretch"):
            _reset_switcher(widget)
            st.rerun()

    dialog()


def _scenario_switcher(project: Path) -> tuple[str, str, str] | None:
    """Scenario selector; returns (scenario id, title, widget key) when the user picked
    another scenario, which is only applied after a confirmation (:func:`_confirm_switch`)."""
    entries = scenario_entries(project)
    if not entries:
        return None
    ids = [e.id for e in entries]
    titles = {e.id: e.title + (" (actual)" if e.is_reference else "") for e in entries}
    current = current_scenario_id(project)
    widget = f"sidebar-scenario-{current}"
    choice = st.selectbox(
        "Escenario de trabajo",
        ids,
        index=ids.index(current) if current in ids else 0,
        format_func=titles.__getitem__,
        key=widget,
    )
    if choice != current:
        return str(choice), titles[str(choice)], widget
    return None


def _save_status(project: Path) -> None:
    stamp = api.save_status(project)
    text = stamp.strftime("%d/%m %H:%M") if stamp else "—"
    st.caption(
        f":material/save: Último guardado: {text}",
        help=(
            "Los cambios se guardan en los ficheros del proyecto al pulsar el botón «Guardar» "
            "de cada formulario. Lo guardado se conserva al cerrar la aplicación."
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


@st.cache_data(show_spinner=False, max_entries=32)
def _cached_overview(
    project: str, run_id: str, stamp: float
) -> tuple[api.RunOverview, bool, float | None]:
    run = load_run(project, run_id)
    is_reference, change = api.reference_change(Path(project), run)
    return api.run_overview(run), is_reference, change


def load_overview(project: str, run_id: str) -> tuple[api.RunOverview, bool, float | None]:
    """(overview, run of the reference scenario?, CO₂ change against it) of a run; computed
    again when the project's runs or settings change (the reference may have a newer run)."""
    root = Path(project)
    stamp = _mtime(root / "runs.sqlite") + _mtime(root / "project.yaml")
    return _cached_overview(project, run_id, stamp)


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
