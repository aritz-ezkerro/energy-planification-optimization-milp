"""Parámetros generales del escenario: lo que lo define (tasa de descuento, escala, horizonte)
y la función objetivo (precio del CO₂). Va antes de Consumos; las restricciones, que limitan la
solución, van después del diseño (ADR 0009)."""

from __future__ import annotations

import copy
from typing import Any

import streamlit as st
import yaml
from forms import digest, put, show_save_message
from quantity import quantity_input
from ui_state import (
    nav_footer,
    page_header,
    require_project,
    require_scenario,
    require_step,
    step_banner,
    steps,
)

from milp_energy import api

defaults = api.defaults
MESSAGE_KEY = "parameters_message"

project = require_project()
page_header("parametros", "Lo que define el escenario antes de recoger consumos y diseñar.")
require_step("parametros")
path, entry = require_scenario(project)
step_banner(steps()["parametros"])

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    show_save_message(message, "paso")

try:
    raw = api.load_scenario_raw(path)
except (api.MilpEnergyError, yaml.YAMLError) as exc:
    st.error(f"No se puede leer {path.name}: {exc}")
    st.stop()
settings = api.read_settings(project)
economics = dict(raw.get("economics") or {})
time_cfg = dict(raw.get("time") or {})


def percent_value(value: Any) -> float | None:
    """Saved fraction as a percentage; ``None`` when nothing is saved (shown empty)."""
    try:
        return 100.0 * float(value)
    except (TypeError, ValueError):
        return None


st.markdown(
    "Detalles propios de este escenario que lo definen antes de recoger los consumos y diseñar "
    "el sistema. No limitan la solución: las restricciones se fijan después del diseño."
)
key = f"parameters:{path.name}:{digest([economics, time_cfg, raw.get('scale')])}"
with st.form(key):
    st.subheader("1. Parámetros del escenario")
    p1, p2, p3 = st.columns(3)
    discount = p1.number_input(
        "Tasa de descuento (%)",
        min_value=0.0,
        max_value=100.0,
        value=percent_value(economics.get("discount_rate")),
        step=0.5,
        placeholder=f"p. ej. {100 * float(defaults.ECONOMICS['discount_rate']):g}",
        help="Para anualizar las inversiones (P-ANN-PRJ con la duración del proyecto).",
    )
    scale = p2.selectbox(
        "Escala",
        ["district", "building"],
        index=0 if raw.get("scale", defaults.PROJECT_SCALE) == "district" else 1,
        format_func={"district": "Distrito", "building": "Edificio"}.__getitem__,
    )
    periods = int(time_cfg.get("periods", defaults.TIME["periods"]))
    p3.text_input(
        "Horizonte de operación",
        f"{periods} h (paso de 1 h)",
        disabled=True,
        help="Un año completo de 8760 h. Cambiar el horizonte está fuera del alcance actual.",
    )
    lifetime = f"{settings.lifetime:g} años" if settings.lifetime else "sin definir"
    st.caption(
        f":material/share: Duración del proyecto: **{lifetime}** (común a todos los escenarios; "
        "se cambia en «Proyecto»)."
    )

    st.subheader("2. Función objetivo")
    st.caption(
        "Se minimiza el coste total anualizado: inversión + operación + pago por CO₂. Estos "
        "valores entran en el coste, no son límites."
    )
    co2_price = quantity_input(
        "Precio del CO₂",
        economics.get("co2_price"),
        "co2_price",
        key=key + ":co2_price",
        help="Se suma al coste de cada tonelada emitida. Pon 0 si no se paga por emitir.",
    )

    if st.form_submit_button("Guardar", type="primary", icon=":material/save:"):
        new = copy.deepcopy(raw)
        new["scale"] = scale
        new["economics"] = dict(economics)
        put(new["economics"], "discount_rate", None if discount is None else discount / 100.0)
        put(new["economics"], "co2_price", co2_price)
        saved, report = api.save_scenario_raw(path, new, allow_empty_system=True)
        st.session_state[MESSAGE_KEY] = {
            "what": "parámetros generales",
            "saved": saved,
            # the design is checked in its own step: only schema errors of this form matter
            "errors": [] if saved else report.errors,
            "warnings": [],
        }
        st.rerun()

nav_footer("parametros")
