"""Mis proyectos: crear un proyecto nuevo, copiar un proyecto de referencia o abrir uno."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import streamlit as st
from style import empty_state
from ui_state import PAGE_FILES, PROJECTS_DIR, current_project, is_dark, open_project

from milp_energy import api

defaults = api.defaults

st.title("Mis proyectos", help=f"Los proyectos se guardan en la carpeta {PROJECTS_DIR}.")
DESCRIPTION_CHARS = 160


def short(text: str) -> str:
    """Long descriptions are cut; the whole text stays in a popover."""
    text = " ".join((text or "").split())
    return text if len(text) <= DESCRIPTION_CHARS else text[: DESCRIPTION_CHARS - 1] + "…"


current = current_project()
if current is not None:
    st.info(
        f"Proyecto abierto: **{api.read_settings(current).name}**. Elige otro o crea uno nuevo.",
        icon=":material/folder_open:",
    )

tab_open, tab_new, tab_reference = st.tabs(
    ["Abrir un proyecto", "Crear un proyecto nuevo", "Usar un proyecto de referencia"]
)


def go(root: Path) -> None:
    open_project(root)
    st.switch_page(PAGE_FILES["proyecto"])


with tab_open:
    summaries = api.project_summaries(PROJECTS_DIR)
    if not summaries:
        empty_state(
            "empty_projects",
            "Todavía no hay proyectos",
            "Crea uno nuevo o parte de uno de referencia.",
            dark=is_dark(),
        )
    for summary in summaries:
        with st.container(border=True, key=f"card-{summary.root.name}"):
            left, right = st.columns([4, 1], vertical_alignment="center")
            lifetime = f"{summary.lifetime:g} años" if summary.lifetime else "duración sin definir"
            description = summary.description or ""
            left.markdown(f"**{summary.name}**  \n{short(description)}")
            if len(description) > DESCRIPTION_CHARS:
                with left.popover("Descripción completa", icon=":material/notes:"):
                    st.markdown(description)
            scenarios = f"{summary.scenarios} escenario" + ("" if summary.scenarios == 1 else "s")
            left.caption(
                f"{scenarios} · {lifetime} · modificado "
                f"{datetime.fromtimestamp(summary.modified):%d/%m/%Y %H:%M}",
                help=f"Carpeta: {summary.root}",
            )
            if right.button(
                "Abrir",
                key=f"open-{summary.root.name}",
                icon=":material/folder_open:",
                width="stretch",
            ):
                go(summary.root)

with tab_new:
    st.markdown(
        "Empieza desde cero: el proyecto se crea con su **Escenario actual**, sin consumos ni "
        "tecnologías, y lo vas completando paso a paso."
    )
    with st.form("new-project"):
        name = st.text_input("Nombre del proyecto", placeholder="p. ej. Barrio Norte")
        description = st.text_area("Descripción", height=80)
        lifetime = st.number_input(
            "Duración del proyecto (años)",
            min_value=1,
            max_value=100,
            value=int(defaults.PROJECT_LIFETIME),
            help="Vida económica del proyecto para anualizar las inversiones (P-ANN-PRJ). "
            "El horizonte simulado sigue siendo un año de 8760 h.",
        )
        if st.form_submit_button("Crear proyecto", type="primary", icon=":material/add:"):
            if not name.strip():
                st.error("Pon un nombre al proyecto.")
            else:
                root = api.create_blank_project(
                    PROJECTS_DIR,
                    name=name,
                    description=description,
                    lifetime_years=float(lifetime),
                )
                go(root)

with tab_reference:
    st.markdown(
        "Se crea una **copia independiente**: puedes modificarla sin alterar el original. "
        "No se copian los resultados ni el historial de ejecuciones."
    )
    templates: dict[str, str] = {key: title for key, title, _ in api.REFERENCE_PROJECTS}
    existing: dict[str, str] = {}
    descriptions = {key: text for key, _, text in api.REFERENCE_PROJECTS}
    for summary in api.project_summaries(PROJECTS_DIR):
        existing[str(summary.root)] = summary.name
        descriptions[str(summary.root)] = summary.description
    options = {**templates, **existing}
    origin = st.radio(
        "Partir de",
        ["template", "existing"],
        format_func={"template": "Una plantilla", "existing": "Uno de mis proyectos"}.__getitem__,
        horizontal=True,
        disabled=not existing,
    )
    with st.form("reference-project"):
        choices = templates if origin == "template" or not existing else existing
        reference = st.selectbox(
            "Plantilla" if choices is templates else "Proyecto",
            list(choices),
            format_func=choices.__getitem__,
        )
        st.caption(short(descriptions.get(reference, "")))
        name = st.text_input("Nombre de la copia", placeholder="p. ej. Comunidad Sur")
        lifetime = st.number_input(
            "Duración del proyecto (años)",
            min_value=1,
            max_value=100,
            value=int(defaults.PROJECT_LIFETIME),
        )
        if st.form_submit_button("Crear copia", type="primary", icon=":material/content_copy:"):
            label = name.strip() or f"Copia de {options[reference]}"
            try:
                root = api.create_from_reference(
                    PROJECTS_DIR, reference, name=label, lifetime_years=float(lifetime)
                )
            except api.MilpEnergyError as exc:
                st.error(str(exc))
            else:
                go(root)
