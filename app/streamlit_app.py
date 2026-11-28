"""milp_energy UI entry point: ``uv run streamlit run app/streamlit_app.py``.

Thin layer over ``milp_energy.api`` and ``milp_energy.viz`` (CLAUDE.md, architecture rule 2).
Steps are gated: each one unlocks when the previous one is complete (``api.step_states``), so
the navigation is drawn by ``ui_state.step_navigation`` instead of Streamlit's own menu.
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ui_state import project_selector, step_navigation

st.set_page_config(page_title="milp_energy", page_icon="⚡", layout="wide")

pages = {
    "proyecto": st.Page("pages/proyecto.py", title="Proyecto", default=True),
    "entradas": st.Page("pages/entradas.py", title="Entradas"),
    "escenario": st.Page("pages/escenario.py", title="Escenario"),
    "ejecutar": st.Page("pages/ejecutar.py", title="Ejecutar"),
    "resultados": st.Page("pages/resultados.py", title="Resultados"),
    "comparar": st.Page("pages/comparar.py", title="Comparar"),
}
navigation = st.navigation(list(pages.values()), position="hidden")
project_selector()
step_navigation(pages)
navigation.run()
