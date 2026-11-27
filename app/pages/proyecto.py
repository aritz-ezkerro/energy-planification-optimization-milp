"""Proyecto (UC-1): crear un proyecto o un escenario desde plantilla y ver su contenido."""

from __future__ import annotations

import re

import pandas as pd
import streamlit as st
from ui_state import PROJECT_KEY, PROJECTS_DIR, RUN_KEY, current_project

from milp_energy import api

TEMPLATES = {
    "district": "Distrito (FV, bomba de calor, enfriadora, baterías, depósito térmico)",
    "building": "Edificio (FV, bomba de calor, caldera, batería)",
    "": "Vacío (solo carpetas)",
}
VALID_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

st.title("Proyecto")

project = current_project()
if project is not None:
    try:
        info = api.project_info(project)
    except api.MilpEnergyError as exc:
        st.error(str(exc))
    else:
        st.subheader(info.name)
        if info.description:
            st.caption(info.description)
        st.markdown(f"Carpeta: `{info.root}` · escala: **{info.scale or '—'}**")
        left, right = st.columns(2)
        with left:
            st.markdown("**Escenarios**")
            if info.scenarios:
                st.dataframe(
                    pd.DataFrame(
                        {
                            "escenario": [p.name for p in info.scenarios],
                            "series": [info.scenario_series[p.name] or "—" for p in info.scenarios],
                        }
                    ),
                    hide_index=True,
                    width="stretch",
                )
            else:
                st.caption("Sin escenarios todavía.")
        with right:
            st.markdown("**Series temporales**")
            if info.timeseries:
                st.dataframe(
                    pd.DataFrame({"fichero": [p.name for p in info.timeseries]}),
                    hide_index=True,
                    width="stretch",
                )
            else:
                st.caption("Sin series. Impórtalas en la página «Series».")

        with (
            st.expander("Añadir un escenario desde plantilla"),
            st.form("new_scenario", border=False),
        ):
            scenario_name = st.text_input("Nombre del escenario", value="base")
            template = st.selectbox(
                "Plantilla",
                [t for t in TEMPLATES if t],
                format_func=TEMPLATES.__getitem__,
                key="scenario_template",
            )
            if st.form_submit_button("Crear escenario", icon=":material/add:"):
                try:
                    path = api.add_template_scenario(project, template, scenario_name)
                except api.MilpEnergyError as exc:
                    st.error(str(exc))
                else:
                    st.success(f"Creado {path.name}.")
                    st.rerun()

st.divider()
st.subheader("Nuevo proyecto")
with st.form("new_project"):
    name = st.text_input(
        "Nombre (carpeta dentro de projects/)",
        placeholder="mi_distrito",
        help="Letras, números, '_' y '-'; empieza por una letra.",
    )
    template = st.selectbox(
        "Plantilla", list(TEMPLATES), format_func=TEMPLATES.__getitem__, key="project_template"
    )
    st.caption(
        "Las plantillas incluyen un escenario base y un año de series horarias SINTÉTICAS para "
        "probar la herramienta; sustitúyelas por datos reales en la página «Series»."
    )
    if st.form_submit_button("Crear proyecto", type="primary", icon=":material/create_new_folder:"):
        if not VALID_NAME.match(name):
            st.error("Nombre no válido: usa letras, números, '_' o '-' y empieza por una letra.")
        else:
            try:
                api.create_project(PROJECTS_DIR / name, template=template or None, name=name)
            except api.MilpEnergyError as exc:
                st.error(str(exc))
            else:
                st.session_state[PROJECT_KEY] = str(PROJECTS_DIR / name)
                st.session_state.pop(RUN_KEY, None)
                st.rerun()
