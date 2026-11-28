"""Restricciones del escenario: parámetros que lo definen, términos de la función objetivo y
restricciones que limitan la solución (cada escenario tiene las suyas)."""

from __future__ import annotations

import contextlib
import copy
from typing import Any

import streamlit as st
import yaml
from forms import digest, parse, put, show, show_save_message
from ui_state import (
    fmt,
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
MESSAGE_KEY = "constraints_message"

project = require_project()
require_step("restricciones")
path, entry = require_scenario(project)
page_header("restricciones", "Restricciones del escenario", scenario=entry)
step_banner(steps()["restricciones"])

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    show_save_message(message, "escenario")

try:
    raw = api.load_scenario_raw(path)
except (api.MilpEnergyError, yaml.YAMLError) as exc:
    st.error(f"No se puede leer {path.name}: {exc}")
    st.stop()
settings = api.read_settings(project)
economics = dict(raw.get("economics") or {})
constraints = dict(raw.get("constraints") or {})
solver = dict(raw.get("solver") or {})
time_cfg = dict(raw.get("time") or {})
reference = api.reference_emissions(project)


def save(new: dict[str, Any], what: str) -> None:
    saved, report = api.save_scenario_raw(path, new)
    st.session_state[MESSAGE_KEY] = {
        "what": what,
        "saved": saved,
        "errors": report.errors,
        "warnings": report.warnings,
    }
    st.rerun()


def percent_value(value: Any) -> float:
    try:
        return 100.0 * float(value)
    except (TypeError, ValueError):
        return 0.0


st.info(
    f":material/share: Comunes a todo el proyecto (se cambian en «Proyecto»): duración "
    f"**{settings.lifetime:g} años**."
    if settings.lifetime
    else "Define la duración en «Proyecto».",
)
key = f"constraints:{path.name}:{digest([economics, constraints, solver, time_cfg])}"
with st.form(key):
    st.subheader("1. Parámetros del escenario")
    st.caption("Definen el escenario; no limitan la solución.")
    p1, p2, p3 = st.columns(3)
    discount = p1.number_input(
        "Tasa de descuento (%)",
        min_value=0.0,
        max_value=100.0,
        value=percent_value(economics.get("discount_rate", defaults.ECONOMICS["discount_rate"])),
        step=0.5,
        help="Para anualizar las inversiones (P-ANN-PRJ con la duración del proyecto).",
    )
    periods = int(time_cfg.get("periods", defaults.TIME["periods"]))
    p2.text_input(
        "Horizonte de operación",
        f"{periods} h (paso de 1 h)",
        disabled=True,
        help="Un año completo de 8760 h. Cambiar el horizonte está fuera del alcance actual.",
    )
    scale = p3.selectbox(
        "Escala",
        ["district", "building"],
        index=0 if raw.get("scale", defaults.PROJECT_SCALE) == "district" else 1,
        format_func={"district": "Distrito", "building": "Edificio"}.__getitem__,
    )

    st.subheader("2. Función objetivo")
    st.caption(
        "Se minimiza el coste total anualizado: inversión + operación + pago por CO₂. Estos "
        "valores entran en el coste, no son límites."
    )
    co2_price = st.text_input(
        "Precio del CO₂",
        show(economics.get("co2_price", defaults.ECONOMICS["co2_price"])),
        help="Con unidad, p. ej. «80 EUR/t». Se suma al coste de cada MWh que emite.",
    )

    st.subheader("3. Restricciones")
    st.caption("Limitan las soluciones admisibles. Déjalas vacías para no aplicarlas.")
    st.markdown("**Económicas**")
    max_investment = st.text_input(
        "Presupuesto máximo de inversión (C-BUDGET)",
        show(constraints.get("max_investment")),
        help="Inversión inicial total en capacidad nueva, con unidad: p. ej. «2000000 EUR». "
        "No se anualiza.",
    )
    st.markdown("**Energéticas**")
    min_ss = st.number_input(
        "Autosuficiencia eléctrica mínima (%) (C-SS)",
        min_value=0.0,
        max_value=100.0,
        value=percent_value(constraints.get("min_self_sufficiency")),
        step=5.0,
        help="1 − importación de red / consumo eléctrico (demandas + entradas de conversores), "
        "igual que el KPI de autosuficiencia. 0 = sin restricción.",
    )
    st.markdown("**Ambientales**")
    e1, e2 = st.columns(2)
    co2_cap = e1.text_input(
        "Tope anual de emisiones de CO₂ (C-CO2)",
        show(constraints.get("co2_cap")),
        help="Con unidad, p. ej. «1500 t». Se prorratea si el horizonte es menor de un año.",
    )
    reduction = e2.number_input(
        "Reducción de emisiones frente al escenario actual (%)",
        min_value=0.0,
        max_value=100.0,
        value=percent_value(constraints.get("co2_reduction")),
        step=5.0,
        disabled=entry.is_reference,
        help="Tope = (1 − reducción) × emisiones de la última ejecución válida del escenario "
        "actual. Se aplica el más estricto de los dos topes.",
    )
    current_reference = constraints.get("co2_reference")
    if not entry.is_reference:
        if reference is not None:
            st.caption(
                f"Emisiones del escenario actual: **{fmt(reference[0], 't/a', digits=1)}** "
                f"(ejecución {reference[1]}). Se guardan con el escenario al pulsar «Guardar»."
            )
        else:
            st.caption(":orange[Para fijar una reducción, ejecuta antes el escenario actual.]")

    with st.expander("Opciones del solver", icon=":material/settings:"):
        s1, s2, s3 = st.columns(3)
        mip_gap = s1.number_input(
            "Gap MIP (%)",
            min_value=0.0,
            max_value=100.0,
            value=percent_value(solver.get("mip_gap", defaults.SOLVER["mip_gap"])),
            step=0.5,
        )
        time_limit = s2.text_input(
            "Límite de tiempo", show(solver.get("time_limit", defaults.SOLVER["time_limit"]))
        )
        solver_name = s3.selectbox(
            "Solver",
            ["highs", "gurobi"],
            index=0 if solver.get("name", "highs") == "highs" else 1,
        )
        slack = dict(solver.get("slack") or {})
        auto_retry = st.checkbox(
            "Reintentar con holgura si es infactible (diagnóstico)",
            value=bool(slack.get("auto_retry", defaults.SOLVER_FORM["auto_retry"])),
        )

    if st.form_submit_button("Guardar", type="primary", icon=":material/save:"):
        new = copy.deepcopy(raw)
        new["scale"] = scale
        new["time"] = {**time_cfg, "periods": int(periods)}
        new["economics"] = {**economics, "discount_rate": discount / 100.0}
        put(new["economics"], "co2_price", parse(co2_price))
        new_constraints = {
            k: v
            for k, v in constraints.items()
            if k
            not in (
                "co2_cap",
                "max_investment",
                "min_self_sufficiency",
                "co2_reduction",
                "co2_reference",
            )
        }
        new_constraints["co2_cap"] = parse(co2_cap)
        put(new_constraints, "max_investment", parse(max_investment))
        if min_ss > 0:
            new_constraints["min_self_sufficiency"] = min_ss / 100.0
        if reduction > 0 and not entry.is_reference:
            ref_value = reference[0] if reference is not None else None
            if ref_value is None and current_reference is None:
                st.error("Ejecuta antes el escenario actual para fijar una reducción.")
                st.stop()
            new_constraints["co2_reduction"] = reduction / 100.0
            new_constraints["co2_reference"] = (
                f"{ref_value:.6g} t" if ref_value is not None else current_reference
            )
        new["constraints"] = new_constraints
        new["solver"] = {
            **solver,
            "name": solver_name,
            "mip_gap": mip_gap / 100.0,
            "slack": {**slack, "auto_retry": auto_retry},
        }
        put(new["solver"], "time_limit", parse(time_limit))
        save(new, "restricciones")

cap = None
with contextlib.suppress(api.ScenarioValidationError):
    cap = api.load_bundle(path).scenario.constraints.effective_co2_cap()
if cap is not None:
    st.caption(f"Tope de CO₂ efectivo: **{fmt(cap, 't/a', digits=1)}**.")

nav_footer("restricciones")
