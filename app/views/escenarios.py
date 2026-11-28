"""Escenarios: crear, duplicar, editar, elegir y eliminar escenarios. El «Escenario actual» es
obligatorio y sirve de referencia para comparar los escenarios futuros."""

from __future__ import annotations

import streamlit as st
from ui_state import (
    RUN_KEY,
    SCENARIO_KEY,
    current_scenario_id,
    nav_footer,
    page_header,
    require_project,
    require_step,
    scenario_entries,
    status_label,
    step_banner,
    steps,
)

from milp_energy import api

project = require_project()
page_header("escenarios")
require_step("escenarios")
step_banner(steps()["escenarios"])
st.markdown(
    "Cada escenario es una configuración del sistema energético (consumos, tecnologías y "
    "restricciones) que comparte los parámetros generales del proyecto. El **escenario actual** "
    "representa el punto de partida y es la referencia de las comparaciones."
)

entries = scenario_entries(project)
active = current_scenario_id(project)


def select(scenario_id: str) -> None:
    st.session_state[SCENARIO_KEY] = scenario_id
    st.session_state.pop(RUN_KEY, None)


for entry in entries:
    runs = api.scenario_runs(project, entry.id, limit=200)
    last = runs[0] if runs else None
    with st.container(border=True):
        head, actions = st.columns([3, 2], vertical_alignment="center")
        badges = " :blue-badge[Escenario actual · referencia]" if entry.is_reference else ""
        badges += " :green-badge[seleccionado]" if entry.id == active else ""
        head.markdown(f"#### {entry.title}{badges}")
        head.caption(
            (entry.description or "Sin descripción")
            + " · "
            + (f"última ejecución: {status_label(str(last.status))}" if last else "sin ejecutar")
        )
        if entry.id != active and actions.button(
            "Trabajar en este escenario", key=f"use-{entry.id}", icon=":material/edit:"
        ):
            select(entry.id)
            st.rerun()
        with st.expander("Editar, duplicar o eliminar", icon=":material/tune:"):
            with st.form(f"meta-{entry.id}", border=False):
                title = st.text_input("Nombre", entry.title)
                description = st.text_area("Descripción", entry.description, height=68)
                if st.form_submit_button("Guardar", icon=":material/save:"):
                    api.update_scenario_meta(
                        project, entry.id, title=title, description=description
                    )
                    st.rerun()
            c1, c2, c3 = st.columns(3)
            if c1.button("Duplicar", key=f"dup-{entry.id}", icon=":material/content_copy:"):
                new_id = api.create_scenario(
                    project, f"{entry.title} (copia)", entry.description, copy_from=entry.id
                )
                select(new_id)
                st.toast(f"Creada «{entry.title} (copia)»", icon=":material/content_copy:")
                st.rerun()
            if not entry.is_reference and c2.button(
                "Marcar como actual", key=f"ref-{entry.id}", icon=":material/flag:"
            ):
                api.set_reference_scenario(project, entry.id)
                st.rerun()
            blocked = entry.is_reference and len(entries) > 1
            confirm = c3.checkbox("Confirmo eliminar", key=f"confirm-{entry.id}", disabled=blocked)
            if c3.button(
                "Eliminar",
                key=f"del-{entry.id}",
                icon=":material/delete:",
                disabled=blocked or not confirm,
                help=(
                    "El escenario actual es la referencia de los demás: no se puede eliminar "
                    "mientras existan otros escenarios."
                    if blocked
                    else "Borra sus ficheros; sus ejecuciones siguen en el historial."
                ),
            ):
                api.delete_scenario(project, entry.id)
                st.session_state.pop(SCENARIO_KEY, None)
                st.rerun()

st.subheader("Nuevo escenario")
with st.form("new-scenario"):
    title = st.text_input("Nombre", placeholder="p. ej. Escenario futuro 2030")
    description = st.text_area("Descripción", height=68)
    source = st.selectbox(
        "Punto de partida",
        [None, *(e.id for e in entries)],
        format_func=lambda i: (
            "Desde cero (sin consumos ni tecnologías)"
            if i is None
            else f"Duplicar «{next(e.title for e in entries if e.id == i)}»"
        ),
        help="Al duplicar se copian consumos, diseño, restricciones y series; después cada "
        "escenario se modifica de forma independiente.",
    )
    if st.form_submit_button("Crear escenario", type="primary", icon=":material/add:"):
        if not title.strip():
            st.error("Pon un nombre al escenario.")
        else:
            new_id = api.create_scenario(project, title, description, copy_from=source)
            select(new_id)
            st.rerun()

nav_footer("escenarios")
