"""Análisis de variabilidad: cada caso cambia UN parámetro del escenario en un porcentaje y se
optimiza aparte; sus resultados quedan asociados al escenario de origen."""

from __future__ import annotations

import derived_ui
import streamlit as st
from style import empty_state, how_it_works
from ui_state import (
    PAGE_FILES,
    is_dark,
    nav_footer,
    page_header,
    require_project,
    require_scenario,
    require_step,
    status_label,
    step_banner,
    steps,
)

from milp_energy import api

project = require_project()
page_header("variabilidad", "Análisis de sensibilidad: un parámetro cada vez (opcional).")
require_step("variabilidad")
path, entry = require_scenario(project)
step_banner(steps()["variabilidad"])
how_it_works(
    "¿Cómo cambiaría la solución si un supuesto fuera distinto? Elige **un parámetro** y un "
    "**porcentaje** de cambio: se crea un caso con ese único cambio sobre el escenario, se "
    "optimiza por separado y sus resultados aparecen en «Resultados › Variabilidad». Cada caso "
    "se reconstruye desde el escenario al ejecutarlo, así que sigue sus cambios posteriores."
)

try:
    parameters = api.variability_parameters(path)
    cases = api.variability_cases(path)
except api.MilpEnergyError as exc:
    st.error(str(exc))
    st.stop()

with st.form("new-case"):
    c1, c2, c3 = st.columns([4, 1, 1], vertical_alignment="bottom")
    parameter = c1.selectbox(
        "Parámetro",
        list(parameters),
        format_func=parameters.__getitem__,
        index=None,
        placeholder="Elige un parámetro (precios, consumos, costes, capacidades…)",
    )
    percent = c2.number_input("Cambio (%)", min_value=-99.0, max_value=1000.0, value=-10.0)
    if c3.form_submit_button("Añadir caso", type="primary", icon=":material/add:"):
        if parameter is None:
            st.error("Elige un parámetro.")
        else:
            try:
                view = api.add_variability_case(path, parameter, float(percent))
            except api.MilpEnergyError as exc:
                st.error(str(exc))
            else:
                st.toast(f"Caso «{view.title}» añadido", icon=":material/check:")
                st.rerun()

st.subheader("Casos de variabilidad")
if not cases:
    empty_state("empty_cases", "Sin casos todavía", "Este paso es opcional.", dark=is_dark())
runs = {r.variant: r for r in reversed(api.variability_runs(project, entry.id))}
for view in cases:
    with st.container(border=True, key=f"card-{view.name}"):
        left, right = st.columns([4, 1], vertical_alignment="center")
        last = runs.get(view.name)
        left.markdown(f"**{view.title}**")
        left.caption(
            f"{view.label}: {view.case.percent:+g} % (× {view.case.factor:g}) · "
            + (f"última ejecución: {status_label(str(last.status))}" if last else "sin ejecutar")
        )
        if right.button("Eliminar", key=f"del-{view.name}", icon=":material/delete:"):
            api.delete_variability_case(path, view.name)
            st.rerun()
if cases and st.button("Ir a «Ejecutar» para lanzar los casos", icon=":material/play_arrow:"):
    st.switch_page(PAGE_FILES["ejecutar"])

with st.expander("Avanzado: variantes y barridos por ruta", icon=":material/science:"):
    st.caption(
        "Herramientas anteriores, que siguen disponibles: una variante cambia varios campos a la "
        "vez y un barrido recorre una lista de valores de un parámetro. Se lanzan desde "
        "«Ejecutar» y se comparan en «Comparar escenarios»."
    )
    raw = api.load_scenario_raw(path)
    tab_variants, tab_sweeps = st.tabs(["Variantes", "Barridos"])
    with tab_variants:
        derived_ui.variants_tab(project, path, raw)
    with tab_sweeps:
        derived_ui.sweeps_tab(project, path, raw)

nav_footer("variabilidad")
