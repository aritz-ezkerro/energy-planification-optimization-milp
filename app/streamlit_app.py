"""milp_energy UI entry point: ``uv run streamlit run app/streamlit_app.py``.

Thin layer over ``milp_energy.api`` and ``milp_energy.viz`` (CLAUDE.md, architecture rule 2).
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ui_state import project_selector

st.set_page_config(page_title="milp_energy", page_icon="⚡", layout="wide")

pages = [
    st.Page("pages/proyecto.py", title="Proyecto", icon=":material/folder_open:", default=True),
    st.Page("pages/series.py", title="Series", icon=":material/show_chart:"),
    st.Page("pages/escenario.py", title="Escenario", icon=":material/tune:"),
    st.Page("pages/catalogo.py", title="Catálogo", icon=":material/inventory_2:"),
    st.Page("pages/ejecutar.py", title="Ejecutar", icon=":material/play_circle:"),
    st.Page("pages/resultados.py", title="Resultados", icon=":material/insights:"),
    st.Page("pages/comparar.py", title="Comparar", icon=":material/compare_arrows:"),
]
navigation = st.navigation(pages)
project_selector()
navigation.run()
