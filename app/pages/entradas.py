"""Entradas (UC-2): series temporales y catálogo de tecnologías en un solo paso.

Complete when a series table has a demand, a renewable resource and a price column, and the
catalogue has at least one technology (``api.step_states``).
"""

from __future__ import annotations

import streamlit as st
from sections import catalog, series
from ui_state import require_project, require_step, step_banner

from milp_energy import api

project = require_project()
state = require_step("entradas")
st.title("Entradas")
step_banner(state)

if not api.list_timeseries(project):
    st.info("El proyecto todavía no tiene series. Puedes importarlas o usar las de ejemplo.")
    if st.button("Usar series por defecto", type="primary", icon=":material/bolt:"):
        api.restore_default_series(project)
        st.rerun()

tab_series, tab_catalog = st.tabs(
    ["Series temporales", "Catálogo de tecnologías"], key="inputs_tab", on_change="rerun"
)
with tab_series:
    series.render(project)
with tab_catalog:
    catalog.render(project)

st.divider()
with st.expander("Restaurar valores por defecto", icon=":material/restart_alt:"):
    st.caption(
        "Sobrescribe `timeseries/base.parquet` con las series sintéticas de ejemplo y, si el "
        "proyecto tiene `catalog.yaml`, lo sustituye por el catálogo del paquete."
    )
    with st.form("inputs:restore", border=False):
        confirm = st.checkbox("Confirmo que quiero sobrescribir las entradas")
        if st.form_submit_button("Restaurar entradas", icon=":material/restart_alt:") and confirm:
            api.restore_default_series(project)
            api.restore_default_catalog(project)
            st.rerun()
