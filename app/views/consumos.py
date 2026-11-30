"""Consumos: entidades (con nº de unidades iguales) y sus consumos con vector, consumo anual y
perfil horario normalizado. La demanda horaria es anual × unidades × perfil.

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
UNITS = {"kWh": 1e-3, "MWh": 1.0, "GWh": 1e3}
COLUMNS = ["id", "Nombre", "Vector", "Consumo anual por unidad", "Unidad", "Perfil"]
SHOWN = COLUMNS[1:]

project = require_project()
page_header("consumos")
require_step("consumos")
scenario, entry = require_scenario(project)
api.ensure_consumptions(scenario)
step_banner(steps()["consumos"])
st.markdown(
    "Primero se recogen las demandas y después se diseña cómo abastecerlas. Agrupa en una "
    "**entidad** los edificios con los mismos consumos e indica cuántos representa. Cada "
    "consumo tiene un **vector**, un **consumo anual por unidad** y un **perfil horario** "
    "normalizado (8760 valores que suman 1): demanda horaria = anual × unidades × perfil."
)

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    if message.get("deleted") and not message["problems"]:
        st.success(f"{message['what']}.", icon=":material/check:")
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


def apply(new_spec: dict[str, Any], what: str) -> None:
    problems = api.apply_consumptions(scenario, new_spec)
    st.session_state[MESSAGE_KEY] = {"what": what, "problems": problems}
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
                "Consumo anual por unidad": float(value),
                "Unidad": unit.strip() if unit.strip() in UNITS else "MWh",
                "Perfil": c["profile"],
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
        value = row.get("Consumo anual por unidad")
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
            "annual": f"{float(value):g} {row.get('Unidad') or 'MWh'}",
            "profile": profile,
        }
        out.append(consumption)
    ids = [c["id"] for c in out]
    for c in out:  # new rows whose provisional id clashes keep apart until ids are assigned
        if ids.count(c["id"]) > 1 and c["id"] not in old:
            c["id"] = api.unique_slug(c["name"], set(ids), fallback="c")
            ids.append(c["id"])
    return out, problems


def pending_edits(key: str, entity: dict[str, Any]) -> bool:
    """True if the editor of an entity has changes that are not saved yet."""
    table = st.session_state.get(f"{key}-table")
    if isinstance(table, dict) and any(
        table.get(k) for k in ("edited_rows", "added_rows", "deleted_rows")
    ):
        return True
    return any(
        k in st.session_state and st.session_state[k] != value
        for k, value in (
            (f"{key}-name", entity["name"]),
            (f"{key}-units", int(entity.get("units", 1))),
            (f"{key}-description", entity.get("description", "")),
        )
    )


def entity_title(entity: dict[str, Any], key: str) -> tuple[str, str]:
    """Expander label and icon with the save state of the entity."""
    consumptions = entity.get("consumptions") or []
    units = int(entity.get("units", 1))
    total = sum(
        float(str(c.get("annual", "0 MWh")).split(" ")[0])
        * UNITS.get(str(c.get("annual", "0 MWh")).split(" ")[-1], 1.0)
        for c in consumptions
    )
    text = (
        f"{entity['name']} · {plural(units, 'unidad', 'unidades')} · "
        f"{plural(len(consumptions), 'consumo')} · {fmt(total * units, 'MWh/a')}"
    )
    state = states.get(entity["id"])
    if pending_edits(key, entity):
        return f":orange[{text} · cambios sin guardar]", ":material/edit_note:"
    if state is not None and state.applied:
        return f":green[{text} · guardado y aplicado]", ":material/cloud_done:"
    return f":orange[{text} · incompleto]", ":material/error:"


def entity_editor(index: int, entity: dict[str, Any]) -> None:
    consumptions = entity.get("consumptions") or []
    key = f"entity-{index}-{digest(entity)}"
    label, icon = entity_title(entity, key)
    state = states.get(entity["id"])
    with st.expander(label, icon=icon, expanded=not consumptions or pending_edits(key, entity)):
        c1, c2 = st.columns([3, 1])
        name = c1.text_input("Nombre de la entidad", entity["name"], key=f"{key}-name")
        n_units = c2.number_input(
            "Nº de unidades iguales",
            min_value=1,
            value=int(entity.get("units", 1)),
            key=f"{key}-units",
            help="Edificios o viviendas con los mismos consumos y características.",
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
                "Consumo anual por unidad": st.column_config.NumberColumn(
                    min_value=0.0, format="%.3f", required=True
                ),
                "Unidad": st.column_config.SelectboxColumn(
                    "Unidad", options=list(UNITS), default="MWh", required=True
                ),
                "Perfil": st.column_config.SelectboxColumn(options=profile_names, required=True),
            },
        )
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
            if not name.strip():
                problems.insert(0, "Pon un nombre a la entidad.")
            if problems:
                for problem in problems:
                    st.error(problem)
            else:
                new = copy.deepcopy(raw_spec)
                new["entities"][index] = {
                    **entity,
                    "name": name.strip(),
                    "description": description,
                    "units": int(n_units),
                    "consumptions": rows,
                }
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


def summary() -> None:
    table = api.consumption_table(spec)
    if table.empty:
        return
    by_carrier = table.groupby("carrier")["annual_total_MWh"].sum()
    cols = st.columns(max(1, len(by_carrier)))
    for col, (carrier, value) in zip(cols, by_carrier.items(), strict=True):
        col.metric(f"Total {CARRIER_LABELS.get(str(carrier), carrier)}", fmt(value, "MWh/a"))


summary()
st.subheader("Entidades")
for i, entity in enumerate(raw_spec.get("entities") or []):
    entity_editor(i, entity)
if not raw_spec.get("entities"):
    st.caption("Todavía no hay entidades. Añade la primera.")

with st.form("new-entity", clear_on_submit=True):
    st.markdown("**Nueva entidad**")
    c1, c2 = st.columns([3, 1])
    name = c1.text_input("Nombre", placeholder="p. ej. Residencial tipo A")
    n_units = c2.number_input("Nº de unidades iguales", min_value=1, value=1)
    if st.form_submit_button("Añadir entidad", icon=":material/add:"):
        if not name.strip():
            st.error("Pon un nombre a la entidad.")
        else:
            new = copy.deepcopy(raw_spec)
            new.setdefault("entities", []).append(
                {
                    "id": api.unique_slug(
                        name, {e["id"] for e in new["entities"]}, fallback="entidad"
                    ),
                    "name": name.strip(),
                    "units": int(n_units),
                    "consumptions": [],
                }
            )
            apply(new, f"Entidad «{name.strip()}»")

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

nav_footer("consumos")
