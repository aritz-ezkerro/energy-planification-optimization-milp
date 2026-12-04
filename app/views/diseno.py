"""Diseño del sistema: cómo se abastecen los consumos (tecnologías, redes, vectores).

The diagram is the source of truth of buses, components and topology: every edit goes through
``milp_energy.scenarios.diagram`` and ``api.save_diagram``, which derives the scenario YAML
(schema v1) and keeps the column order, unfinished blocks and vector groups in
``scenarios/diagrams/``. The demand blocks come from the Consumos step and are locked here.
Buses of the same vector can be merged into a group (drag one onto the other) and dissolved
(right click), so several consumptions share one supply system (ADR 0008).

Conexiones has two levels (ADR 0012): the cells (one square per building type, by sector,
plus the common one) and, after clicking a square, the blocks of that cell with the links to
the other cells as ports on the border. The level lives in ``session_state[SCOPE_KEY]``.
"""

from __future__ import annotations

import uuid
from functools import partial
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import yaml
from cells_view import render_cell
from components.flow_editor import flow_editor
from design_scope import (
    CELL_PRESETS,
    COMMON,
    ENTITY_PRESETS,
    allowed_presets,
    breadcrumb,
    entity_of,
    scope_of,
    scope_report,
)
from forms import digest, put, show, show_save_message
from quantity import number_input, quantity_input, split
from sections import catalog as catalog_section
from sections import series as series_section
from style import how_it_works, illustration
from ui_state import (
    is_dark,
    nav_footer,
    page_header,
    plural,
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
#: Value fields that may reference a series of Entradas (``ts:<column>``).
SERIES_FIELDS = ("price", "emission_factor", "profile", "cop", "eer")
CONSTANT = "(valor constante)"
LABELS = {
    "description": "Nombre",
    "entity": "Celda",
    "subtype": "Subtipo",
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
    "cop": "COP (vacío = calculado con la temperatura exterior)",
    "eer": "EER (vacío = el del catálogo)",
    "curtailable": "Permitir vertido de excedentes",
}
#: Fields that are a quantity with a unit (see ``quantity.UNITS``).
QUANTITY_KIND = {"price": "price", "emission_factor": "emission_factor", "max_power": "power"}
#: Catalogue values a component may change (``overrides``): field -> quantity kind.
_COSTS = [("capex", "capex"), ("fom", "fom"), ("lifetime", "lifetime")]
OVERRIDE_FIELDS: dict[str, list[tuple[str, str]]] = {
    "renewable": _COSTS,
    "heat_pump": _COSTS,
    "boiler": [*_COSTS, ("efficiency", "fraction")],
    "electric_heater": [*_COSTS, ("efficiency", "fraction")],
    "chiller": _COSTS,
    "chp": [*_COSTS, ("efficiency_el", "fraction"), ("efficiency_th", "fraction")],
    "storage": [
        ("capex_energy", "capex_energy"),
        ("capex_power", "capex"),
        ("fom", "fom"),
        ("lifetime", "lifetime"),
        ("efficiency_charge", "fraction"),
        ("efficiency_discharge", "fraction"),
    ],
}
OVERRIDE_LABELS = {
    "capex": "CAPEX",
    "capex_energy": "CAPEX de energía",
    "capex_power": "CAPEX de potencia",
    "fom": "O&M fijo",
    "lifetime": "Vida útil",
    "efficiency": "Rendimiento",
    "efficiency_el": "Rendimiento eléctrico",
    "efficiency_th": "Rendimiento térmico",
    "efficiency_charge": "Rendimiento de carga",
    "efficiency_discharge": "Rendimiento de descarga",
}
COMMON_SECTION = COMMON
PENDING_KEY = "diagram_pending_add"
DELETE_KEY = "diagram_pending_delete"
#: Level of the Conexiones diagram: ``None`` = the cells, else the key of the cell inside.
SCOPE_KEY = "design_scope"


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
page_header("diseno", "Cómo se abastecen los consumos: tecnologías, redes y vectores.")
require_step("diseno")
path, entry = require_scenario(project)
dark = is_dark()
step_banner(steps()["diseno"])
how_it_works(
    "En **Conexiones**, cada cuadrado es una celda: un tipo de edificio o lo común y externo. "
    "**Haz clic en una celda para entrar**, añadir sus equipos y conectarlos a los buses de cada "
    "vector; **arrastra un bus sobre otro del mismo vector** para que compartan un sistema de "
    "suministro (agrupación) y usa el **clic derecho** sobre una agrupación para disolverla."
)

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    show_save_message(message, "diseño")

try:
    raw = api.load_scenario_raw(path)
except (api.MilpEnergyError, yaml.YAMLError) as exc:
    st.error(
        f"No se puede leer el escenario: {exc}. Corrígelo en «YAML (avanzado)», al final de "
        "la página."
    )
    raw = {}
technologies = api.catalog_for_scenario(path) if raw else {}
series_columns = sorted(api.scenario_series_columns(path) or [])

tab_diagram, tab_series, tab_catalog = st.tabs(
    ["Conexiones", "Series de suministro", "Catálogo de tecnologías"],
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
    size = "energy" if storage else "power"
    st.markdown("**Capacidad**" + (" (energía)" if storage else ""))
    c1, c2 = st.columns(2, vertical_alignment="bottom")
    existing = quantity_input("Existente", capacity.get(e_key), size, key=key + e_key, container=c1)
    invest = c2.checkbox(
        "Se puede invertir", value=bool(capacity.get("invest", False)), key=key + "invest"
    )
    # Fields that only apply when investing are disabled (not silently dropped) without it.
    off = None if invest else "Marca «Se puede invertir» para usarlo."
    c3, c4, c5 = st.columns(3)
    maximum = quantity_input(
        "Máximo nuevo",
        capacity.get(mx_key),
        size,
        key=key + mx_key,
        help=off or "Obligatorio si se puede invertir.",
        container=c3,
        disabled=not invest,
    )
    minimum = quantity_input(
        "Mínimo si se instala",
        capacity.get(mn_key),
        size,
        key=key + mn_key,
        help=off or "Hace la inversión no convexa (binaria).",
        container=c4,
        disabled=not invest,
    )
    fixed = quantity_input(
        "Coste fijo si se instala",
        capacity.get("fixed_cost"),
        "money",
        key=key + "fixed",
        help=off or "Hace la inversión no convexa.",
        container=c5,
        disabled=not invest,
    )
    out: dict[str, Any] = {}
    put(out, e_key, existing)
    if invest:
        out["invest"] = True
        put(out, mx_key, maximum)
        put(out, mn_key, minimum)
        put(out, "fixed_cost", fixed)
    return out


def operation_widgets(operation: dict[str, Any], key: str) -> dict[str, Any]:
    st.markdown("**Operación on/off**")
    o1, o2, o3, o4 = st.columns(4, vertical_alignment="bottom")
    nonconvex = o1.checkbox(
        "Encendido/apagado (on/off)",
        value=bool(operation.get("nonconvex", False)),
        key=key + "nc",
        help="La unidad funciona por encima de su carga mínima o está apagada (binaria).",
    )
    off = None if nonconvex else "Marca «Encendido/apagado» para usarlo."
    min_load = o2.number_input(
        "Carga mínima (%)",
        0.0,
        100.0,
        100.0 * float(operation.get("min_load", 0.0)),
        5.0,
        key=key + "ml",
        disabled=not nonconvex,
        help=off,
    )
    startup = quantity_input(
        "Coste de arranque",
        operation.get("startup_cost"),
        "money",
        key=key + "sc",
        container=o3,
        disabled=not nonconvex,
        help=off,
    )
    max_startups = number_input(
        "Arranques máx./año",
        operation.get("max_startups"),
        key=key + "ms",
        integer=True,
        container=o4,
        disabled=not nonconvex,
        help=off,
    )
    if not nonconvex:
        return {}
    out: dict[str, Any] = {"nonconvex": True}
    if min_load > 0:
        out["min_load"] = min_load / 100.0
    put(out, "startup_cost", startup)
    put(out, "max_startups", max_startups)
    return out


def constant_widget(field: str, current: Any, key: str, container: Any = None) -> Any:
    """Constant value of a field: a quantity with its unit, or a plain number."""
    label = LABELS.get(field, field)
    if field in QUANTITY_KIND:
        return quantity_input(
            label, current, QUANTITY_KIND[field], key=key, container=container, min_value=None
        )
    return number_input(label, current, key=key, container=container)


def series_widget(field: str, comp: dict[str, Any], key: str) -> Any:
    """A supply series (``ts:<column>``) or a constant value; returns the value to save."""
    label = LABELS.get(field, field)
    current = comp.get(field)
    options = [CONSTANT, *(f"ts:{c}" for c in series_columns)]
    if isinstance(current, str) and current.startswith("ts:") and current not in options:
        options.append(current)
    index = options.index(current) if current in options else 0
    c1, c2 = st.columns(2, vertical_alignment="bottom")
    choice = c1.selectbox(
        f"{label}: origen",
        options,
        index=index,
        key=key + field,
        format_func=lambda o: "Valor constante" if o == CONSTANT else f"Serie horaria: {o[3:]}",
    )
    if choice != CONSTANT:
        c2.caption(f"Serie horaria «{choice[3:]}» de «Series de suministro».")
        return choice
    return constant_widget(field, None if index else current, key + field + ":const", c2)


def overrides_widget(kind: str, overrides: dict[str, Any], key: str) -> dict[str, Any]:
    """Catalogue values this component changes (empty = the catalogue's)."""
    fields = OVERRIDE_FIELDS.get(kind, [])
    out = {k: v for k, v in overrides.items() if k not in dict(fields)}
    if not fields:
        return out
    with st.expander("Ajustar valores del catálogo (opcional)", icon=":material/tune:"):
        st.caption("Vacío = el valor del catálogo para esta tecnología.")
        cols = st.columns(3)
        for n, (name, quantity) in enumerate(fields):
            container = cols[n % 3]
            label = OVERRIDE_LABELS.get(name, name)
            if quantity == "fraction":
                value: Any = number_input(
                    label, overrides.get(name), key=key + name, container=container, percent=True
                )
            else:
                value = quantity_input(
                    label, overrides.get(name), quantity, key=key + name, container=container
                )
            put(out, name, value)
    return out


def group_widget(field: str, kind: str, comp: dict[str, Any], key: str) -> Any:
    """Technology (from the catalogue), capacity, operation and overrides blocks."""
    if field == "technology":
        options = tech_options(kind, comp.get("technology"))
        current = str(comp.get("technology"))
        return st.selectbox(
            LABELS["technology"],
            options,
            index=options.index(current) if current in options else 0,
            format_func=lambda t: str(technologies.get(t, {}).get("name") or t),
            key=key + field,
        )
    if field == "capacity":
        return capacity_widgets(kind, comp.get("capacity") or {}, key + "cap.")
    if field == "operation":
        return operation_widgets(comp.get("operation") or {}, key + "op.")
    return overrides_widget(kind, dict(comp.get("overrides") or {}), key + "ovr.")


def entity_names(diagram: api.Diagram | None = None) -> dict[str, str]:
    """Entity id -> name of the cells of the design (none if the consumptions are broken)."""
    try:
        cells = api.design_cells(path, diagram)
    except api.MilpEnergyError:
        return {}
    return {c.key: c.name for c in cells if c.section != COMMON_SECTION}


def entity_widget(current: Any, key: str) -> Any:
    """Cell of a component: «Común» (``None``) or one of the entities, by name."""
    names = entity_names()
    options: list[str | None] = [None, *names]
    if current and current not in names:
        options.append(str(current))
    return st.selectbox(
        LABELS["entity"],
        options,
        index=options.index(current) if current in options else 0,
        format_func=lambda e: "Común" if e is None else names.get(e, str(e)),
        key=key + "entity",
    )


def cell_subtypes(entity: Any) -> dict[str, str]:
    """Subtype id -> name of the building subtypes of a cell (none for the common one)."""
    if not entity:
        return {}
    try:
        cells = api.design_cells(path)
    except api.MilpEnergyError:
        return {}
    cell = next((c for c in cells if c.key == entity), None)
    return {} if cell is None else {s.id: s.name for s in cell.subtypes}


def subtype_choice(subtypes: dict[str, str], key: str, current: Any = None) -> str | None:
    """«Subtipo» of the equipment of a cell with building subtypes (``None`` = the whole
    type); nothing is shown, and ``None`` returned, when the cell has no subtypes."""
    options: list[str | None] = [None, *subtypes]
    if current and current not in options:
        options.append(str(current))  # a subtype that no longer exists stays visible
    if len(options) == 1:
        return None
    chosen: str | None = st.selectbox(
        LABELS["subtype"],
        options,
        index=options.index(current) if current in options else 0,
        format_func=lambda s: "Todo el tipo" if s is None else subtypes.get(s, str(s)),
        key=key,
        help="Equipo de un subtipo: se conecta a su bus de calor y su máximo nuevo parte de la "
        "punta de calor del subtipo.",
    )
    return chosen


def cell_widget(field: str, comp: dict[str, Any], key: str) -> Any:
    """Cell (``entity``) or building subtype (``subtype``) of a component."""
    if field == "entity":
        return entity_widget(comp.get("entity"), key)
    entity = comp.get("entity")
    # keyed by cell: changing the cell in the same form starts the subtype again
    return subtype_choice(cell_subtypes(entity), f"{key}subtype:{entity or ''}", comp.get(field))


def field_widget(field: str, kind: str, comp: dict[str, Any], key: str) -> Any:
    """One form widget for ``field`` of a component; returns the value to save."""
    label = LABELS.get(field, field)
    if field in ("entity", "subtype"):
        return cell_widget(field, comp, key)
    if field in ("technology", "overrides", "capacity", "operation"):
        return group_widget(field, kind, comp, key)
    if field == "curtailable":
        return st.checkbox(label, bool(comp.get(field, True)), key=key + field)
    if field in SERIES_FIELDS:
        return series_widget(field, comp, key)
    if field in QUANTITY_KIND:
        return quantity_input(label, comp.get(field), QUANTITY_KIND[field], key=key + field)
    return st.text_input(label, show(comp.get(field)), key=key + field)


def build_component(kind: str, values: dict[str, Any]) -> dict[str, Any]:
    """Component dict from the widget values (empty values are left out)."""
    new: dict[str, Any] = {"type": kind}
    for field, value in values.items():
        put(new, field, value.strip() if isinstance(value, str) else value)
    return {"id": new.pop("id", None), **new}


def missing_specs(kind: str, component: dict[str, Any]) -> list[str]:
    """Specifications a new technology must have before it is added to the diagram."""
    problems: list[str] = []
    capacity = component.get("capacity") or {}
    if "capacity" in api.COMPONENT_FIELDS.get(kind, []):
        e_key, mx_key = (
            ("existing_energy", "max_energy")
            if kind == "storage"
            else (
                "existing",
                "max",
            )
        )
        if not (split(capacity.get(e_key))[0] or 0) and not capacity.get("invest"):
            problems.append("indica una capacidad existente o permite invertir")
        if capacity.get("invest") and not capacity.get(mx_key):
            problems.append("indica el máximo nuevo (obligatorio al invertir)")
    fields = api.COMPONENT_FIELDS.get(kind, [])
    if "price" in fields and kind != "demand" and component.get("price") is None:
        problems.append("indica el precio")
    if "emission_factor" in fields and component.get("emission_factor") is None:
        problems.append("indica el factor de emisión")
    if kind == "renewable" and "profile" in fields and component.get("profile") is None:
        problems.append("indica el perfil de producción")
    probe = {k: v for k, v in component.items() if k != "id"}
    problems += [f"esquema: {p}" for p in api.dg.schema_problems({"id": "nuevo", **probe})]
    return problems


def apply(diagram: api.Diagram, edit: Any, what: str, *args: Any, saved: str | None = None) -> None:
    """Apply a diagram edit and save; a refused edit shows why and changes nothing.

    ``what`` completes «No se puede …»; ``saved`` (default ``what``) names the saved change.
    """
    try:
        new = edit(diagram, *args)
    except api.DiagramError as exc:
        st.error(f"No se puede {what}: {exc}")
        return
    persist(path, new, saved or what)


def name_of(diagram: api.Diagram, block_id: str) -> str:
    """What the user calls a block (never its id when there is a name)."""
    return viz.block_label(diagram, block_id)


def component_values(kind: str, data: dict[str, Any], key: str) -> dict[str, Any]:
    """The field widgets of a component (but its id and connections) and their values."""
    values: dict[str, Any] = {}
    for f in api.COMPONENT_FIELDS.get(kind, []):
        if f in BUS_FIELDS or f == "id":
            continue
        comp = data
        if f == "subtype" and values.get("entity") != data.get("entity"):
            # the «Celda» chosen above changed: the subtypes are those of the new cell
            comp = {**data, "entity": values.get("entity"), "subtype": None}
        values[f] = field_widget(f, kind, comp, key)
    return values


@st.fragment
def block_form(diagram: api.Diagram, block_id: str) -> None:
    """Fields of the selected block. Not an ``st.form``: «Se puede invertir» and «On/off»
    enable their dependent fields at once; the fragment keeps those reruns local."""
    block = diagram.block(block_id)
    name = name_of(diagram, block_id)
    key = f"block:{path.name}:{block_id}:{digest(block.data)}:"
    if block.is_bus:
        carriers = api.CARRIERS
        current = str(block.data.get("carrier"))
        carrier = st.selectbox(
            "Vector energético",
            carriers,
            index=carriers.index(current) if current in carriers else 0,
            format_func=lambda c: CARRIER_LABELS.get(c, c),
            key=key + "carrier",
        )
        if st.button("Guardar bus", type="primary", icon=":material/save:", key=key + "save"):
            apply(
                diagram,
                api.dg.update_block,
                f"guardar «{name}»",
                block_id,
                {"id": block_id, "carrier": carrier},
                saved=f"«{name}»",
            )
    elif block_id in diagram.managed_equipment:
        # the existing heating of a building subtype: generated from Consumos, read only here
        st.caption(f"**{name}** · {TYPE_LABELS.get(block.kind, block.kind)}")
    else:
        kind = block.kind
        ports = [f for f in api.COMPONENT_FIELDS.get(kind, []) if f in BUS_FIELDS]
        st.caption(
            "Conexiones (se editan en el diagrama): "
            + ", ".join(
                f"{LABELS.get(p, p)}: "
                + (name_of(diagram, str(block.data[p])) if block.data.get(p) else "sin conectar")
                for p in ports
            )
        )
        values = component_values(kind, block.data, key)
        if st.button("Guardar bloque", type="primary", icon=":material/save:", key=key + "save"):
            new = build_component(kind, values)
            new["id"] = block_id  # ids are never typed: the block keeps its own
            apply(
                diagram,
                partial(api.update_cell_block, path),
                f"guardar «{name}»",
                block_id,
                new,
                saved=f"«{name}»",
            )
    if block_id in diagram.managed:
        st.caption("Este consumo se edita o elimina en el paso «Consumos».")
    elif block_id in diagram.managed_equipment:
        st.caption(MANAGED_EQUIPMENT)
    elif api.dg.is_group(diagram, block_id):
        members = api.dg.group_members(diagram, block_id)
        st.caption("Agrupa: " + ", ".join(diagram.labels.get(m, m) for m in members))
        if st.button("Disolver agrupación", icon=":material/call_split:", key=key + "split"):
            st.session_state.pop(SELECTED_KEY, None)
            apply(diagram, api.dg.split_group, f"disolver «{name}»", block_id)
    elif st.button("Eliminar bloque", icon=":material/delete:", key=key + "delete"):
        st.session_state[DELETE_KEY] = block_id
        st.rerun(scope="app")


MANAGED_DEMAND = "Los consumos se eliminan en el paso «Consumos»."
MANAGED_EQUIPMENT = (
    "Este equipo existente se genera desde los subtipos y se edita o elimina en el paso "
    "«Consumos» (sistema existente, combustible y potencia del subtipo)."
)


def _cancel_delete() -> None:
    st.session_state.pop(DELETE_KEY, None)


@st.dialog("Eliminar bloque", on_dismiss=_cancel_delete)
def delete_dialog(diagram: api.Diagram, block_id: str) -> None:
    """Deleting a block (button, × or the Supr key) always asks first. A block generated
    from Consumos (``diagram.is_managed``) is refused."""
    name = name_of(diagram, block_id)
    if diagram.is_managed(block_id):
        st.info(managed_message(diagram, block_id))
        return
    links = [e for e in diagram.edges() if block_id in (e.source, e.target)]
    st.markdown(
        f"Se eliminará «{name}»"
        + (f" y sus {plural(len(links), 'conexión', 'conexiones')}." if links else ".")
    )
    if diagram.block(block_id).is_bus and links:
        st.caption("Las tecnologías conectadas a este bus quedarán sin conectar.")
    c1, c2 = st.columns(2)
    if c1.button("Eliminar", type="primary", icon=":material/delete:", width="stretch"):
        st.session_state.pop(DELETE_KEY, None)
        st.session_state.pop(SELECTED_KEY, None)
        apply(diagram, api.dg.delete_block, f"eliminar «{name}»", block_id)
    if c2.button("Cancelar", width="stretch"):
        st.session_state.pop(DELETE_KEY, None)
        st.rerun()


def _cancel_add() -> None:
    st.session_state.pop(PENDING_KEY, None)


def port_choices(
    diagram: api.Diagram, kind: str, preset: str, scope: str | None, subtype: str | None = None
) -> dict[str, list[str]]:
    """Buses each port of a new block may take: the cell's first inside a cell (``scope``;
    the ones of ``subtype`` before them), every bus of the expected vector in the flat
    diagram (``scope`` is ``None``)."""
    if scope is not None:
        return api.cell_port_options(path, diagram, entity_of(scope), preset, subtype_id=subtype)
    buses = diagram.buses()
    out: dict[str, list[str]] = {}
    for port in [f for f in api.COMPONENT_FIELDS.get(kind, []) if f in BUS_FIELDS]:
        expected = api.dg.EXPECTED_CARRIER.get((kind, port))
        out[port] = [b for b, c in buses.items() if expected is None or c == expected]
    return out


def insert_block(
    diagram: api.Diagram,
    preset: str,
    *,
    index: int | None,
    scope: str | None,
    data: dict[str, Any],
    ports: dict[str, str],
    subtype: str | None = None,
) -> tuple[api.Diagram, str]:
    """The new block in the diagram: born in the cell ``scope`` (a component inside a cell,
    of its building ``subtype`` if any) or plain (a bus, or anything in the flat diagram)."""
    if "bus" in defaults.BLOCK_PRESETS[preset] or scope is None:
        new, block_id = api.dg.add_block(diagram, preset, index=index)
        block = new.block(block_id)
        extra = {} if block.is_bus else {"type": block.kind}
        block.data = {"id": block_id, **extra, **data, **ports}  # flat: ports are data
        return new, block_id
    new, block_id = api.add_cell_block(
        path, diagram, entity_of(scope), preset, ports, subtype_id=subtype
    )
    block = new.block(block_id)
    block.data = {**block.data, **data}  # keeps its id, entity, subtype and connections
    return new, block_id


@st.dialog("Nueva tecnología", width="large", on_dismiss=_cancel_add)
def add_dialog(
    diagram: api.Diagram,
    preset: str,
    index: int | None,
    scope: str | None,
    subtypes: dict[str, str] | None = None,
) -> None:
    """Specifications of a new block; it reaches the diagram only when they are complete.

    Inside a cell (``scope``) the block is born in it (``api.add_cell_block``: its ``entity``
    and, for the roof PV, its limit); ``scope`` is ``None`` only in the flat diagram. In a
    cell with building ``subtypes`` (id -> name) the block may belong to one of them: its
    heat port and default maximum then come from that subtype.
    """
    spec = defaults.BLOCK_PRESETS[preset]
    st.markdown(f"**{spec['group']} · {spec['label']}**")
    key = f"add:{path.name}:{scope or ''}:{preset}:"
    ports: dict[str, str] = {}
    if "bus" in spec:
        carriers = api.CARRIERS
        current = str(spec["bus"].get("carrier", carriers[0]))
        carrier = st.selectbox(
            "Vector energético",
            carriers,
            index=carriers.index(current) if current in carriers else 0,
            format_func=lambda c: CARRIER_LABELS.get(c, c),
            key=key + "carrier",
        )
        data: dict[str, Any] = {"carrier": carrier}
        problems: list[str] = []
    else:
        kind = str(spec["component"]["type"])
        base = {"type": kind, **dict(spec["component"])}
        subtype = None if scope is None else subtype_choice(subtypes or {}, key + "subtype")
        key += f"{subtype or ''}:"  # the fields follow the defaults of the chosen subtype
        try:
            if scope is not None:
                # What the block is born with in this cell (entity, subtype, defaults).
                born, born_id = api.add_cell_block(
                    path, diagram, entity_of(scope), preset, {}, subtype_id=subtype
                )
                base = dict(born.block(born_id).data)
            choices = port_choices(diagram, kind, preset, scope, subtype)
        except api.MilpEnergyError as exc:
            st.error(f"No se puede añadir: {exc}")
            return
        description = st.text_input("Nombre", placeholder=spec["label"], key=key + "description")
        values = {
            f: field_widget(f, kind, base, key)
            for f in api.COMPONENT_FIELDS.get(kind, [])
            if f not in BUS_FIELDS and f not in ("id", "description", "entity", "subtype")
        }
        data = {k: v for k, v in build_component(kind, values).items() if k != "id"}
        put(data, "description", description.strip())
        st.markdown("**Conexiones** (opcional: también se hacen después en el diagrama)")
        for port, options in choices.items():
            choice = st.selectbox(
                LABELS.get(port, port),
                options,
                # what the block is born connected to (a subtype's heat bus), else the only bus
                index=(
                    options.index(base[port])
                    if base.get(port) in options
                    else 0
                    if len(options) == 1
                    else None
                ),
                placeholder="Conectar después",
                format_func=lambda b: diagram.labels.get(b, b),
                key=key + port,
            )
            if choice:
                ports[port] = choice
        problems = missing_specs(kind, {**data, **ports})
    if problems:
        st.warning(
            "Para añadirla falta:\n" + "\n".join(f"- {p}" for p in problems),
            icon=":material/rule:",
        )
    c1, c2 = st.columns(2)
    if c1.button(
        "Añadir al diagrama",
        type="primary",
        icon=":material/add:",
        disabled=bool(problems),
        key=key + "ok",
    ):
        try:
            new, block_id = insert_block(
                diagram, preset, index=index, scope=scope, data=data, ports=ports, subtype=subtype
            )
        except api.MilpEnergyError as exc:
            st.error(f"No se puede añadir: {exc}")
            return
        st.session_state.pop(PENDING_KEY, None)
        st.session_state[SELECTED_KEY] = block_id
        persist(path, new, f"«{name_of(new, block_id)}» añadido")
    if c2.button("Cancelar", key=key + "cancel"):
        st.session_state.pop(PENDING_KEY, None)
        st.rerun()


def go_to(scope: str | None) -> None:
    """Change the level of Conexiones (``None`` = the cells). Nothing of the level left
    behind survives: a selected block, a pending addition or deletion belong to it."""
    if scope is None:
        st.session_state.pop(SCOPE_KEY, None)
    else:
        st.session_state[SCOPE_KEY] = scope
    # None, not pop: the selector would keep showing the old block in the browser.
    st.session_state[SELECTED_KEY] = None
    st.session_state.pop(PENDING_KEY, None)
    st.session_state.pop(DELETE_KEY, None)


def navigate(action: dict[str, Any]) -> None:
    """``enter`` a cell (a cell square or a port towards it) or go ``back`` to the cells."""
    current = st.session_state.get(SCOPE_KEY)
    target = scope_of(str(action.get("id") or "")) if action.get("op") == "enter" else None
    if action.get("op") == "enter" and target is None:
        return  # not a cell nor a port
    if target != current:
        go_to(target)
        st.rerun()


def pick(diagram: api.Diagram, action: dict[str, Any]) -> None:
    """``select`` a block (``None`` = none) or ask to ``delete_block`` it."""
    block_id = action.get("id")
    if block_id is None:
        if action.get("op") == "select":
            st.session_state[SELECTED_KEY] = None
            st.rerun()
        return
    if not diagram.has(str(block_id)):
        return  # a cell or a port: they only navigate
    if action.get("op") == "select":
        st.session_state[SELECTED_KEY] = block_id
        st.rerun()
    elif block_id in diagram.managed:
        st.info(MANAGED_DEMAND)
    elif diagram.is_managed(str(block_id)):
        st.info(MANAGED_EQUIPMENT)
    else:
        st.session_state[DELETE_KEY] = block_id  # confirmed in delete_dialog
        st.rerun()


def handle_action(diagram: api.Diagram, action: dict[str, Any]) -> None:
    """Apply one gesture of the editor (each action carries a nonce; replays are ignored)."""
    if action.get("nonce") == st.session_state.get(NONCE_KEY):
        return
    st.session_state[NONCE_KEY] = action.get("nonce")
    op = action.get("op")
    if op in ("enter", "back"):
        navigate(action)
    elif op in ("select", "delete_block"):
        pick(diagram, action)
    elif op == "add":
        # Nothing is added yet: the dialog asks for the specifications first.
        st.session_state[PENDING_KEY] = {
            "preset": str(action.get("preset")),
            "index": action.get("index"),
        }
        st.rerun()
    elif op == "connect":
        link(diagram, api.dg.connect, "conectar", action["source"], action["target"])
    elif op == "merge":
        try:
            new, group = api.dg.merge_buses(diagram, action["source"], action["target"])
        except api.DiagramError as exc:
            st.error(f"No se pueden fusionar: {exc}")
            return
        st.session_state[SELECTED_KEY] = group
        persist(path, new, f"agrupación «{name_of(new, group)}»")
    elif op == "split":
        # None, not pop: the selector would keep showing the dissolved group in the browser.
        st.session_state[SELECTED_KEY] = None
        name = name_of(diagram, action["id"])
        apply(diagram, api.dg.split_group, f"disolver «{name}»", action["id"])
    elif op == "delete_edge":
        link(diagram, api.dg.disconnect, "desconectar", action["source"], action["target"])


def managed_message(diagram: api.Diagram, block_id: str) -> str:
    """Why a block generated from Consumos is not edited here."""
    return MANAGED_EQUIPMENT if block_id in diagram.managed_equipment else MANAGED_DEMAND


def link(diagram: api.Diagram, edit: Any, what: str, source: str, target: str) -> None:
    """Connect or disconnect two blocks; refused when one of them is existing equipment
    generated from the subtypes in Consumos (its connections follow them). The demands
    generated from Consumos can be reconnected (saving Consumos respects a split network)."""
    managed = next((b for b in (source, target) if str(b) in diagram.managed_equipment), None)
    if managed is not None:
        st.info(
            f"No se puede {what}: «{name_of(diagram, str(managed))}» se genera desde los "
            "subtipos y sus conexiones se editan en el paso «Consumos»."
        )
        return
    apply(diagram, edit, what, source, target)


def manual_nonce(tag: str) -> str:
    """Nonce of an action from a button: new on every click, so repeating the same action
    (dissolve a group that came back with the same id, add the same preset again after
    cancelling) is never taken for a replay."""
    return f"{tag}:{uuid.uuid4().hex}"


def preset_label(preset: str) -> str:
    spec = defaults.BLOCK_PRESETS[preset]
    return f"{spec['group']} · {spec['label']}"


def manual_controls(
    diagram: api.Diagram, ids: list[str], presets: list[str], *, scope: str | None
) -> None:
    """The same edits without drag and drop (keyboard users and tests), on the blocks ``ids``
    of the level shown."""
    with st.expander("Editar sin arrastrar", icon=":material/keyboard:"):
        a1, a2 = st.columns([3, 1], vertical_alignment="bottom")
        preset = a1.selectbox(
            "Añadir bloque", presets, format_func=preset_label, key=f"diagram:add:{path.name}"
        )
        if a2.button("Añadir", icon=":material/add:", key=f"diagram:add:btn:{path.name}"):
            handle_action(diagram, {"op": "add", "preset": preset, "nonce": manual_nonce("add")})
        c1, c2, c3 = st.columns([2, 2, 1], vertical_alignment="bottom")
        source = c1.selectbox(
            "Conectar desde", ids, format_func=labelled(diagram), key=f"diagram:src:{path.name}"
        )
        target = c2.selectbox(
            "hasta", ids, format_func=labelled(diagram), key=f"diagram:dst:{path.name}"
        )
        if c3.button("Conectar", icon=":material/link:", key=f"diagram:connect:{path.name}"):
            link(diagram, api.dg.connect, "conectar", source, target)
        group_controls(diagram, ids, flat=scope is None)


def group_controls(diagram: api.Diagram, ids: list[str], *, flat: bool) -> None:
    """Merge and dissolve vector groups among the buses ``ids`` without dragging. Merging
    every bus of a vector crosses cells: only in the flat diagram (the top level has the heat
    network form)."""
    buses = [b.id for b in diagram.column("bus") if b.id in ids]
    if len(buses) < 2:
        return
    g1, g2, g3 = st.columns([2, 2, 1], vertical_alignment="bottom")
    source = g1.selectbox(
        "Fusionar el bus",
        buses,
        format_func=labelled(diagram),
        key=f"diagram:merge:src:{path.name}",
    )
    target = g2.selectbox(
        "con el bus",
        buses,
        index=1,
        format_func=labelled(diagram),
        key=f"diagram:merge:dst:{path.name}",
    )
    if g3.button("Fusionar", icon=":material/merge:", key=f"diagram:merge:{path.name}"):
        handle_action(
            diagram,
            {"op": "merge", "source": source, "target": target, "nonce": manual_nonce("merge")},
        )
    if flat:
        carriers = sorted({c for b, c in diagram.buses().items()})
        h1, h2 = st.columns([4, 1], vertical_alignment="bottom")
        carrier = h1.selectbox(
            "Fusionar todos los buses de un vector",
            carriers,
            format_func=lambda c: CARRIER_LABELS.get(c, c),
            key=f"diagram:merge:carrier:{path.name}",
        )
        if h2.button("Fusionar todos", icon=":material/merge_type:", key=f"diagram:mc:{path.name}"):
            apply(
                diagram,
                api.dg.merge_by_carrier,
                f"agrupar los buses de {CARRIER_LABELS.get(carrier, carrier)}",
                carrier,
            )
    dissolve_controls(diagram, buses)


def dissolve_controls(diagram: api.Diagram, buses: list[str]) -> None:
    """«Disolver la agrupación» for the vector groups among ``buses``."""
    groups = [g for g in buses if api.dg.is_group(diagram, g)]
    if not groups:
        return
    s1, s2 = st.columns([4, 1], vertical_alignment="bottom")
    group = s1.selectbox(
        "Disolver la agrupación",
        groups,
        format_func=lambda g: f"{name_of(diagram, g)}: {', '.join(names(diagram, g))}",
        key=f"diagram:split:{path.name}",
    )
    if s2.button("Disolver", icon=":material/call_split:", key=f"diagram:split:b:{path.name}"):
        handle_action(diagram, {"op": "split", "id": group, "nonce": manual_nonce("split")})


def names(diagram: api.Diagram, group: str) -> list[str]:
    return [diagram.labels.get(m, m) for m in api.dg.group_members(diagram, group)]


def labelled(diagram: api.Diagram) -> Any:
    """``format_func`` for block selectors: «Name · Type» instead of the id."""

    def label(block_id: str) -> str:
        kind = diagram.block(block_id).kind
        return f"{name_of(diagram, block_id)} · {TYPE_LABELS.get(kind, kind)}"

    return label


def mount(diagram: api.Diagram, view: dict[str, Any]) -> None:
    """The canvas of any level; positions are kept per level (the component adds it)."""
    action = flow_editor(view, key=f"flow:{path.name}", storage_key=f"{project.name}/{path.stem}")
    if action is not None:
        handle_action(diagram, action)


def report_summary(report: api.DiagramReport, *, cell: bool = False) -> None:
    """State of the whole diagram, or of one cell (``cell``: ``report`` already filtered)."""
    if report.ok:
        st.success(
            "Celda completa: todos sus bloques están configurados y conectados."
            if cell
            else "Diagrama completo: todos los bloques están configurados y conectados."
        )
    else:
        count = plural(len(report.messages()), "problema")
        title = "Celda incompleta" if cell else "Diagrama incompleto"
        with st.expander(f"{title}: {count}"):
            for problem in report.messages():
                st.markdown(f"- {problem}")


def edit_level(
    diagram: api.Diagram,
    report: api.DiagramReport,
    *,
    scope: str | None,
    owners: dict[str, str] | None = None,
    cell: api.Cell | None = None,
    cell_names: dict[str, str] | None = None,
) -> None:
    """Canvas, dialogs, controls and block form of one cell (``scope``) or, with ``scope``
    ``None``, of the whole flat diagram (when the cells cannot be built). ``cell_names`` name
    the other cells on the ports of the border."""
    if scope is None:
        ids = [b.id for b in diagram.blocks]
        presets = list(defaults.BLOCK_PRESETS)
    else:
        owner = owners or {}
        ids = [b.id for b in diagram.blocks if owner.get(b.id, COMMON) == scope]
        presets = allowed_presets(scope)
    if st.session_state.get(SELECTED_KEY) not in ids:
        st.session_state[SELECTED_KEY] = None  # selected in another level, or deleted
    selected = st.session_state.get(SELECTED_KEY)
    gestures(
        (
            "help_connect",
            "Arrastra tecnologías de la paleta al lienzo y conéctalas **arrastrando desde un "
            "puerto** (su forma y color indican el vector). Supr borra, con confirmación. Los "
            "consumos vienen del paso «Consumos»."
            + (
                " Las píldoras del borde son conexiones con otras celdas: clic para ir, Esc "
                "para volver."
                if scope is not None
                else ""
            ),
        ),
    )
    groups = [b.id for b in diagram.column("bus") if b.id in ids and api.dg.is_group(diagram, b.id)]
    if groups:
        st.caption(
            "Agrupaciones de vectores: "
            + " · ".join(
                f"**{name_of(diagram, g)}** ({', '.join(names(diagram, g))})" for g in groups
            )
        )
    subtypes = {} if cell is None else {s.id: s.name for s in cell.subtypes}
    subtype_names = {(cell.key, s): n for s, n in subtypes.items()} if cell is not None else None
    view = viz.diagram_view(
        diagram,
        report,
        selected=selected,
        dark=dark,
        exclude_kinds=frozenset({"demand"}),
        scope=scope,
        owners=owners,
        allowed_presets=None if scope is None else frozenset(presets),
        cell_names=cell_names,
        subtype_names=subtype_names,
    )
    mount(diagram, view)
    pending = st.session_state.get(PENDING_KEY)
    doomed = st.session_state.get(DELETE_KEY)
    if isinstance(pending, dict) and pending.get("preset") in presets:
        add_dialog(diagram, str(pending["preset"]), pending.get("index"), scope, subtypes)
    elif isinstance(doomed, str) and doomed in ids and diagram.is_managed(doomed):
        st.session_state.pop(DELETE_KEY, None)  # generated from Consumos: never deleted here
        st.info(managed_message(diagram, doomed))
    elif isinstance(doomed, str) and doomed in ids:
        delete_dialog(diagram, doomed)
    if scope is None:
        report_summary(report)
    else:
        report_summary(scope_report(report, owners or {}, scope), cell=True)
    if cell is not None:
        render_cell(cell, key="cell", add=lambda c: add_form(diagram, c))
    manual_controls(diagram, ids, presets, scope=scope)
    st.selectbox(
        "Bloque seleccionado",
        ids,
        index=None,
        placeholder="Haz clic en un bloque del diagrama",
        format_func=labelled(diagram),
        key=SELECTED_KEY,
    )
    if st.session_state.get(SELECTED_KEY):
        block_form(diagram, str(st.session_state[SELECTED_KEY]))


def gestures(*items: tuple[str, str]) -> None:
    """«Cómo se usa» the canvas: one picture and one sentence per gesture."""
    with st.popover("Cómo se usa el lienzo", icon=":material/touch_app:"):
        for picture, text in items:
            illustration(picture, dark=dark)
            st.markdown(text)


def top_level(
    diagram: api.Diagram, report: api.DiagramReport, cells: list[api.Cell], owners: dict[str, str]
) -> None:
    """The cells: navigate into one, and join or split heat networks between them."""
    gestures(
        (
            "help_open_cell",
            "Cada cuadrado es una celda: un tipo de edificio, en la columna de su sector, o "
            "«Comunes y externos». **Haz clic en una celda** para ver y editar sus equipos. El "
            "número de edificios y la cubierta se cambian en «Consumos».",
        ),
        (
            "help_merge",
            "Las líneas son los vectores que comparten. **Arrastra un bus sobre otro del mismo "
            "vector** para agruparlos; clic derecho sobre la agrupación para disolverla.",
        ),
    )
    labels = {block_id: viz.block_label(diagram, block_id) for block_id in report.blocks}
    view = viz.cells_view(
        cells, api.cell_links(diagram, owners), owners, report, labels=labels, dark=dark
    )
    mount(diagram, view)
    open_cell_list(cells, view)
    report_summary(report)
    heat_network_form(diagram)


OPEN_KEY = "design-open:cell"


def _open_chosen() -> None:
    chosen = st.session_state.pop(OPEN_KEY, None)  # back at the cells, nothing is chosen
    if chosen is not None:
        go_to(str(chosen))


def open_cell_list(cells: list[api.Cell], view: dict[str, Any]) -> None:
    """The cells as a table and «Abrir»: the same as clicking a cell, without the mouse."""
    by_key = {c.key: c for c in cells}
    order = [str(b["id"]).removeprefix("cell:") for b in view["blocks"]]
    status = {str(b["id"]).removeprefix("cell:"): b.get("status_text", "") for b in view["blocks"]}
    table = pd.DataFrame(
        {
            "Celda": [by_key[k].name for k in order],
            "Edificios": [by_key[k].units for k in order],
            "Equipos": [len(by_key[k].equipment) for k in order],
            "Estado": [status[k] for k in order],
        }
    )
    st.dataframe(table, hide_index=True, width="stretch", alt="Celdas del diagrama y su estado")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        st.selectbox(
            "Celda",
            order,
            index=None,
            placeholder="Elige una celda",
            format_func=lambda k: by_key[k].name,
            key=OPEN_KEY,
        )
        st.button(
            "Abrir",
            icon=":material/login:",
            on_click=_open_chosen,
            key=f"design-open:{path.name}",
            help="Ver y editar los equipos de la celda elegida (como hacer clic en ella).",
        )


def cell_level(
    diagram: api.Diagram,
    report: api.DiagramReport,
    cell: api.Cell,
    owners: dict[str, str],
    names_of: dict[str, str],
) -> None:
    """One cell: its blocks, ports to the other cells, its add form and the block form."""
    crumbs = breadcrumb(cell)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.button(
            "Volver",
            icon=":material/arrow_back:",
            on_click=go_to,
            args=(None,),
            key=f"design-back:{path.name}",
            help="Volver a las celdas (o pulsa Esc en el lienzo).",
        )
        st.markdown(" › ".join([*crumbs[:-1], f"**{crumbs[-1]}**"]))
    edit_level(diagram, report, scope=cell.key, owners=owners, cell=cell, cell_names=names_of)


def diagram_tab() -> None:
    diagram = api.load_diagram(path)
    report = api.diagram_report(path, diagram)
    try:
        cells = api.design_cells(path, diagram)
        owners = api.cell_owners(path, diagram)
    except api.MilpEnergyError as exc:
        st.error(f"No se pueden mostrar las celdas ({exc}); se muestra el diagrama completo.")
        edit_level(diagram, report, scope=None)
        return
    by_key = {c.key: c for c in cells}
    scope = st.session_state.get(SCOPE_KEY)
    if scope is not None and scope not in by_key:
        go_to(None)  # the entity was deleted or renamed while inside it
        scope = None
    if scope is None:
        top_level(diagram, report, cells, owners)
    else:
        cell_level(diagram, report, by_key[scope], owners, {c.key: c.name for c in cells})


def add_form(diagram: api.Diagram, cell: api.Cell) -> None:
    """«Añadir equipo» of one cell (the common one when ``cell`` is not an entity)."""
    entity = None if cell.section == COMMON_SECTION else cell.key
    base = f"cell-add:{cell.key}"
    with st.expander("Añadir equipo", icon=":material/add:"):
        preset = st.selectbox(
            "Equipo",
            CELL_PRESETS if entity is None else ENTITY_PRESETS,
            format_func=preset_label,
            key=f"{base}:preset",
        )
        subtype = subtype_choice({s.id: s.name for s in cell.subtypes}, f"{base}:subtype")
        ports: dict[str, str] = {}
        options = api.cell_port_options(path, diagram, entity, preset, subtype_id=subtype)
        for port, buses in options.items():
            if len(buses) > 1:
                ports[port] = st.selectbox(
                    LABELS.get(port, port),
                    buses,
                    format_func=lambda b: diagram.labels.get(b, b),
                    # per subtype: its own buses come first and are the default
                    key=f"{base}:{preset}:{subtype or ''}:{port}",
                )
            elif buses:
                ports[port] = buses[0]
        if st.button(f"Añadir a «{cell.name}»", icon=":material/add:", key=f"{base}:add"):
            try:
                new, block_id = api.add_cell_block(
                    path, diagram, entity, preset, ports, subtype_id=subtype
                )
            except api.DiagramError as exc:
                st.error(f"No se puede añadir: {exc}")
                return
            st.session_state[SELECTED_KEY] = block_id
            persist(path, new, f"«{name_of(new, block_id)}» añadido a «{cell.name}»")


def heat_network_form(diagram: api.Diagram) -> None:
    """Join the heat buses of several cells into one network, or split a network."""
    with st.expander("Red de calor común", icon=":material/device_hub:"):
        st.caption(
            "Conecta todos los circuitos de calor de las celdas elegidas: se unen en una sola red."
        )
        heat_network_fields(diagram)
        dissolve_controls(diagram, [b.id for b in diagram.column("bus")])


def heat_network_fields(diagram: api.Diagram) -> None:
    names = entity_names(diagram)
    chosen = st.multiselect(
        "Celdas conectadas",
        list(names),
        format_func=lambda k: names[k],
        key="cell-network:cells",
    )
    label = st.text_input("Nombre de la red", "Red de calor", key="cell-network:name")
    if st.button("Conectar a la red de calor", icon=":material/link:", key="cell-network:go"):
        try:
            new, group = api.connect_heat_network(
                path, diagram, chosen, label.strip() or "Red de calor"
            )
        except api.DiagramError as exc:
            st.error(f"No se puede conectar: {exc}")
            return
        persist(path, new, f"red de calor «{name_of(new, group)}»")


def yaml_section() -> None:
    text = path.read_text(encoding="utf-8")
    with st.form(f"yaml:{path.name}:{digest(text)}", border=False):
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
with st.expander("YAML (avanzado)", icon=":material/code:"):
    st.caption("El escenario tal como se guarda. Solo para usuarios avanzados.")
    yaml_section()

nav_footer("diseno")
