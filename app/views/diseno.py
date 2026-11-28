"""Diseño del sistema: cómo se abastecen los consumos (tecnologías, redes, vectores).

The diagram is the source of truth of buses, components and topology: every edit goes through
``milp_energy.scenarios.diagram`` and ``api.save_diagram``, which derives the scenario YAML
(schema v1) and keeps the column order, unfinished blocks and vector groups in
``scenarios/diagrams/``. The demand blocks come from the Consumos step and are locked here.
Buses of the same vector can be merged into a group (drag one onto the other) and dissolved
(right click), so several consumptions share one supply system (ADR 0008).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st
import yaml
from components.flow_editor import flow_editor
from forms import digest, parse, put, show, show_save_message
from sections import catalog as catalog_section
from sections import series as series_section
from ui_state import (
    is_dark,
    nav_footer,
    page_header,
    require_project,
    require_scenario,
    require_step,
    step_banner,
    steps,
)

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
require_step("diseno")
path, entry = require_scenario(project)
dark = is_dark()
page_header("diseno", "Diseño del sistema energético", scenario=entry)
step_banner(steps()["diseno"])
st.markdown(
    "Añade las tecnologías y redes que abastecen los consumos y conéctalas a los buses de cada "
    "vector. Cada consumo empieza con su propio bus; **arrastra un bus sobre otro del mismo "
    "vector** para que compartan un sistema de suministro (agrupación) y usa el **clic "
    "derecho** sobre una agrupación para disolverla."
)

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    show_save_message(message, "diseño")

try:
    raw = api.load_scenario_raw(path)
except (api.MilpEnergyError, yaml.YAMLError) as exc:
    st.error(f"No se puede leer {path.name}: {exc}. Corrígelo en la pestaña YAML.")
    raw = {}
technologies = api.catalog_for_scenario(path) if raw else {}
series_columns = sorted(api.scenario_series_columns(path) or [])

tab_diagram, tab_series, tab_catalog, tab_yaml = st.tabs(
    ["Diagrama", "Series de suministro", "Catálogo de tecnologías", "YAML (avanzado)"],
    key="design_tab",
    on_change="rerun",
)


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
    if block_id in diagram.managed:
        st.caption("Este consumo se edita o elimina en el paso «Consumos».")
    elif api.dg.is_group(diagram, block_id):
        st.caption("Agrupa: " + ", ".join(api.dg.group_members(diagram, block_id)))
        if st.button("Disolver agrupación", icon=":material/call_split:", key=key + "split"):
            st.session_state.pop(SELECTED_KEY, None)
            apply(diagram, api.dg.split_group, f"disolver {block_id}", block_id)
    elif st.button("Eliminar bloque", icon=":material/delete:", key=key + "delete"):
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
        if action["id"] in diagram.managed:
            st.info("Los consumos se eliminan en el paso «Consumos».")
            return
        st.session_state.pop(SELECTED_KEY, None)
        apply(diagram, api.dg.delete_block, f"eliminar {action['id']}", action["id"])
    elif op == "merge":
        try:
            new, group = api.dg.merge_buses(diagram, action["source"], action["target"])
        except api.DiagramError as exc:
            st.error(f"No se pueden fusionar: {exc}")
            return
        st.session_state[SELECTED_KEY] = group
        persist(path, new, f"agrupación {group}")
    elif op == "split":
        st.session_state.pop(SELECTED_KEY, None)
        apply(diagram, api.dg.split_group, f"disolver {action['id']}", action["id"])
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
        group_controls(diagram)


def group_controls(diagram: api.Diagram) -> None:
    """Merge and dissolve vector groups without dragging."""
    buses = [b.id for b in diagram.column("bus")]
    if len(buses) < 2:
        return
    g1, g2, g3 = st.columns([2, 2, 1], vertical_alignment="bottom")
    source = g1.selectbox("Fusionar el bus", buses, key=f"diagram:merge:src:{path.name}")
    target = g2.selectbox("con el bus", buses, index=1, key=f"diagram:merge:dst:{path.name}")
    if g3.button("Fusionar", icon=":material/merge:", key=f"diagram:merge:{path.name}"):
        handle_action(
            diagram,
            {"op": "merge", "source": source, "target": target, "nonce": f"m:{source}:{target}"},
        )
    carriers = sorted({c for b, c in diagram.buses().items()})
    h1, h2 = st.columns([4, 1], vertical_alignment="bottom")
    carrier = h1.selectbox(
        "Fusionar todos los buses de un vector",
        carriers,
        format_func=lambda c: CARRIER_LABELS.get(c, c),
        key=f"diagram:merge:carrier:{path.name}",
    )
    if h2.button("Fusionar todos", icon=":material/merge_type:", key=f"diagram:mc:{path.name}"):
        apply(diagram, api.dg.merge_by_carrier, f"agrupar {carrier}", carrier)
    groups = [g for g in buses if api.dg.is_group(diagram, g)]
    if groups:
        s1, s2 = st.columns([4, 1], vertical_alignment="bottom")
        group = s1.selectbox("Disolver la agrupación", groups, key=f"diagram:split:{path.name}")
        if s2.button("Disolver", icon=":material/call_split:", key=f"diagram:split:b:{path.name}"):
            handle_action(diagram, {"op": "split", "id": group, "nonce": f"s:{group}"})


def diagram_tab() -> None:
    diagram = api.load_diagram(path)
    report = api.diagram_report(path, diagram)
    ids = [b.id for b in diagram.blocks]
    if st.session_state.get(SELECTED_KEY) not in ids:
        st.session_state.pop(SELECTED_KEY, None)
    selected = st.session_state.get(SELECTED_KEY)
    st.caption(
        "Arrastra tecnologías de la paleta a su columna, conéctalas desde el círculo de su "
        "borde y pulsa Supr para borrar. Los consumos vienen del paso «Consumos»."
    )
    groups = [b.id for b in diagram.column("bus") if api.dg.is_group(diagram, b.id)]
    if groups:
        st.caption(
            "Agrupaciones de vectores: "
            + " · ".join(f"**{g}** ({', '.join(api.dg.group_members(diagram, g))})" for g in groups)
        )
    view = viz.diagram_view(
        diagram, report, selected=selected, dark=dark, exclude_kinds=frozenset({"demand"})
    )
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


with tab_diagram:
    diagram_tab()
with tab_series:
    st.caption(
        "Precios, factores de emisión, factores de capacidad y temperatura que usan las "
        "tecnologías (`ts:columna`). Las demandas se generan en «Consumos»."
    )
    series_section.render(project)
with tab_catalog:
    catalog_section.render(project)
with tab_yaml:
    yaml_tab()

nav_footer("diseno")
