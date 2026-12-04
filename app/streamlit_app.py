"""MILP Energy UI entry point: ``uv run streamlit run app/streamlit_app.py``.

Thin layer over ``milp_energy.api`` and ``milp_energy.viz`` (CLAUDE.md, architecture rule 2).
A guided workflow (ADR 0008, ADR 0009): Inicio -> Mis proyectos -> Proyecto -> Escenarios ->
Parámetros generales -> Consumos -> Diseño -> Restricciones -> Variabilidad -> Ejecutar ->
Resultados -> Comparar escenarios. Each step unlocks when the one it needs is done
(``api.step_states``), so the navigation is drawn by ``ui_state.sidebar`` instead of
Streamlit's own menu.
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from branding import page_icon
from style import apply as apply_style
from ui_state import NEW_SCENARIO_KEY, PAGE_FILES, sidebar

TITLES = {
    "inicio": "Inicio",
    "proyectos": "Mis proyectos",
    "proyecto": "Proyecto",
    "escenarios": "Escenarios",
    "parametros": "Parámetros generales",
    "consumos": "Consumos",
    "diseno": "Diseño del sistema",
    "restricciones": "Restricciones",
    "variabilidad": "Variabilidad",
    "ejecutar": "Ejecutar",
    "resultados": "Resultados",
    "comparar": "Comparar escenarios",
}

st.set_page_config(
    page_title="MILP Energy",
    page_icon=page_icon(),
    layout="wide",
)

pages = {
    key: st.Page(path, title=TITLES[key], default=key == "inicio", url_path=key)
    for key, path in PAGE_FILES.items()
}
apply_style()
navigation = st.navigation(list(pages.values()), position="hidden")
if navigation.url_path != "escenarios":
    st.session_state.pop(NEW_SCENARIO_KEY, None)  # leaving the page closes its form
if navigation.url_path not in ("", "inicio"):
    sidebar(pages)
navigation.run()
