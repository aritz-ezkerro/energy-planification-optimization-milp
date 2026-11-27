"""Escenario (UC-3, UC-4): editar datos generales, buses y componentes; topología y YAML.

The YAML file is the only state: every form reads it, and "Guardar" writes it back through
``api.save_scenario_raw`` (schema errors block saving; other problems are reported).
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import yaml
from ui_state import is_dark, require_project

from milp_energy import api, viz

MESSAGE_KEY = "scenario_message"
BUS_FIELDS = ("bus", "input", "output", "output_el", "output_heat")
VALUE_FIELDS = ("price", "emission_factor", "max_power", "profile", "cop", "eer")
LABELS = {
    "id": "Id",
    "description": "Descripción",
    "bus": "Bus",
    "input": "Bus de entrada",
    "output": "Bus de salida",
    "output_el": "Salida eléctrica",
    "output_heat": "Salida de calor",
    "technology": "Tecnología",
    "price": "Precio",
    "emission_factor": "Factor de emisión",
    "max_power": "Potencia máxima",
    "profile": "Perfil",
    "cop": "COP (vacío = calculado con t_ambient)",
    "eer": "EER (vacío = catálogo)",
    "curtailable": "Se puede verter (curtailment)",
}
TYPE_LABELS = {
    "grid_import": "Importación de red",
    "grid_export": "Exportación a red",
    "commodity": "Suministro de combustible",
    "renewable": "Renovable",
    "heat_pump": "Bomba de calor",
    "boiler": "Caldera",
    "electric_heater": "Resistencia eléctrica",
    "chiller": "Enfriadora",
    "chp": "Cogeneración (CHP)",
    "storage": "Almacenamiento",
    "demand": "Demanda",
}
VALUE_HELP = "Número con unidad (p. ej. «45 EUR/MWh», «200 kW») o una serie «ts:columna»."


def digest(value: Any) -> str:
    """Short content hash used in widget keys, so widgets reset when the file changes."""
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:8]


def parse(text: str) -> Any:
    """Form text -> YAML value: '' -> None, numbers -> float/int, the rest stays a string."""
    text = text.strip()
    if not text:
        return None
    try:
        value = yaml.safe_load(text)
    except yaml.YAMLError:
        return text
    return value if isinstance(value, int | float | str) else text


def show(value: Any) -> str:
    return "" if value is None else str(value)


def put(target: dict[str, Any], key: str, value: Any) -> None:
    """Set ``key`` or drop it when empty (so schema defaults apply)."""
    if value is None or value in ("", {}):
        target.pop(key, None)
    else:
        target[key] = value


def save(path: Path, raw: dict[str, Any], what: str) -> None:
    saved, report = api.save_scenario_raw(path, raw)
    st.session_state[MESSAGE_KEY] = {
        "what": what,
        "saved": saved,
        "errors": report.errors,
        "warnings": report.warnings,
    }
    st.rerun()


project = require_project()
dark = is_dark()
st.title("Escenario")

scenarios = api.list_scenarios(project)
if not scenarios:
    st.info("El proyecto no tiene escenarios. Crea uno en la página «Proyecto».")
    st.stop()
path = st.selectbox("Escenario", scenarios, format_func=lambda p: p.name)

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    if not message["saved"]:
        st.error(f"No se ha guardado ({message['what']}): el esquema no es válido.")
    elif message["errors"]:
        st.warning(f"Guardado ({message['what']}), pero el escenario todavía no es válido.")
    else:
        st.success(f"Guardado ({message['what']}). Escenario válido.")
    for error in message["errors"]:
        st.markdown(f"- :red[**Error:**] {error}")
    for warning in message["warnings"]:
        st.markdown(f"- :orange[**Aviso:**] {warning}")
else:
    report = api.validate_scenario_file(path)
    if report.ok:
        st.success(f"Escenario válido ({len(report.warnings)} aviso(s)).")
    else:
        with st.expander(f"Escenario NO válido: {len(report.errors)} error(es)", expanded=True):
            for error in report.errors:
                st.markdown(f"- {error}")

try:
    raw = api.load_scenario_raw(path)
except (api.MilpEnergyError, yaml.YAMLError) as exc:
    st.error(f"No se puede leer {path.name}: {exc}. Corrígelo en la pestaña YAML.")
    raw = {}
technologies = api.catalog_for_scenario(path) if raw else {}
bus_ids = [str(b.get("id")) for b in raw.get("buses", []) or []]

tab_general, tab_buses, tab_components, tab_graph, tab_yaml = st.tabs(
    ["General", "Buses", "Componentes", "Topología", "YAML"]
)

# --- General (UC-4: economics, CO2 target, solver) --------------------------------------------
with tab_general:
    sections = {k: raw.get(k) for k in ("name", "description", "scale", "time", "economics")}
    sections |= {k: raw.get(k) for k in ("constraints", "solver", "timeseries")}
    key = f"general:{path.name}:{digest(sections)}"
    time_cfg = raw.get("time", {}) or {}
    economics = raw.get("economics", {}) or {}
    constraints = raw.get("constraints", {}) or {}
    solver = raw.get("solver", {}) or {}
    slack = solver.get("slack", {}) or {}
    series_files = [
        None,
        *[p.relative_to(project).as_posix() for p in api.list_timeseries(project)],
    ]
    current_series = raw.get("timeseries")
    if current_series not in series_files:
        series_files.append(current_series)
    with st.form(key):
        c1, c2 = st.columns(2)
        name = c1.text_input("Nombre", show(raw.get("name")))
        scale = c2.selectbox(
            "Escala",
            ["district", "building"],
            index=0 if raw.get("scale", "district") == "district" else 1,
            format_func={"district": "Distrito", "building": "Edificio"}.__getitem__,
        )
        description = st.text_area("Descripción", show(raw.get("description")), height=68)
        c3, c4 = st.columns(2)
        periods = c3.number_input(
            "Pasos horarios", min_value=24, value=int(time_cfg.get("periods", 8760)), step=24
        )
        timeseries = c4.selectbox(
            "Series temporales",
            series_files,
            index=series_files.index(current_series),
            format_func=lambda v: v or "(ninguna)",
        )
        st.markdown("**Economía y objetivo de descarbonización**")
        e1, e2, e3 = st.columns(3)
        discount = e1.number_input(
            "Tasa de descuento",
            min_value=0.0,
            max_value=1.0,
            value=float(economics.get("discount_rate", 0.05)),
            step=0.005,
            format="%.3f",
        )
        co2_price = e2.text_input("Precio del CO₂", show(economics.get("co2_price", "0 EUR/t")))
        co2_cap = e3.text_input(
            "Tope anual de CO₂ (vacío = sin tope)",
            show(constraints.get("co2_cap")),
            help="Con unidad, p. ej. «1500 t». Se prorratea si el horizonte es menor de un año.",
        )
        st.markdown("**Solver**")
        s1, s2, s3 = st.columns(3)
        solver_name = s1.selectbox(
            "Solver", ["highs", "gurobi"], index=0 if solver.get("name", "highs") == "highs" else 1
        )
        mip_gap = s2.number_input(
            "Gap MIP",
            min_value=0.0,
            max_value=1.0,
            value=float(solver.get("mip_gap", 0.01)),
            step=0.005,
            format="%.3f",
        )
        time_limit = s3.text_input("Límite de tiempo", show(solver.get("time_limit", "600 s")))
        s4, s5, s6 = st.columns(3)
        warm_start = s4.checkbox(
            "Arranque MIP (S-WARM)", value=bool(solver.get("warm_start", True))
        )
        slack_enabled = s5.checkbox(
            "Holgura desde el inicio (diagnóstico)", value=bool(slack.get("enabled", False))
        )
        auto_retry = s6.checkbox(
            "Reintentar con holgura si es infactible", value=bool(slack.get("auto_retry", True))
        )
        if st.form_submit_button("Guardar datos generales", type="primary", icon=":material/save:"):
            new = copy.deepcopy(raw)
            put(new, "name", parse(name))
            new["scale"] = scale
            put(new, "description", description.strip())
            new["time"] = {**time_cfg, "periods": int(periods)}
            put(new, "timeseries", timeseries)
            new["economics"] = {**economics, "discount_rate": discount}
            put(new["economics"], "co2_price", parse(co2_price))
            new["constraints"] = {**constraints, "co2_cap": parse(co2_cap)}
            new_slack = {**slack, "enabled": slack_enabled, "auto_retry": auto_retry}
            new["solver"] = {**solver, "name": solver_name, "mip_gap": mip_gap}
            put(new["solver"], "time_limit", parse(time_limit))
            new["solver"]["warm_start"] = warm_start
            new["solver"]["slack"] = new_slack
            save(path, new, "datos generales")

# --- Buses -------------------------------------------------------------------------------------
with tab_buses:
    buses = pd.DataFrame(raw.get("buses", []) or [], columns=["id", "carrier"])
    edited = st.data_editor(
        buses,
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key=f"buses:{path.name}:{digest(raw.get('buses'))}",
        column_config={
            "id": st.column_config.TextColumn("Id", required=True),
            "carrier": st.column_config.SelectboxColumn(
                "Vector energético", options=api.CARRIERS, required=True
            ),
        },
    )
    st.caption("Si cambias el id de un bus, actualiza también los componentes que lo usan.")
    if st.button("Guardar buses", type="primary", icon=":material/save:"):
        rows = edited.dropna(subset=["id"])
        new = copy.deepcopy(raw)
        new["buses"] = [
            {"id": str(r["id"]).strip(), "carrier": str(r["carrier"])}
            for _, r in rows.iterrows()
            if str(r["id"]).strip()
        ]
        save(path, new, "buses")


# --- Components (UC-3) -------------------------------------------------------------------------
def tech_options(kind: str, current: str | None) -> list[str]:
    category = api.COMPONENT_CATEGORY[kind]
    options = [t for t, info in technologies.items() if info["category"] == category]
    if current and current not in options:
        options.append(current)
    return options


def capacity_widgets(kind: str, capacity: dict[str, Any], key: str) -> dict[str, Any]:
    storage = kind == "storage"
    e_key, mn_key, mx_key = (
        ("existing_energy", "min_energy", "max_energy") if storage else ("existing", "min", "max")
    )
    unit = "MWh" if storage else "MW"
    st.markdown("**Capacidad**" + (" (energía)" if storage else ""))
    c1, c2 = st.columns(2)
    existing = c1.text_input(f"Existente ({unit})", show(capacity.get(e_key)), key=key + e_key)
    invest = c2.checkbox(
        "Se puede invertir", value=bool(capacity.get("invest", False)), key=key + "invest"
    )
    c3, c4, c5 = st.columns(3)
    maximum = c3.text_input(
        f"Máximo nuevo ({unit})",
        show(capacity.get(mx_key)),
        key=key + mx_key,
        help="Obligatorio si se puede invertir.",
    )
    minimum = c4.text_input(
        f"Mínimo si se instala ({unit})",
        show(capacity.get(mn_key)),
        key=key + mn_key,
        help="Hace la inversión no convexa (binaria).",
    )
    fixed = c5.text_input(
        "Coste fijo si se instala",
        show(capacity.get("fixed_cost")),
        key=key + "fixed",
        help="Con unidad, p. ej. «20000 EUR». Hace la inversión no convexa.",
    )
    out: dict[str, Any] = {}
    put(out, e_key, parse(existing))
    if invest:
        out["invest"] = True
        put(out, mx_key, parse(maximum))
        put(out, mn_key, parse(minimum))
        put(out, "fixed_cost", parse(fixed))
    return out


def operation_widgets(operation: dict[str, Any], key: str) -> dict[str, Any]:
    st.markdown("**Operación on/off**")
    o1, o2, o3, o4 = st.columns(4)
    nonconvex = o1.checkbox(
        "On/off (binaria)", value=bool(operation.get("nonconvex", False)), key=key + "nc"
    )
    min_load = o2.number_input(
        "Carga mínima", 0.0, 1.0, float(operation.get("min_load", 0.0)), 0.05, key=key + "ml"
    )
    startup = o3.text_input(
        "Coste de arranque",
        show(operation.get("startup_cost")),
        key=key + "sc",
        help="Con unidad, p. ej. «50 EUR».",
    )
    max_startups = o4.text_input(
        "Arranques máx./año", show(operation.get("max_startups")), key=key + "ms"
    )
    if not nonconvex:
        return {}
    out: dict[str, Any] = {"nonconvex": True}
    if min_load > 0:
        out["min_load"] = min_load
    put(out, "startup_cost", parse(startup))
    put(out, "max_startups", parse(max_startups))
    return out


def choice_widget(field: str, kind: str, comp: dict[str, Any], key: str) -> Any:
    """Selectbox for a bus field or the technology (keeps unknown current values visible)."""
    label = LABELS.get(field, field)
    current = str(comp.get(field))
    if field == "technology":
        options = tech_options(kind, comp.get("technology"))
        return st.selectbox(
            label,
            options,
            index=options.index(current) if current in options else 0,
            format_func=lambda t: f"{t} — {technologies.get(t, {}).get('name', '?')}",
            key=key + field,
        )
    options = [*bus_ids] if current in bus_ids else [*bus_ids, current]
    return st.selectbox(label, options, index=options.index(current), key=key + field)


def group_widget(field: str, kind: str, comp: dict[str, Any], key: str) -> Any:
    """Capacity, operation and overrides blocks."""
    if field == "capacity":
        return capacity_widgets(kind, comp.get("capacity") or {}, key + "cap.")
    if field == "operation":
        return operation_widgets(comp.get("operation") or {}, key + "op.")
    overrides = comp.get("overrides")
    return st.text_area(
        "Ajustes sobre el catálogo (YAML)",
        yaml.safe_dump(overrides, allow_unicode=True).strip() if overrides else "",
        help="Mapa de parámetros con unidad, p. ej. «capex: 900 EUR/kW».",
        key=key + field,
        height=80,
    )


def field_widget(field: str, kind: str, comp: dict[str, Any], key: str) -> Any:
    """One form widget for ``field`` of a component; returns the widget's raw value."""
    if field in BUS_FIELDS or field == "technology":
        return choice_widget(field, kind, comp, key)
    if field in ("capacity", "operation", "overrides"):
        return group_widget(field, kind, comp, key)
    label = LABELS.get(field, field)
    if field == "curtailable":
        return st.checkbox(label, bool(comp.get(field, True)), key=key + field)
    help_text = VALUE_HELP if field in VALUE_FIELDS else None
    return st.text_input(label, show(comp.get(field)), help=help_text, key=key + field)


def build_component(kind: str, values: dict[str, Any]) -> dict[str, Any] | None:
    """Component dict from the widget values; ``None`` (with an error shown) if invalid."""
    new: dict[str, Any] = {"type": kind}
    for field, value in values.items():
        if field in VALUE_FIELDS:
            put(new, field, parse(value))
        elif field == "overrides":
            try:
                mapping = yaml.safe_load(value) if value.strip() else {}
            except yaml.YAMLError as exc:
                st.error(f"Ajustes: YAML no válido ({exc}).")
                return None
            if not isinstance(mapping, dict):
                st.error("Ajustes: debe ser un mapa «parámetro: valor».")
                return None
            put(new, field, mapping)
        else:
            put(new, field, value.strip() if isinstance(value, str) else value)
    return {"id": new.pop("id", None), **new}


def component_form(index: int, comp: dict[str, Any]) -> None:
    kind = str(comp.get("type"))
    key = f"comp:{path.name}:{index}:{digest(comp)}:"
    with st.form(key + "form", border=False):
        values = {f: field_widget(f, kind, comp, key) for f in api.COMPONENT_FIELDS.get(kind, [])}
        if st.form_submit_button("Guardar componente", type="primary", icon=":material/save:"):
            new = build_component(kind, values)
            if new is not None:
                updated = copy.deepcopy(raw)
                updated["components"][index] = new
                save(path, updated, f"componente {new.get('id')}")
    with st.form(key + "delete", border=False):
        d1, d2 = st.columns([3, 1])
        confirm = d1.checkbox("Confirmo que quiero eliminar este componente", key=key + "confirm")
        if d2.form_submit_button("Eliminar", icon=":material/delete:") and confirm:
            updated = copy.deepcopy(raw)
            del updated["components"][index]
            save(path, updated, f"componente {comp.get('id')} eliminado")


with tab_components:
    components = raw.get("components", []) or []
    if components:
        st.dataframe(
            pd.DataFrame(
                {
                    "id": [c.get("id") for c in components],
                    "tipo": [
                        TYPE_LABELS.get(str(c.get("type")), c.get("type")) for c in components
                    ],
                    "buses": [
                        ", ".join(str(c[f]) for f in BUS_FIELDS if c.get(f)) for c in components
                    ],
                    "tecnología": [c.get("technology", "") for c in components],
                }
            ),
            hide_index=True,
            width="stretch",
        )
    with st.expander("Añadir componente", icon=":material/add:"), st.form(f"add:{path.name}"):
        a1, a2 = st.columns(2)
        kind = a1.selectbox("Tipo", list(api.COMPONENT_FIELDS), format_func=TYPE_LABELS.__getitem__)
        new_id = a2.text_input("Id", placeholder="p. ej. pv_cubierta")
        if st.form_submit_button("Añadir", icon=":material/add:"):
            if any(c.get("id") == new_id for c in components):
                st.error(f"Ya existe un componente «{new_id}».")
            else:
                try:
                    component = api.default_component(kind, new_id, bus_ids, technologies)
                except api.MilpEnergyError as exc:
                    st.error(str(exc))
                else:
                    updated = copy.deepcopy(raw)
                    updated.setdefault("components", []).append(component)
                    save(path, updated, f"componente {new_id} añadido")
    for i, comp in enumerate(components):
        label = f"{comp.get('id')} · {TYPE_LABELS.get(str(comp.get('type')), comp.get('type'))}"
        with st.expander(label):
            component_form(i, comp)

# --- Topology (read-only) ----------------------------------------------------------------------
with tab_graph:
    st.graphviz_chart(viz.topology_dot(raw, dark=dark), width="stretch")
    st.caption(
        "Buses coloreados por vector energético; las flechas siguen el sentido de la energía."
    )

# --- YAML (advanced) ---------------------------------------------------------------------------
with tab_yaml:
    text = path.read_text(encoding="utf-8")
    with st.form(f"yaml:{path.name}:{digest(text)}"):
        edited_text = st.text_area("YAML del escenario", text, height=480)
        if st.form_submit_button("Guardar YAML", type="primary", icon=":material/save:"):
            try:
                parsed = yaml.safe_load(edited_text)
            except yaml.YAMLError as exc:
                st.error(f"YAML no válido: {exc}")
            else:
                if not isinstance(parsed, dict):
                    st.error("El nivel superior del YAML debe ser un mapa.")
                else:
                    save(path, parsed, "YAML")
