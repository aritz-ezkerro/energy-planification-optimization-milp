"""Consumos: entidades (con sector, tipo y número de edificios, y cubierta) y sus consumos con
vector, consumo anual por edificio, perfil horario normalizado y circuito opcional. La demanda
horaria es anual × edificios × perfil. La lista se agrupa por sector.

Los ids no se escriben: siguen a los nombres (ADR 0009). Cada entidad muestra si está guardada
y aplicada al escenario (verde), incompleta o con cambios sin guardar (ámbar).
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from forms import digest
from quantity import UNITS as QUANTITY_UNITS
from quantity import split as split_quantity
from quantity import unit_label
from style import how_it_works
from ui_state import (
    fmt,
    nav_footer,
    page_header,
    plural,
    require_project,
    require_scenario,
    require_step,
    step_banner,
    steps,
)

from milp_energy import api
from milp_energy.viz import CARRIER_LABELS

MESSAGE_KEY = "consumption_message"
NEW_KEY = "consumption_new_entity"
UNITS = {"kWh": 1e-3, "MWh": 1.0, "GWh": 1e3}
ANNUAL = "Consumo anual por edificio"
COLUMNS = ["id", "Nombre", "Vector", ANNUAL, "Unidad", "Perfil", "Circuito"]
SHOWN = COLUMNS[1:]
HEATING, FUEL, BUILDINGS = "Sistema existente", "Combustible", "Edificios"
POWER, POWER_UNIT = "Potencia existente", "Unidad de potencia"
SUBTYPE_COLUMNS = ["id", "Nombre", HEATING, FUEL, BUILDINGS, POWER, POWER_UNIT]
SUBTYPE_SHOWN = SUBTYPE_COLUMNS[1:]
POWER_UNITS = QUANTITY_UNITS["power"]

project = require_project()
page_header("consumos", "Qué demandan los edificios, antes de decidir cómo abastecerlos.")
require_step("consumos")
scenario, entry = require_scenario(project)
api.ensure_consumptions(scenario)
step_banner(steps()["consumos"])
how_it_works(
    "Primero se recogen las demandas y después se diseña cómo abastecerlas. Agrupa en una "
    "**entidad** los edificios con los mismos consumos e indica su **sector** y cuántos "
    "edificios son. Cada consumo tiene un **vector**, un **consumo anual por edificio** y un "
    "**perfil horario** normalizado (8760 valores que suman 1): demanda horaria = anual × "
    "edificios × perfil. El nivel sale de aquí: lo que pertenece a una entidad es del nivel "
    "**edificio**; lo demás es **común**."
)

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    if message.get("deleted") and not message["problems"]:
        st.success(f"{message['what']}.", icon=":material/check:")
    elif message["problems"] and not message.get("written", True):
        st.error(
            f"{message['what']}: no guardado (no se ha escrito nada):\n"
            + "\n".join(f"- {p}" for p in message["problems"]),
            icon=":material/error:",
        )
    elif message["problems"]:
        st.warning(
            f"{message['what']}: guardado, pero no se ha aplicado al escenario:\n"
            + "\n".join(f"- {p}" for p in message["problems"]),
            icon=":material/warning:",
        )
    else:
        st.success(f"{message['what']}: guardado y aplicado al escenario.", icon=":material/check:")

try:
    spec = api.load_consumptions(scenario)
except api.MilpEnergyError as exc:
    st.error(f"No se pueden leer los consumos: {exc}")
    st.stop()
profiles = api.load_profiles(project)
hidden = set(spec.hidden_profiles)
used_here = {c.profile for _, c in spec.items()}
profile_names = [p for p in profiles.columns if p not in hidden or p in used_here]
raw_spec: dict[str, Any] = api.dump_consumptions(spec)
states = api.entity_states(scenario)
options = api.subtype_options(scenario)


def apply(new_spec: dict[str, Any], what: str) -> None:
    result = api.apply_consumptions_checked(scenario, new_spec)
    st.session_state[MESSAGE_KEY] = {
        "what": what,
        "problems": result.problems,
        "written": result.written,
    }
    st.rerun()


def consumption_rows(entity: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for c in entity.get("consumptions") or []:
        value, unit = str(c.get("annual", "0 MWh")).split(" ", 1)
        rows.append(
            {
                "id": c["id"],
                "Nombre": c["name"],
                "Vector": c["carrier"],
                ANNUAL: float(value),
                "Unidad": unit.strip() if unit.strip() in UNITS else "MWh",
                "Perfil": c["profile"],
                "Circuito": c.get("circuit"),
            }
        )
    return pd.DataFrame(rows, columns=COLUMNS)


def rows_to_consumptions(
    table: pd.DataFrame, previous: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Consumption dicts from the editor. The hidden ``id`` tells which row is which; the
    final ids are derived from the names when saving (``api.apply_consumptions``)."""
    old = {c["id"]: c for c in previous}
    out, problems = [], []
    for n, row in enumerate(table.to_dict("records"), start=1):
        name = str(row.get("Nombre") or "").strip()
        if not name:
            if any(row.get(k) not in (None, "") for k in SHOWN[1:]):
                problems.append(f"fila {n}: falta el nombre")
            continue
        value = row.get(ANNUAL)
        if value is None or pd.isna(value):
            problems.append(f"«{name}»: falta el consumo anual")
            continue
        profile = row.get("Perfil")
        if not isinstance(profile, str) or not profile:
            problems.append(f"«{name}»: falta el perfil")
            continue
        cid = row.get("id")
        consumption: dict[str, Any] = {
            "id": cid if isinstance(cid, str) and cid in old else api.slug(name, fallback="c"),
            "name": name,
            "carrier": row.get("Vector") or "electricity",
            "annual": f"{float(value)!r} {row.get('Unidad') or 'MWh'}",
            "profile": profile,
        }
        circuit = row.get("Circuito")
        if isinstance(circuit, str) and circuit.strip():
            consumption["circuit"] = circuit.strip()
        out.append(consumption)
    ids = [c["id"] for c in out]
    for c in out:  # new rows whose provisional id clashes keep apart until ids are assigned
        if ids.count(c["id"]) > 1 and c["id"] not in old:
            c["id"] = api.unique_slug(c["name"], set(ids), fallback="c")
            ids.append(c["id"])
    return out, problems


def subtype_rows(entity: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for s in entity.get("subtypes") or []:
        power, unit = split_quantity(s.get("existing_power"))
        rows.append(
            {
                "id": s["id"],
                "Nombre": s["name"],
                HEATING: s.get("heating"),
                FUEL: s.get("fuel_bus"),
                BUILDINGS: int(s["units"]),
                POWER: power,
                POWER_UNIT: unit if unit in POWER_UNITS else POWER_UNITS[0],
            }
        )
    table = pd.DataFrame(rows, columns=SUBTYPE_COLUMNS)
    # explicit dtypes: an empty table must still edit numbers in these columns
    return table.astype({BUILDINGS: "Int64", POWER: "float"})


def _filled(value: Any) -> bool:
    return value is not None and value != "" and not (isinstance(value, float) and pd.isna(value))


def subtype_total(table: pd.DataFrame) -> int:
    """Buildings of the named subtype rows of the editor."""
    return sum(
        int(row[BUILDINGS])
        for row in table.to_dict("records")
        if str(row.get("Nombre") or "").strip() and _filled(row.get(BUILDINGS))
    )


def rows_to_subtypes(
    table: pd.DataFrame, previous: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Subtype dicts from the editor. Like :func:`rows_to_consumptions`, the hidden ``id``
    keeps a renamed subtype; the final ids follow the names when saving."""
    old = {s["id"] for s in previous}
    out, problems = [], []
    for n, row in enumerate(table.to_dict("records"), start=1):
        name = str(row.get("Nombre") or "").strip()
        if not name:
            if any(_filled(row.get(k)) for k in (HEATING, FUEL, BUILDINGS, POWER)):
                problems.append(f"subtipo {n}: falta el nombre")
            continue
        units = row.get(BUILDINGS)
        if not _filled(units):
            problems.append(f"subtipo «{name}»: faltan los edificios")
            continue
        sid = row.get("id")
        subtype: dict[str, Any] = {
            "id": sid
            if isinstance(sid, str) and sid in old
            else api.slug(name, fallback="subtipo"),
            "name": name,
            "units": int(units),
        }
        for column, field in ((HEATING, "heating"), (FUEL, "fuel_bus")):
            value = row.get(column)
            if isinstance(value, str) and value:
                subtype[field] = value
        power = row.get(POWER)
        if _filled(power):
            subtype["existing_power"] = f"{float(power)!r} {row.get(POWER_UNIT) or POWER_UNITS[0]}"
        out.append(subtype)
    ids = [s["id"] for s in out]
    for s in out:  # new rows whose provisional id clashes keep apart until ids are assigned
        if ids.count(s["id"]) > 1 and s["id"] not in old:
            s["id"] = api.unique_slug(s["name"], set(ids), fallback="subtipo")
            ids.append(s["id"])
    return out, problems


def subtypes_to_save(
    table: pd.DataFrame | None, entity: dict[str, Any], n_units: int
) -> tuple[list[dict[str, Any]], list[str]]:
    """Subtypes to save (none when the entity is not split) and what blocks the save: a
    subtype row without name or buildings, or buildings that do not add up to the type's."""
    if table is None:
        return [], []
    subtypes, problems = rows_to_subtypes(table, entity.get("subtypes") or [])
    first: dict[str | None, str] = {}
    for s in subtypes:  # told apart as circuits: each subtype has its own heat bus
        key = api.circuit_key(s["name"])
        if key in first:
            problems.append(
                f"Los subtipos «{first[key]}» y «{s['name']}» solo se diferencian en "
                "mayúsculas, espacios o signos y compartirían el mismo bus de calor: da a cada "
                "subtipo un nombre distinto."
            )
        first.setdefault(key, s["name"])
    total = sum(s["units"] for s in subtypes)
    if subtypes and total != n_units:
        problems.append(
            f"Los subtipos suman {total} de {plural(n_units, 'edificio')}: corrige los "
            "edificios de los subtipos o el número de edificios del tipo."
        )
    return subtypes, problems


def subtype_editor(key: str, entity: dict[str, Any], n_units: int) -> pd.DataFrame | None:
    """Optional «Subtipos» block of a building entity: the edited table, or ``None`` when the
    entity is not split. Hidden until the toggle is on (on by default only with subtypes)."""
    subtypes = entity.get("subtypes") or []
    if not st.toggle(
        "Dividir en subtipos",
        value=bool(subtypes),
        key=f"{key}-split",
        help="Edificios del tipo con distinto sistema de calefacción existente. Cada subtipo "
        "recibe la parte de los consumos de calor que le toca por su número de edificios.",
    ):
        if subtypes:
            st.caption(
                ":orange[:material/warning: Al guardar se eliminarán los subtipos y sus calderas "
                "automáticas (y sus casos de variabilidad).]"
            )
        return None
    st.markdown("**Subtipos** (añade filas al final de la tabla)")
    if not subtypes:
        st.caption(
            ":material/info: Los equipos ya diseñados en esta celda hay que reconectar al bus "
            "de cada subtipo en «Diseño»."
        )
    heating = {**options.boilers}
    fuels = {**options.fuel_buses}
    for s in subtypes:  # a saved choice that is no longer offered is kept, not dropped
        if s.get("heating"):
            heating.setdefault(s["heating"], s["heating"])
        if s.get("fuel_bus"):
            fuels.setdefault(s["fuel_bus"], s["fuel_bus"])
    table: pd.DataFrame = st.data_editor(
        subtype_rows(entity),
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key=f"{key}-subtypes",
        column_order=SUBTYPE_SHOWN,
        column_config={
            "Nombre": st.column_config.TextColumn(required=True),
            HEATING: st.column_config.SelectboxColumn(
                options=list(heating),
                format_func=lambda t: heating.get(t, t),
                help="Opcional: tecnología del catálogo de la caldera existente.",
            ),
            FUEL: st.column_config.SelectboxColumn(
                options=list(fuels),
                # ADR 0013 decision 4: the only fuel bus is proposed for new rows
                default=next(iter(options.fuel_buses)) if len(options.fuel_buses) == 1 else None,
                format_func=lambda b: fuels.get(b, b),
                help="Opcional: bus del combustible (alimentado por un suministro en «Diseño»).",
            ),
            BUILDINGS: st.column_config.NumberColumn(
                min_value=1, step=1, format="%d", required=True
            ),
            POWER: st.column_config.NumberColumn(
                min_value=0.0,
                format="localized",
                help="Opcional: potencia de todos los edificios del subtipo. Vacío: automática "
                "(pico de su demanda de calor).",
            ),
            POWER_UNIT: st.column_config.SelectboxColumn(
                "Unidad",
                options=POWER_UNITS,
                default=POWER_UNITS[0],
                format_func=unit_label,
            ),
        },
    )
    named = [r for r in table.to_dict("records") if str(r.get("Nombre") or "").strip()]
    if not named:
        st.caption("Sin filas no se guardan subtipos.")
        return table
    total = subtype_total(table)
    text = f"Los subtipos suman {total} de {plural(n_units, 'edificio')}"
    if total == n_units:
        st.caption(f":green[:material/check: {text}]")
    else:
        st.caption(f":red[:material/error: {text}]")
    return table


def roof_area(entity: dict[str, Any]) -> float | None:
    """Roof area in m² from the stored ``"<value> m**2"`` (``None`` = not set)."""
    value = entity.get("roof_area_m2")
    return None if value is None else float(str(value).split(" ")[0])


def pending_edits(key: str, entity: dict[str, Any]) -> bool:
    """True if the editor of an entity has changes that are not saved yet."""
    for editor in (f"{key}-table", f"{key}-subtypes"):
        table = st.session_state.get(editor)
        if isinstance(table, dict) and any(
            table.get(k) for k in ("edited_rows", "added_rows", "deleted_rows")
        ):
            return True
    split = st.session_state.get(f"{key}-split")
    if split is False and entity.get("subtypes"):
        return True  # saving deletes the subtypes
    # switched on without rows (caught above when there are some): nothing to save
    return any(
        k in st.session_state and st.session_state[k] != value
        for k, value in (
            (f"{key}-name", entity["name"]),
            (f"{key}-units", int(entity.get("units", 1))),
            (f"{key}-description", entity.get("description", "")),
            (f"{key}-sector", entity.get("sector")),
            (f"{key}-type", entity.get("building_type")),
            (f"{key}-roof", roof_area(entity)),
        )
    )


def entity_key(index: int, entity: dict[str, Any]) -> str:
    """Prefix of the widget keys of an entity; changes when what is saved changes."""
    return f"entity-{index}-{digest(entity)}"


def entity_title(entity: dict[str, Any], key: str) -> tuple[str, str]:
    """Expander label and icon with the save state of the entity."""
    consumptions = entity.get("consumptions") or []
    units = int(entity.get("units", 1))
    total = sum(
        float(str(c.get("annual", "0 MWh")).split(" ")[0])
        * UNITS.get(str(c.get("annual", "0 MWh")).split(" ")[-1], 1.0)
        for c in consumptions
    )
    parts = [entity["name"]]
    if entity.get("sector") != api.TRANSPORT:
        parts.append(plural(units, "edificio"))
    parts += [plural(len(consumptions), "consumo"), fmt(total * units, "MWh/a")]
    text = " · ".join(parts)
    state = states.get(entity["id"])
    if pending_edits(key, entity):
        return f":orange[{text} · cambios sin guardar]", ":material/edit_note:"
    if state is not None and state.applied:
        return f":green[{text} · guardado y aplicado]", ":material/cloud_done:"
    return f":orange[{text} · incompleto]", ":material/error:"


def sector_selector(container: Any, current: str | None, key: str) -> str | None:
    sectors = [None, *api.SECTORS]
    sector: str | None = container.selectbox(
        "Sector",
        sectors,
        index=sectors.index(current),
        format_func=lambda s: api.SECTOR_LABELS[s or api.UNCLASSIFIED],
        key=key,
    )
    return sector


def type_selector(container: Any, current: str | None, key: str) -> str | None:
    types = [None, *api.BUILDING_TYPE_LABELS]
    building_type: str | None = container.selectbox(
        "Tipo de edificio",
        types,
        index=types.index(current),
        format_func=lambda t: api.BUILDING_TYPE_LABELS.get(t, "Sin indicar"),
        key=key,
    )
    return building_type


def entity_editor(index: int, entity: dict[str, Any]) -> None:
    consumptions = entity.get("consumptions") or []
    key = entity_key(index, entity)
    label, icon = entity_title(entity, key)
    state = states.get(entity["id"])
    with st.expander(label, icon=icon, expanded=not consumptions or pending_edits(key, entity)):
        name = st.text_input("Nombre de la entidad", entity["name"], key=f"{key}-name")
        c1, c2 = st.columns(2)
        sector = sector_selector(c1, entity.get("sector"), f"{key}-sector")
        # transport has no buildings: no type, no roof and no number of buildings to edit; a
        # multiplier it already has is kept, so that saving never drops demand
        transport = sector == api.TRANSPORT
        building_type, n_units, roof = None, int(entity.get("units", 1)), None
        if transport and n_units > 1:
            st.caption(f"La demanda de esta entidad es el consumo anual × {n_units}.")
        if not transport:
            building_type = type_selector(c2, entity.get("building_type"), f"{key}-type")
            c3, c4 = st.columns(2)
            n_units = c3.number_input(
                "Número de edificios",
                min_value=1,
                value=int(entity.get("units", 1)),
                key=f"{key}-units",
                help="Edificios con los mismos consumos y características.",
            )
            roof = c4.number_input(
                "Cubierta (m², total del tipo)",
                min_value=0.0,
                value=roof_area(entity),
                key=f"{key}-roof",
                help="Superficie de cubierta de todos los edificios juntos. Vacío: sin dato.",
            )
        description = st.text_input(
            "Descripción", entity.get("description", ""), key=f"{key}-description"
        )
        st.markdown("**Consumos** (añade filas al final de la tabla)")
        table = st.data_editor(
            consumption_rows(entity),
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            key=f"{key}-table",
            column_order=SHOWN,
            column_config={
                "Nombre": st.column_config.TextColumn(required=True),
                "Vector": st.column_config.SelectboxColumn(
                    options=api.CARRIERS,
                    required=True,
                    default="electricity",
                    format_func=lambda c: CARRIER_LABELS.get(c, c).capitalize(),
                ),
                ANNUAL: st.column_config.NumberColumn(
                    "Consumo anual" if transport and n_units == 1 else ANNUAL,
                    min_value=0.0,
                    format="localized",
                    required=True,
                ),
                "Unidad": st.column_config.SelectboxColumn(
                    "Unidad", options=list(UNITS), default="MWh", required=True
                ),
                "Perfil": st.column_config.SelectboxColumn(options=profile_names, required=True),
                "Circuito": st.column_config.TextColumn(
                    help="Opcional: circuito que lo abastece (p. ej. Gas natural)."
                ),
            },
        )
        subtype_table = None if transport else subtype_editor(key, entity, int(n_units))
        if state is not None and state.problems and not pending_edits(key, entity):
            for problem in state.problems:
                st.caption(f":orange[:material/error: {problem}]")
        b1, b2, _ = st.columns([1, 1, 2])
        if b1.button(
            "Guardar entidad",
            # one primary action per page: only the entity with unsaved changes is highlighted
            type="primary" if pending_edits(key, entity) else "secondary",
            icon=":material/save:",
            key=f"{key}-save",
        ):
            rows, problems = rows_to_consumptions(table, consumptions)
            subtypes, subtype_problems = subtypes_to_save(subtype_table, entity, int(n_units))
            problems += subtype_problems
            if not name.strip():
                problems.insert(0, "Pon un nombre a la entidad.")
            if problems:
                for problem in problems:
                    st.error(problem)
            else:
                new = copy.deepcopy(raw_spec)
                updated = {
                    **entity,
                    "name": name.strip(),
                    "description": description,
                    "units": int(n_units),
                    "sector": sector,
                    "building_type": building_type,
                    "roof_area_m2": None if roof is None else f"{float(roof)!r} m**2",
                    "consumptions": rows,
                }
                # only a split entity has the key: one without subtypes is saved as before them
                updated.pop("subtypes", None)
                if subtypes:
                    updated["subtypes"] = subtypes
                new["entities"][index] = updated
                apply(new, f"Entidad «{name.strip()}»")
        if b2.button("Eliminar entidad", key=f"{key}-delete", icon=":material/delete:"):
            confirm_delete(index, entity)


@st.dialog("Eliminar entidad")
def confirm_delete(index: int, entity: dict[str, Any]) -> None:
    count = len(entity.get("consumptions") or [])
    st.markdown(
        f"Se eliminará la entidad «{entity['name']}»"
        + (f" con sus {plural(count, 'consumo')}." if count else ".")
    )
    st.caption("Sus demandas desaparecen también del diagrama de «Diseño del sistema».")
    equipment = api.entity_blocks(scenario, entity["id"])
    if equipment:
        st.markdown(f"Se borrarán también sus equipos: {', '.join(equipment)}.")
    c1, c2 = st.columns(2)
    if c1.button("Eliminar", type="primary", icon=":material/delete:", width="stretch"):
        new = copy.deepcopy(raw_spec)
        del new["entities"][index]
        problems = api.apply_consumptions(scenario, new)
        st.session_state[MESSAGE_KEY] = {
            "what": f"Entidad «{entity['name']}» eliminada",
            "problems": problems,
            "deleted": True,
        }
        st.rerun()
    if c2.button("Cancelar", width="stretch"):
        st.rerun()


def new_entity() -> None:
    """Not an ``st.form``: the sector decides which fields are shown."""
    # a new key suffix after each addition clears the widgets
    nonce = st.session_state.setdefault(NEW_KEY, 0)
    with st.container(border=True):
        st.markdown("**Nueva entidad**")
        name = st.text_input(
            "Nombre", placeholder="p. ej. Residencial tipo A", key=f"new-name-{nonce}"
        )
        c1, c2, c3 = st.columns(3)
        sector = sector_selector(c1, None, f"new-sector-{nonce}")
        building_type, n_units = None, 1
        if sector != api.TRANSPORT:
            building_type = type_selector(c2, None, f"new-type-{nonce}")
            n_units = c3.number_input(
                "Número de edificios", min_value=1, value=1, key=f"new-units-{nonce}"
            )
        if st.button("Añadir entidad", icon=":material/add:", key="new-add"):
            if not name.strip():
                st.error("Pon un nombre a la entidad.")
                return
            new = copy.deepcopy(raw_spec)
            new.setdefault("entities", []).append(
                {
                    "id": api.unique_slug(
                        name, {e["id"] for e in new["entities"]}, fallback="entidad"
                    ),
                    "name": name.strip(),
                    "units": int(n_units),
                    "sector": sector,
                    "building_type": building_type,
                    "consumptions": [],
                }
            )
            st.session_state[NEW_KEY] = nonce + 1
            apply(new, f"Entidad «{name.strip()}»")


def summary() -> None:
    table = api.consumption_table(spec)
    if table.empty:
        return
    by_carrier = table.groupby("carrier")["annual_total_MWh"].sum()
    cols = st.columns(max(1, len(by_carrier)))
    for col, (carrier, value) in zip(cols, by_carrier.items(), strict=True):
        col.metric(
            f"Total {CARRIER_LABELS.get(str(carrier), carrier)}",
            fmt(value, "MWh/a"),
            border=True,
        )


summary()
entities = list(enumerate(raw_spec.get("entities") or []))
unsaved = [e["name"] for i, e in entities if pending_edits(entity_key(i, e), e)]
if unsaved:
    st.warning(
        f"Cambios sin guardar en {', '.join(f'«{n}»' for n in unsaved)}. Pulsa «Guardar "
        "entidad» antes de cambiar de página: si no, se pierden.",
        icon=":material/edit:",
    )
for section in (*api.SECTORS, api.UNCLASSIFIED):
    members = [(i, e) for i, e in entities if (e.get("sector") or api.UNCLASSIFIED) == section]
    if members:
        st.subheader(api.SECTOR_LABELS[section])
        for i, entity in members:
            entity_editor(i, entity)
if not entities:
    st.caption("Todavía no hay entidades. Añade la primera.")

new_entity()

st.subheader("Perfiles de este escenario")
st.caption(
    "Perfiles horarios normalizados (suman 1) de la biblioteca del proyecto. Quitar un perfil "
    "solo lo oculta en este escenario (y en las copias que hagas de él); los demás escenarios "
    "lo siguen viendo. Los perfiles por defecto son curvas por sector y uso; «refrigeracion» "
    "es sintética."
)
usage = {
    p: [api.consumption_label(e, c) for e, c in spec.items() if c.profile == p]
    for p in profiles.columns
}
visible = [p for p in profiles.columns if p not in hidden]
tab_view, tab_upload, tab_hidden = st.tabs(
    ["Ver perfiles", "Importar perfil (CSV/Excel)", f"Perfiles quitados ({len(hidden)})"]
)
with tab_view:
    if visible:
        chosen = st.selectbox("Perfil", visible)
        values = profiles[chosen].to_numpy()
        daily = pd.DataFrame(
            {
                "día": range(1, len(values) // 24 + 1),
                "fracción diaria": values.reshape(-1, 24).sum(1),
            }
        ).set_index("día")
        st.area_chart(daily, height=220)
        used = usage.get(chosen, [])
        st.caption(
            f"Suma: {values.sum():.6f} · máximo horario: {values.max():.2e} · "
            + (f"usado en consumos guardados: {', '.join(used)}" if used else "sin usar")
        )
        if st.button(
            "Quitar de este escenario",
            icon=":material/visibility_off:",
            disabled=bool(used),
            help="Está en consumos guardados: quítalo antes de esos consumos." if used else None,
        ):
            api.set_profile_hidden(scenario, chosen, hidden=True)
            st.rerun()
    else:
        st.caption("No hay perfiles visibles en este escenario.")
with tab_upload, st.form("upload-profile"):
    upload = st.file_uploader("Fichero con 8760 valores horarios", type=["csv", "xlsx"])
    c1, c2, c3 = st.columns(3)
    profile_name = c1.text_input("Nombre del perfil", placeholder="p. ej. acs_medido")
    column = c2.text_input("Columna (vacío = la última numérica)")
    sep = c3.selectbox(
        "Separador CSV",
        [",", ";", "\t"],
        format_func={",": "Coma", ";": "Punto y coma", "\t": "Tabulador"}.__getitem__,
    )
    normalise = st.checkbox(
        "Normalizar (dividir por la suma)",
        value=True,
        help="Desmárcalo si el fichero ya está normalizado: se comprobará que suma 1.",
    )
    submitted = st.form_submit_button("Importar perfil", icon=":material/upload:")
    if submitted and upload is None:
        st.error("Elige antes un fichero CSV o Excel.")
    elif submitted and upload is not None:
        created, problems = api.import_profile_upload(
            project,
            upload.getvalue(),
            upload.name,
            column=column.strip() or None,
            name=profile_name.strip() or Path(upload.name).stem,
            sep=sep,
            decimal="," if sep == ";" else ".",
            normalise=normalise,
        )
        if problems:
            for problem in problems:
                st.error(problem)
        else:
            if created in hidden:
                api.set_profile_hidden(scenario, created, hidden=False)
            st.success(f"Perfil «{created}» importado.")
with tab_hidden:
    if not hidden:
        st.caption("No has quitado ningún perfil en este escenario.")
    for p in sorted(hidden):
        c1, c2 = st.columns([3, 1])
        c1.markdown(f"`{p}`")
        if c2.button("Volver a mostrar", key=f"show-{p}", icon=":material/visibility:"):
            api.set_profile_hidden(scenario, p, hidden=False)
            st.rerun()

nav_footer("consumos", unsaved="Guarda antes los cambios de las entidades." if unsaved else None)
