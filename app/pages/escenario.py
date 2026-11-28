"""Escenario (UC-3, UC-4): datos generales, diagrama de flujo, variantes, barridos y YAML.

The diagram is the source of truth of buses, components and topology: every edit goes through
``milp_energy.scenarios.diagram`` and ``api.save_diagram``, which derives the scenario YAML
(schema v1) and keeps the column order and unfinished blocks in ``scenarios/diagrams/``.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import derived_ui
import streamlit as st
import yaml
from components.flow_editor import flow_editor
from forms import digest, parse, put, show, show_save_message
from ui_state import SCENARIO_KEY, is_dark, require_project, require_step, step_banner, steps

from milp_energy import api, viz
from milp_energy.viz import CARRIER_LABELS, TYPE_LABELS

defaults = api.defaults

MESSAGE_KEY = "scenario_message"
SELECTED_KEY = "diagram_selected"
NONCE_KEY = "diagram_nonce"
BUS_FIELDS = ("bus", "input", "output", "output_el", "output_heat")
VALUE_FIELDS = ("price", "emission_factor", "max_power", "profile", "cop", "eer")
#: Value fields that may reference a series of Entradas (``ts:<column>``).
SERIES_FIELDS = ("price", "emission_factor", "profile", "cop", "eer")
CONSTANT = "(valor constante)"
LABELS = {
    "id": "Id",
    "description": "Descripción",
    "bus": "Bus",
    "input": "Bus de entrada",
    "output": "Bus de salida",
    "output_el": "Salida eléctrica",
    "output_heat": "Salida de calor",
    "technology": "Tecnología (del catálogo)",
    "price": "Precio",
    "emission_factor": "Factor de emisión",
    "max_power": "Potencia máxima",
    "profile": "Perfil",
    "cop": "COP (vacío = calculado con t_ambient)",
    "eer": "EER (vacío = catálogo)",
    "curtailable": "Se puede verter (curtailment)",
}
VALUE_HELP = "Número con unidad (p. ej. «45 EUR/MWh», «200 kW») o una serie «ts:columna»."


def remember(what: str, saved: bool, report: api.ValidationReport) -> None:
    st.session_state[MESSAGE_KEY] = {
        "what": what,
        "saved": saved,
        "errors": report.errors,
        "warnings": report.warnings,
    }


def save(path: Path, raw: dict[str, Any], what: str) -> None:
    saved, report = api.save_scenario_raw(path, raw)
    remember(what, saved, report)
    st.rerun()


def persist(path: Path, diagram: api.Diagram, what: str) -> None:
    saved, report = api.save_diagram(path, diagram)
    remember(what, saved, report)
    st.rerun()


project = require_project()
require_step("escenario")
dark = is_dark()
st.title("Escenario")

scenarios = api.list_scenarios(project)
if not scenarios:
    st.info("El proyecto no tiene escenarios. Crea el escenario por defecto para empezar.")
    if st.button("Crear escenario por defecto", type="primary", icon=":material/bolt:"):
        api.add_template_scenario(project, "community", defaults.SCENARIO_NAME)
        st.rerun()
    st.stop()
options = [str(p) for p in scenarios]
if st.session_state.get(SCENARIO_KEY) not in options:
    st.session_state[SCENARIO_KEY] = options[0]
path = Path(
    st.selectbox("Escenario", options, format_func=lambda p: Path(p).name, key=SCENARIO_KEY)
)
step_banner(steps()["escenario"])

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    show_save_message(message, "escenario")

try:
    raw = api.load_scenario_raw(path)
except (api.MilpEnergyError, yaml.YAMLError) as exc:
    st.error(f"No se puede leer {path.name}: {exc}. Corrígelo en la pestaña YAML.")
    raw = {}
technologies = api.catalog_for_scenario(path) if raw else {}
series_columns = sorted(api.scenario_series_columns(path) or [])

tab_general, tab_diagram, tab_variants, tab_sweeps, tab_yaml = st.tabs(
    ["General", "Diagrama", "Variantes", "Barridos", "YAML"], key="scenario_tab", on_change="rerun"
)


# --- General (UC-4: economics, CO2 target, solver) --------------------------------------------
def general_tab() -> None:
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
            index=0 if raw.get("scale", defaults.PROJECT_SCALE) == "district" else 1,
            format_func={"district": "Distrito", "building": "Edificio"}.__getitem__,
        )
        description = st.text_area("Descripción", show(raw.get("description")), height=68)
        c3, c4 = st.columns(2)
        periods = c3.number_input(
            "Pasos horarios",
            min_value=24,
            value=int(time_cfg.get("periods", defaults.TIME["periods"])),
            step=24,
        )
        timeseries = c4.selectbox(
            "Series temporales (de Entradas)",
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
            value=float(economics.get("discount_rate", defaults.ECONOMICS["discount_rate"])),
            step=0.005,
            format="%.3f",
        )
        co2_price = e2.text_input(
            "Precio del CO₂", show(economics.get("co2_price", defaults.ECONOMICS["co2_price"]))
        )
        co2_cap = e3.text_input(
            "Tope anual de CO₂ (vacío = sin tope)",
            show(constraints.get("co2_cap")),
            help="Con unidad, p. ej. «1500 t». Se prorratea si el horizonte es menor de un año.",
        )
        new_solver = solver_widgets(solver, slack)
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
            new["solver"] = new_solver
            save(path, new, "datos generales")


def solver_widgets(solver: dict[str, Any], slack: dict[str, Any]) -> dict[str, Any]:
    """Solver options of the General form; returns the new ``solver`` mapping."""
    form_defaults = defaults.SOLVER_FORM
    st.markdown("**Solver**")
    s1, s2, s3 = st.columns(3)
    solver_name = s1.selectbox(
        "Solver",
        ["highs", "gurobi"],
        index=0 if solver.get("name", defaults.SOLVER["name"]) == "highs" else 1,
    )
    mip_gap = s2.number_input(
        "Gap MIP",
        min_value=0.0,
        max_value=1.0,
        value=float(solver.get("mip_gap", defaults.SOLVER["mip_gap"])),
        step=0.005,
        format="%.3f",
    )
    time_limit = s3.text_input(
        "Límite de tiempo", show(solver.get("time_limit", defaults.SOLVER["time_limit"]))
    )
    s4, s5, s6 = st.columns(3)
    warm_start = s4.checkbox(
        "Arranque MIP (S-WARM)",
        value=bool(solver.get("warm_start", form_defaults["warm_start"])),
    )
    slack_enabled = s5.checkbox(
        "Holgura desde el inicio (diagnóstico)",
        value=bool(slack.get("enabled", form_defaults["slack_enabled"])),
    )
    auto_retry = s6.checkbox(
        "Reintentar con holgura si es infactible",
        value=bool(slack.get("auto_retry", form_defaults["auto_retry"])),
    )
    new_slack = {**slack, "enabled": slack_enabled, "auto_retry": auto_retry}
    new_solver = {**solver, "name": solver_name, "mip_gap": mip_gap}
    put(new_solver, "time_limit", parse(time_limit))
    new_solver["warm_start"] = warm_start
    new_solver["slack"] = new_slack
    return new_solver


# --- block forms (component fields; connections are edited in the diagram) --------------------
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


def series_widget(field: str, comp: dict[str, Any], key: str) -> tuple[str, str]:
    """A series of Entradas (``ts:<column>``) or a constant value: (choice, constant text)."""
    label = LABELS.get(field, field)
    current = comp.get(field)
    options = [CONSTANT, *(f"ts:{c}" for c in series_columns)]
    if isinstance(current, str) and current.startswith("ts:") and current not in options:
        options.append(current)
    index = options.index(current) if current in options else 0
    c1, c2 = st.columns(2)
    choice = c1.selectbox(f"{label}: serie de Entradas", options, index=index, key=key + field)
    constant = "" if index else show(current)
    text = c2.text_input(
        f"{label}: valor constante", constant, help=VALUE_HELP, key=key + field + ":const"
    )
    return choice, text


def group_widget(field: str, kind: str, comp: dict[str, Any], key: str) -> Any:
    """Technology (from the catalogue), capacity, operation and overrides blocks."""
    if field == "technology":
        options = tech_options(kind, comp.get("technology"))
        current = str(comp.get("technology"))
        return st.selectbox(
            LABELS["technology"],
            options,
            index=options.index(current) if current in options else 0,
            format_func=lambda t: f"{t} — {technologies.get(t, {}).get('name', '?')}",
            key=key + field,
        )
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
    label = LABELS.get(field, field)
    if field in ("technology", "overrides", "capacity", "operation"):
        return group_widget(field, kind, comp, key)
    if field == "curtailable":
        return st.checkbox(label, bool(comp.get(field, True)), key=key + field)
    if field in SERIES_FIELDS:
        return series_widget(field, comp, key)
    help_text = VALUE_HELP if field in VALUE_FIELDS else None
    return st.text_input(label, show(comp.get(field)), help=help_text, key=key + field)


def build_component(kind: str, values: dict[str, Any]) -> dict[str, Any] | None:
    """Component dict from the widget values; ``None`` (with an error shown) if invalid."""
    new: dict[str, Any] = {"type": kind}
    for field, value in values.items():
        if field in SERIES_FIELDS:
            choice, text = value
            put(new, field, parse(text) if choice == CONSTANT else choice)
        elif field in VALUE_FIELDS:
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


def apply(diagram: api.Diagram, edit: Any, what: str, *args: Any) -> None:
    """Apply a diagram edit and save; a refused edit shows why and changes nothing."""
    try:
        new = edit(diagram, *args)
    except api.DiagramError as exc:
        st.error(f"No se puede {what}: {exc}")
        return
    persist(path, new, what)


def block_form(diagram: api.Diagram, block_id: str) -> None:
    block = diagram.block(block_id)
    key = f"block:{path.name}:{block_id}:{digest(block.data)}:"
    if block.is_bus:
        with st.form(key + "form", border=False):
            new_id = st.text_input("Id", block_id, key=key + "id")
            carriers = api.CARRIERS
            current = str(block.data.get("carrier"))
            carrier = st.selectbox(
                "Vector energético",
                carriers,
                index=carriers.index(current) if current in carriers else 0,
                format_func=lambda c: CARRIER_LABELS.get(c, c),
                key=key + "carrier",
            )
            if st.form_submit_button("Guardar bus", type="primary", icon=":material/save:"):
                apply(
                    diagram,
                    api.dg.update_block,
                    f"bus {new_id}",
                    block_id,
                    {"id": new_id, "carrier": carrier},
                )
    else:
        kind = block.kind
        ports = [f for f in api.COMPONENT_FIELDS.get(kind, []) if f in BUS_FIELDS]
        st.caption(
            "Conexiones (se editan en el diagrama): "
            + ", ".join(f"{LABELS.get(p, p)} = {block.data.get(p, '—')}" for p in ports)
        )
        with st.form(key + "form", border=False):
            values = {
                f: field_widget(f, kind, block.data, key)
                for f in api.COMPONENT_FIELDS.get(kind, [])
                if f not in BUS_FIELDS
            }
            if st.form_submit_button("Guardar bloque", type="primary", icon=":material/save:"):
                new = build_component(kind, values)
                if new is not None:
                    apply(diagram, api.dg.update_block, f"bloque {new['id']}", block_id, new)
    if st.button("Eliminar bloque", icon=":material/delete:", key=key + "delete"):
        st.session_state.pop(SELECTED_KEY, None)
        apply(diagram, api.dg.delete_block, f"eliminar {block_id}", block_id)


def handle_action(diagram: api.Diagram, action: dict[str, Any]) -> None:
    """Apply one gesture of the editor (each action carries a nonce; replays are ignored)."""
    if action.get("nonce") == st.session_state.get(NONCE_KEY):
        return
    st.session_state[NONCE_KEY] = action.get("nonce")
    op = action.get("op")
    if op == "select":
        st.session_state[SELECTED_KEY] = action.get("id")
        st.rerun()
    elif op == "add":
        try:
            new, block_id = api.dg.add_block(
                diagram, str(action.get("preset")), index=action.get("index")
            )
        except api.DiagramError as exc:
            st.error(f"No se puede añadir el bloque: {exc}")
            return
        st.session_state[SELECTED_KEY] = block_id
        persist(path, new, f"bloque {block_id} añadido")
    elif op == "move":
        apply(diagram, api.dg.move_block, "mover", action["id"], int(action["index"]))
    elif op == "connect":
        apply(diagram, api.dg.connect, "conectar", action["source"], action["target"])
    elif op == "delete_block":
        st.session_state.pop(SELECTED_KEY, None)
        apply(diagram, api.dg.delete_block, f"eliminar {action['id']}", action["id"])
    elif op == "delete_edge":
        apply(diagram, api.dg.disconnect, "desconectar", action["source"], action["target"])


def manual_controls(diagram: api.Diagram) -> None:
    """The same edits without drag and drop (keyboard users and tests)."""
    with st.expander("Editar sin arrastrar", icon=":material/keyboard:"):
        a1, a2 = st.columns([3, 1], vertical_alignment="bottom")
        preset = a1.selectbox(
            "Añadir bloque",
            list(defaults.BLOCK_PRESETS),
            format_func=lambda p: (
                f"{defaults.BLOCK_PRESETS[p]['group']} · {defaults.BLOCK_PRESETS[p]['label']}"
            ),
            key=f"diagram:add:{path.name}",
        )
        if a2.button("Añadir", icon=":material/add:", key=f"diagram:add:btn:{path.name}"):
            handle_action(diagram, {"op": "add", "preset": preset, "nonce": f"manual:{preset}"})
        ids = [b.id for b in diagram.blocks]
        c1, c2, c3 = st.columns([2, 2, 1], vertical_alignment="bottom")
        source = c1.selectbox("Conectar desde", ids, key=f"diagram:src:{path.name}")
        target = c2.selectbox("hasta", ids, key=f"diagram:dst:{path.name}")
        if c3.button("Conectar", icon=":material/link:", key=f"diagram:connect:{path.name}"):
            apply(diagram, api.dg.connect, "conectar", source, target)


def diagram_tab() -> None:
    diagram = api.load_diagram(path)
    report = api.diagram_report(path, diagram)
    ids = [b.id for b in diagram.blocks]
    if st.session_state.get(SELECTED_KEY) not in ids:
        st.session_state.pop(SELECTED_KEY, None)
    selected = st.session_state.get(SELECTED_KEY)
    st.caption(
        "Arrastra bloques de la paleta a su columna, conéctalos desde el círculo de su borde y "
        "pulsa Supr para borrar. Cada bloque debe estar configurado y conectado."
    )
    view = viz.diagram_view(diagram, report, selected=selected, dark=dark)
    action = flow_editor(view, key=f"flow:{path.name}")
    if action is not None:
        handle_action(diagram, action)
    manual_controls(diagram)
    if report.ok:
        st.success("Diagrama completo: todos los bloques están configurados y conectados.")
    else:
        with st.expander(f"Diagrama incompleto: {len(report.messages())} problema(s)"):
            for problem in report.messages():
                st.markdown(f"- {problem}")
    st.selectbox(
        "Bloque seleccionado",
        ids,
        index=None,
        placeholder="Haz clic en un bloque del diagrama",
        format_func=lambda b: f"{b} · {TYPE_LABELS.get(diagram.block(b).kind, '')}",
        key=SELECTED_KEY,
    )
    if st.session_state.get(SELECTED_KEY):
        block_form(diagram, str(st.session_state[SELECTED_KEY]))


def yaml_tab() -> None:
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


with tab_general:
    general_tab()
with tab_diagram:
    diagram_tab()
with tab_variants:
    derived_ui.variants_tab(project, path, raw)
with tab_sweeps:
    derived_ui.sweeps_tab(project, path, raw)
with tab_yaml:
    yaml_tab()

st.divider()
with st.expander("Restaurar valores por defecto", icon=":material/restart_alt:"):
    st.caption(
        f"Sustituye {path.name} por el escenario por defecto (comunidad con FV, batería, bomba "
        "de calor y caldera) y descarta la disposición del diagrama."
    )
    with st.form("scenario:restore", border=False):
        confirm = st.checkbox("Confirmo que quiero sobrescribir el escenario")
        if st.form_submit_button("Restaurar escenario", icon=":material/restart_alt:") and confirm:
            api.restore_default_scenario(path)
            st.session_state.pop(SELECTED_KEY, None)
            st.rerun()
