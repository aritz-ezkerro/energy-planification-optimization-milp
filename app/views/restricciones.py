"""Restricciones del escenario: límites a la solución (C-BUDGET, C-SS, C-CO2 y C-CO2-RED) y
opciones del solver. Los parámetros del escenario y la función objetivo están en «Parámetros
generales». El paso pide una decisión explícita: al menos una restricción o «Sin
restricciones» (ADR 0009)."""

from __future__ import annotations

import contextlib
import copy
from typing import Any

import streamlit as st
import yaml
from forms import digest, put, show_save_message
from quantity import quantity_input
from ui_state import (
    PAGE_FILES,
    SOLVER_OPEN_KEY,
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
page_header("restricciones", "Límites que debe cumplir la solución, y opciones del solver.")
require_step("restricciones")
path, entry = require_scenario(project)
step_banner(steps()["restricciones"])

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    show_save_message(message, "escenario")

try:
    raw = api.load_scenario_raw(path)
except (api.MilpEnergyError, yaml.YAMLError) as exc:
    st.error(f"No se puede leer {path.name}: {exc}")
    st.stop()
constraints = dict(raw.get("constraints") or {})
solver = dict(raw.get("solver") or {})
reference = api.reference_emissions(project)
unconstrained = api.is_unconstrained(project, entry.id)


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


LIMIT, FREE = "limit", "free"
st.markdown(
    "Las restricciones limitan las soluciones admisibles. Fija al menos una o indica "
    "expresamente que este escenario se optimiza **sin restricciones**."
)
choice = st.radio(
    "¿Limitar la solución?",
    [LIMIT, FREE],
    index=1 if unconstrained else 0,
    format_func={
        LIMIT: "Sí, con una o más restricciones",
        FREE: "Sin restricciones (optimizar solo por coste)",
    }.__getitem__,
    horizontal=True,
    key=f"limit:{entry.id}:{unconstrained}",
)
if (choice == FREE) != unconstrained:
    api.set_unconstrained(project, entry.id, on=choice == FREE)
    st.rerun()
if unconstrained:
    st.info(
        "**Escenario sin restricciones.** Se optimiza solo por coste, sin presupuesto, "
        "autosuficiencia ni tope de emisiones. Si guardas una restricción abajo, dejará de serlo.",
        icon=":material/info:",
    )

# Errors of other steps (design, series...) also keep this step incomplete: send the user there.
state = steps()["restricciones"]
foreign = [
    m
    for m in state.missing
    if not any(word in m for word in ("constraints", "solver", "restricci"))
]
if foreign:
    with st.container(border=True):
        st.warning(
            "El escenario tiene errores que no son de este paso; corrígelos en «Diseño del "
            "sistema»:\n" + "\n".join(f"- {m}" for m in foreign),
            icon=":material/build:",
        )
        if st.button("Ir a «Diseño del sistema»", icon=":material/undo:"):
            st.switch_page(PAGE_FILES["diseno"])

key = f"constraints:{path.name}:{digest([constraints, solver, unconstrained])}"
with st.form(key):
    st.subheader("Económicas")
    max_investment = quantity_input(
        "Presupuesto máximo de inversión (C-BUDGET)",
        constraints.get("max_investment"),
        "money",
        key=key + ":budget",
        help="Inversión inicial total en capacidad nueva. No se anualiza. Vacío = sin límite.",
    )
    st.subheader("Energéticas")
    min_ss = st.number_input(
        "Autosuficiencia eléctrica mínima (%) (C-SS)",
        min_value=0.0,
        max_value=100.0,
        value=percent_value(constraints.get("min_self_sufficiency")),
        step=5.0,
        help="1 − importación de red / consumo eléctrico (demandas + entradas de conversores), "
        "igual que el KPI de autosuficiencia. 0 = sin restricción.",
    )
    st.subheader("Ambientales")
    e1, e2 = st.columns(2)
    co2_cap = quantity_input(
        "Tope anual de emisiones de CO₂ (C-CO2)",
        constraints.get("co2_cap"),
        "co2_mass",
        key=key + ":co2cap",
        help="Se prorratea si el horizonte es menor de un año. Vacío = sin tope.",
        container=e1,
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

    with st.expander(
        "Opciones del solver",
        icon=":material/settings:",
        expanded=bool(st.session_state.pop(SOLVER_OPEN_KEY, False)),  # set by «Ejecutar»
    ):
        s1, s2, s3 = st.columns(3)
        mip_gap = s1.number_input(
            "Gap MIP (%)",
            min_value=0.0,
            max_value=100.0,
            value=percent_value(solver.get("mip_gap", defaults.SOLVER["mip_gap"])),
            step=0.5,
        )
        time_limit = quantity_input(
            "Límite de tiempo",
            solver.get("time_limit", defaults.SOLVER["time_limit"]),
            "duration",
            key=key + ":time",
            container=s2,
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
        new_constraints = {k: v for k, v in constraints.items() if k not in api.CONSTRAINT_KEYS}
        new_constraints["co2_cap"] = co2_cap
        put(new_constraints, "max_investment", max_investment)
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
        put(new["solver"], "time_limit", time_limit)
        if unconstrained and api.has_constraints(new):
            api.set_unconstrained(project, entry.id, on=False)
            new["constraints"] = new_constraints  # the form wins over the restored values
        save(new, "restricciones")

cap = None
with contextlib.suppress(api.ScenarioValidationError):
    cap = api.load_bundle(path).scenario.constraints.effective_co2_cap()
if cap is not None:
    st.caption(f"Tope de CO₂ efectivo: **{fmt(cap, 't/a', digits=1)}**.")

nav_footer("restricciones")
