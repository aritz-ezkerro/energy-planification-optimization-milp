"""Inicio: logo, name, version and a single «Empezar» button (no other options)."""

from __future__ import annotations

import streamlit as st
from ui_state import LOGO, PAGE_FILES

from milp_energy import api

st.html(
    """
    <style>
      [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display: none;}
    </style>
    """
)
_, center, _ = st.columns([1, 2, 1])
with center:
    st.space("large")
    if LOGO.is_file():
        st.image(str(LOGO), width=360)
    st.markdown("# MILP Energy")
    st.caption(f"v.{api.app_version()}")
    st.markdown(
        "Planificación y optimización de la descarbonización de edificios y distritos: "
        "define el proyecto y sus escenarios, recoge los consumos, diseña el sistema "
        "energético y compara las soluciones óptimas."
    )
    st.space("small")
    if st.button("Empezar", type="primary", icon=":material/arrow_forward:", width="stretch"):
        st.switch_page(PAGE_FILES["proyectos"])
