"""Proyecto: configuración general compartida por todos los escenarios."""

from __future__ import annotations

import streamlit as st
from style import how_it_works
from ui_state import nav_footer, page_header, require_project, step_banner, steps

from milp_energy import api

defaults = api.defaults

project = require_project()
page_header("proyecto", "Configuración general, común a todos los escenarios.")
step_banner(steps()["proyecto"])
settings = api.read_settings(project)

how_it_works(
    "Estos parámetros son **comunes a todos los escenarios** del proyecto. "
    "Cada escenario define después sus consumos, su sistema energético y sus restricciones."
)
with st.form("project-settings"):
    name = st.text_input("Nombre del proyecto", settings.name)
    description = st.text_area("Descripción", settings.description, height=90)
    # Only what is saved is shown: an unsaved duration stays empty (no silent default).
    lifetime = st.number_input(
        "Duración del proyecto (años)",
        min_value=1.0,
        max_value=100.0,
        value=float(settings.lifetime) if settings.lifetime else None,
        step=1.0,
        format="%.0f",
        placeholder=f"p. ej. {defaults.PROJECT_LIFETIME:g}",
        help=(
            "Vida económica del proyecto N. Las inversiones se anualizan sobre N años con "
            "reposiciones y valor residual según la vida útil de cada tecnología (P-ANN-PRJ). "
            "No es el horizonte simulado: la operación se optimiza para un año de 8760 h."
        ),
    )
    if settings.lifetime is None:
        st.caption(
            ":orange-badge[:material/warning: Sin guardar] Indica la duración y pulsa «Guardar» "
            "para continuar."
        )
    if st.form_submit_button("Guardar", type="primary", icon=":material/save:"):
        if not name.strip():
            st.error("El proyecto necesita un nombre.")
        elif lifetime is None:
            st.error("Indica la duración del proyecto en años.")
        else:
            api.update_settings(
                project, name=name, description=description, lifetime_years=float(lifetime)
            )
            st.toast("Configuración del proyecto guardada", icon=":material/check:")
            st.rerun()

with st.expander("Dónde se guarda", icon=":material/folder:"):
    st.markdown(
        f"Carpeta: `{project}`\n\n"
        "- `project.yaml`: nombre, descripción, duración, escenario actual y escenarios.\n"
        "- `scenarios/`: un fichero por escenario, con sus consumos, diagrama y variabilidad.\n"
        "- `timeseries/`: series de cada escenario y biblioteca de perfiles.\n"
        "- `results/` y `runs.sqlite`: ejecuciones y resultados."
    )

nav_footer("proyecto")
