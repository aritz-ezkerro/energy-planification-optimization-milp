"""Consumos: entidades (con nº de unidades iguales), agrupaciones y consumos con su vector, su
consumo anual y su perfil horario normalizado. La demanda horaria es anual × unidades × perfil.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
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
from milp_energy.viz import CARRIER_LABELS

MESSAGE_KEY = "consumption_message"
UNITS = {"kWh": 1e-3, "MWh": 1.0, "GWh": 1e3}
COLUMNS = ["id", "Nombre", "Agrupación", "Vector", "Consumo anual por unidad", "Unidad", "Perfil"]

project = require_project()
require_step("consumos")
scenario, entry = require_scenario(project)
api.ensure_consumptions(scenario)
page_header("consumos", "Consumos", scenario=entry)
step_banner(steps()["consumos"])
st.markdown(
    "Primero se recogen las demandas y después se diseña cómo abastecerlas. Agrupa en una "
    "**entidad** los edificios con los mismos consumos e indica cuántos representa. Cada "
    "consumo tiene un **vector**, un **consumo anual por unidad** y un **perfil horario** "
    "normalizado (8760 valores que suman 1): demanda horaria = anual × unidades × perfil."
)

message = st.session_state.pop(MESSAGE_KEY, None)
if message:
    if message["problems"]:
        st.warning(
            "Guardado, pero el paso no está completo:\n"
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
profile_names = list(profiles.columns)
raw_spec: dict[str, Any] = api.dump_consumptions(spec)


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
                "Agrupación": c.get("group", ""),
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
    """Consumption dicts from the editor; keeps ids (and imported demand ids) of old rows."""
    old = {c["id"]: c for c in previous}
    taken: set[str] = set()
    out, problems = [], []
    for n, row in enumerate(table.to_dict("records"), start=1):
        name = str(row.get("Nombre") or "").strip()
        if not name:
            if any(row.get(k) not in (None, "") for k in COLUMNS[2:]):
                problems.append(f"fila {n}: falta el nombre")
            continue
        cid = row.get("id")
        if not isinstance(cid, str) or not cid or cid in taken:
            cid = api.unique_slug(name, taken | set(old), fallback="consumo")
        taken.add(cid)
        value = row.get("Consumo anual por unidad")
        if value is None or pd.isna(value):
            problems.append(f"«{name}»: falta el consumo anual")
            continue
        consumption: dict[str, Any] = {
            "id": cid,
            "name": name,
            "group": str(row.get("Agrupación") or "").strip(),
            "carrier": row.get("Vector") or "electricity",
            "annual": f"{float(value):g} {row.get('Unidad') or 'MWh'}",
            "profile": row.get("Perfil") or "plano",
        }
        if old.get(cid, {}).get("block"):
            consumption["block"] = old[cid]["block"]
        out.append(consumption)
    return out, problems


def entity_editor(index: int, entity: dict[str, Any]) -> None:
    consumptions = entity.get("consumptions") or []
    units = int(entity.get("units", 1))
    total = sum(
        float(str(c.get("annual", "0 MWh")).split(" ")[0])
        * UNITS.get(str(c.get("annual", "0 MWh")).split(" ")[-1], 1.0)
        for c in consumptions
    )
    label = (
        f"{entity['name']} · {units} unidad(es) · {len(consumptions)} consumo(s) · "
        f"{fmt(total * units, 'MWh/a')}"
    )
    with st.expander(label, icon=":material/apartment:", expanded=not consumptions):
        key = f"entity-{entity['id']}"
        with st.form(key):
            c1, c2 = st.columns([3, 1])
            name = c1.text_input("Nombre de la entidad", entity["name"])
            n_units = c2.number_input(
                "Nº de unidades iguales",
                min_value=1,
                value=units,
                help="Edificios o viviendas con los mismos consumos y características.",
            )
            description = st.text_input("Descripción", entity.get("description", ""))
            st.markdown("**Consumos** (añade filas al final de la tabla)")
            table = st.data_editor(
                consumption_rows(entity),
                num_rows="dynamic",
                hide_index=True,
                width="stretch",
                key=f"{key}-table",
                column_config={
                    "id": st.column_config.TextColumn("id", disabled=True, width="small"),
                    "Nombre": st.column_config.TextColumn(required=True),
                    "Agrupación": st.column_config.TextColumn(
                        help="Libre, p. ej. consumo_residencial: ordena los consumos"
                    ),
                    "Vector": st.column_config.SelectboxColumn(
                        options=api.CARRIERS, required=True, default="electricity"
                    ),
                    "Consumo anual por unidad": st.column_config.NumberColumn(
                        min_value=0.0, format="%.3f", required=True
                    ),
                    "Unidad": st.column_config.SelectboxColumn(
                        options=list(UNITS), default="MWh", required=True
                    ),
                    "Perfil": st.column_config.SelectboxColumn(
                        options=profile_names, required=True, default="plano"
                    ),
                },
            )
            if st.form_submit_button("Guardar entidad", type="primary", icon=":material/save:"):
                rows, problems = rows_to_consumptions(table, consumptions)
                if problems:
                    for problem in problems:
                        st.error(problem)
                else:
                    new = copy.deepcopy(raw_spec)
                    new["entities"][index] = {
                        **entity,
                        "name": name.strip() or entity["name"],
                        "description": description,
                        "units": int(n_units),
                        "consumptions": rows,
                    }
                    apply(new, f"Entidad «{name}»")
        groups = sorted({c.get("group", "") for c in consumptions} - {""})
        if groups:
            st.caption("Agrupaciones: " + " · ".join(groups))
        if st.button("Eliminar entidad", key=f"{key}-delete", icon=":material/delete:"):
            new = copy.deepcopy(raw_spec)
            del new["entities"][index]
            apply(new, f"Entidad «{entity['name']}» eliminada")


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

with st.form("new-entity"):
    st.markdown("**Nueva entidad**")
    c1, c2 = st.columns([3, 1])
    name = c1.text_input("Nombre", placeholder="p. ej. Residencial tipo A")
    n_units = c2.number_input("Nº de unidades iguales", min_value=1, value=1)
    if st.form_submit_button("Añadir entidad", icon=":material/add:"):
        if not name.strip():
            st.error("Pon un nombre a la entidad.")
        else:
            new = copy.deepcopy(raw_spec)
            taken = {e["id"] for e in new.get("entities") or []}
            new.setdefault("entities", []).append(
                {
                    "id": api.unique_slug(name, taken, fallback="entidad"),
                    "name": name.strip(),
                    "units": int(n_units),
                    "consumptions": [],
                }
            )
            apply(new, f"Entidad «{name}»")

st.subheader("Biblioteca de perfiles")
st.caption(
    "Perfiles horarios normalizados (suman 1) compartidos por todos los escenarios del proyecto. "
    "Los perfiles por defecto son sintéticos: sustitúyelos por perfiles medidos cuando los tengas."
)
usage = api.profile_usage(project)
tab_view, tab_upload = st.tabs(["Ver perfiles", "Importar perfil (CSV/Excel)"])
with tab_view:
    if profile_names:
        chosen = st.selectbox("Perfil", profile_names)
        values = profiles[chosen].to_numpy()
        daily = pd.DataFrame(
            {
                "día": range(1, len(values) // 24 + 1),
                "fracción diaria": values.reshape(-1, 24).sum(1),
            }
        ).set_index("día")
        st.area_chart(daily, height=220)
        st.caption(
            f"Suma: {values.sum():.6f} · máximo horario: {values.max():.2e} · "
            f"usado en: {', '.join(usage.get(chosen, [])) or 'ningún consumo'}"
        )
        if not usage.get(chosen) and st.button("Eliminar perfil", icon=":material/delete:"):
            api.delete_profile(project, chosen)
            st.rerun()
with tab_upload, st.form("upload-profile"):
    upload = st.file_uploader("Fichero con 8760 valores horarios", type=["csv", "xlsx"])
    c1, c2, c3 = st.columns(3)
    profile_name = c1.text_input("Nombre del perfil", placeholder="p. ej. acs_medido")
    column = c2.text_input("Columna (vacío = la última numérica)")
    sep = c3.selectbox("Separador CSV", [",", ";", "\t"], format_func=repr)
    normalise = st.checkbox(
        "Normalizar (dividir por la suma)",
        value=True,
        help="Desmárcalo si el fichero ya está normalizado: se comprobará que suma 1.",
    )
    if st.form_submit_button("Importar perfil", icon=":material/upload:") and upload:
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
            st.success(f"Perfil «{created}» importado.")

nav_footer("consumos")
