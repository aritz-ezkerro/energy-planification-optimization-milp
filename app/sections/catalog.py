"""Entradas > Catálogo de tecnologías: consultar las tecnologías (con su coste anualizado)
y editar la copia del proyecto.

The packaged catalogue is read-only; the user copies it into the project (``catalog.yaml``)
and edits that copy. Every save goes through ``api.save_catalog_raw`` (schema must pass).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st
import yaml
from forms import digest, put, show, show_save_message
from quantity import number_input, quantity_input

from milp_energy import api

defaults = api.defaults

MESSAGE_KEY = "catalog_message"
SELECT_KEY = "catalog_name"
NEXT_KEY = "catalog_name_next"
DEFAULT = "default"
CATEGORY_LABELS = {
    "renewable": "Renovable",
    "heat_pump": "Bomba de calor",
    "boiler": "Caldera",
    "electric_heater": "Resistencia eléctrica",
    "chiller": "Enfriadora",
    "chp": "Cogeneración (CHP)",
    "storage": "Almacenamiento",
}
FIELD_LABELS = {
    "name": "Nombre",
    "lifetime": "Vida útil",
    "capex": "CAPEX",
    "capex_energy": "CAPEX de energía",
    "capex_power": "CAPEX de potencia",
    "fom": "O&M fijo",
    "vom": "O&M variable",
    "fixed_cost": "Coste fijo de inversión",
    "min_size": "Tamaño mínimo",
    "efficiency": "Rendimiento (0-1)",
    "efficiency_el": "Rendimiento eléctrico (0-1)",
    "efficiency_th": "Rendimiento térmico (0-1)",
    "eer": "EER",
    "carnot_efficiency": "Fracción del COP de Carnot (0-1)",
    "sink_temperature": "Temperatura de impulsión",
    "cop_max": "COP máximo",
    "efficiency_charge": "Rendimiento de carga (0-1)",
    "efficiency_discharge": "Rendimiento de descarga (0-1)",
    "self_discharge": "Autodescarga",
    "c_rate_charge": "Tasa C de carga",
    "c_rate_discharge": "Tasa C de descarga",
    "min_soc": "Estado de carga mínimo (0-1)",
    "source": "Fuente de los valores (obligatoria)",
}
#: Fields that are a quantity with a unit (``quantity.UNITS`` kind); the rest are numbers,
#: except the free texts ``name`` and ``source``.
FIELD_KIND = {
    "lifetime": "lifetime",
    "capex": "capex",
    "capex_energy": "capex_energy",
    "capex_power": "capex",
    "fom": "fom",
    "vom": "vom",
    "fixed_cost": "money",
    "min_size": "power",
    "sink_temperature": "temperature",
    "self_discharge": "per_hour",
    "c_rate_charge": "per_hour",
    "c_rate_discharge": "per_hour",
}
TEXT_FIELDS = ("name", "source")


# Module state of the section, set by render() (the helpers below read it).
project: Path
name: str
raw: dict[str, Any]
technologies: dict[str, Any]


def catalog_label(name: str) -> str:
    return "Catálogo del paquete (solo lectura)" if name == DEFAULT else f"{name} (del proyecto)"


def save(raw: dict[str, Any], what: str, *, select: str | None = None) -> None:
    errors = api.save_catalog_raw(project, name, raw)
    st.session_state[MESSAGE_KEY] = {"what": what, "saved": not errors, "errors": errors}
    if select:
        st.session_state[NEXT_KEY] = select
    st.rerun()


def technologies_tab(raw: dict[str, Any], usage: dict[str, list[str]]) -> None:
    c1, c2 = st.columns([1, 2])
    rate = c1.number_input(
        "Tasa de descuento (%)",
        min_value=0.0,
        max_value=30.0,
        value=defaults.CATALOG_DISCOUNT_RATE_PCT,
        step=0.5,
        help="Para el coste anualizado: a(r, n)·CAPEX + O&M fijo (P-ANN).",
    )
    categories = c2.multiselect(
        "Categorías", api.TECH_CATEGORIES, format_func=CATEGORY_LABELS.get, placeholder="Todas"
    )
    try:
        table = api.catalog_overview(raw, discount_rate=rate / 100)
    except api.ScenarioValidationError as exc:
        st.error("El catálogo no es válido. Corrígelo en la pestaña YAML:")
        for problem in exc.problems:
            st.markdown(f"- {problem}")
        return
    if categories:
        table = table[table["category"].isin(categories)]
    n_provisional = int(table["provisional"].sum())
    if n_provisional:
        st.warning(
            f"{n_provisional} de {len(table)} tecnologías tienen valores PROVISIONALES: "
            "verifícalos con la fuente indicada antes de un estudio real.",
            icon=":material/warning:",
        )
    table = table.assign(
        category=table["category"].map(CATEGORY_LABELS),
        used_by=table["id"].map(lambda t: ", ".join(usage.get(t, []))),
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_order=[
            "id",
            "category",
            "name",
            "capex",
            "annual_cost",
            "unit",
            "lifetime_a",
            "used_by",
            "provisional",
            "source",
        ],
        column_config={
            "id": "Id",
            "category": "Categoría",
            "name": "Nombre",
            "capex": st.column_config.NumberColumn(
                "CAPEX", help="EUR/kW (EUR/kWh en almacenamiento)", format="%.0f"
            ),
            "annual_cost": st.column_config.NumberColumn("Coste anualizado", format="%.2f"),
            "unit": "Unidad",
            "lifetime_a": st.column_config.NumberColumn("Vida útil (a)", format="%.0f"),
            "used_by": "Usada en",
            "provisional": st.column_config.CheckboxColumn("Provisional"),
            "source": "Fuente",
        },
    )


def field_input(field: str, current: Any, key: str, container: Any) -> Any:
    """Widget of one technology field: free text, a quantity with its unit or a number."""
    label = FIELD_LABELS.get(field, field)
    if field in TEXT_FIELDS:
        return container.text_input(label, show(current), key=key)
    if field in FIELD_KIND:
        return quantity_input(label, current, FIELD_KIND[field], key=key, container=container)
    return number_input(label, current, key=key, container=container)


def tech_form(tech_id: str, tech: dict[str, Any], used_by: list[str]) -> None:
    category = str(tech.get("category"))
    key = f"tech:{name}:{tech_id}:{digest(tech)}:"
    with st.form(key + "form", border=False):
        new_id = st.text_input(
            "Id",
            tech_id,
            disabled=bool(used_by),
            help="No se puede renombrar mientras la use un escenario." if used_by else None,
            key=key + "id",
        )
        fields = api.TECH_FIELDS.get(category, [])
        columns = st.columns(2)
        values = {
            field: field_input(field, tech.get(field), key + field, columns[i % 2])
            for i, field in enumerate(fields)
        }
        if st.form_submit_button("Guardar tecnología", type="primary", icon=":material/save:"):
            new: dict[str, Any] = {"category": category}
            for field, value in values.items():
                put(new, field, value.strip() if isinstance(value, str) else value)
            new_id = new_id.strip()
            if new_id != tech_id and new_id in technologies:
                st.error(f"Ya existe una tecnología con id «{new_id}».")
            else:
                renamed = {(new_id if t == tech_id else t): v for t, v in technologies.items()}
                renamed[new_id] = new
                save({**raw, "technologies": renamed}, f"tecnología {new_id}")
    with st.form(key + "delete", border=False):
        if used_by:
            st.caption(f"No se puede eliminar: la usan {', '.join(used_by)}.")
        d1, d2 = st.columns([3, 1])
        confirm = d1.checkbox(
            "Confirmo que quiero eliminar esta tecnología",
            disabled=bool(used_by),
            key=key + "confirm",
        )
        clicked = d2.form_submit_button(
            "Eliminar", icon=":material/delete:", disabled=bool(used_by)
        )
        if clicked and confirm:
            remaining = {t: v for t, v in technologies.items() if t != tech_id}
            save({**raw, "technologies": remaining}, f"tecnología {tech_id} eliminada")


def edit_tab(usage: dict[str, list[str]]) -> None:
    with st.form("tech:add", border=True):
        st.markdown("**Añadir tecnología**")
        a1, a2, a3 = st.columns([2, 2, 1], vertical_alignment="bottom")
        category = a1.selectbox(
            "Categoría", api.TECH_CATEGORIES, format_func=CATEGORY_LABELS.get, key="tech:add:cat"
        )
        new_id = a2.text_input("Id", placeholder="p. ej. hp_alta_temp", key="tech:add:id")
        if a3.form_submit_button("Añadir", icon=":material/add:"):
            new_id = new_id.strip()
            if not new_id:
                st.error("Indica un id.")
            elif new_id in technologies:
                st.error(f"Ya existe una tecnología con id «{new_id}».")
            else:
                updated = {**technologies, new_id: api.new_technology(category)}
                save({**raw, "technologies": updated}, f"tecnología {new_id} añadida")
        st.caption(
            "Parte de los valores de la primera tecnología de esa categoría del catálogo del "
            "paquete; edítalos e indica la fuente."
        )
    for tech_id, tech in technologies.items():
        label = CATEGORY_LABELS.get(str(tech.get("category")), str(tech.get("category")))
        with st.expander(f"**{tech_id}** · {tech.get('name') or '—'} · {label}"):
            tech_form(tech_id, tech, usage.get(tech_id, []))


def yaml_tab(path: Path, editable: bool) -> None:
    text = path.read_text(encoding="utf-8")
    if not editable:
        st.code(text, language="yaml")
        return
    content = st.text_area(
        "YAML del catálogo", text, height=500, key=f"catalog:yaml:{name}:{digest(text)}"
    )
    if st.button("Guardar YAML", type="primary", icon=":material/save:"):
        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            st.error(f"YAML no válido: {exc}")
            return
        if not isinstance(data, dict):
            st.error("YAML no válido: el nivel superior debe ser un mapa.")
            return
        save(data, "YAML")


def copy_section() -> None:
    st.info(
        "El catálogo del paquete es de solo lectura. Para cambiar valores, crea una copia en "
        "el proyecto (`catalog.yaml`) y haz que los escenarios la usen.",
        icon=":material/lock:",
    )
    if (project / api.PROJECT_CATALOG).exists():
        st.caption("El proyecto ya tiene `catalog.yaml`: selecciónalo arriba para editarlo.")
        return
    scenarios = api.list_scenarios(project)
    with st.form("catalog:copy", border=True):
        chosen = st.multiselect(
            "Escenarios que pasarán a usar la copia",
            scenarios,
            default=scenarios,
            format_func=lambda p: p.name,
        )
        if st.form_submit_button("Crear copia en el proyecto", icon=":material/content_copy:"):
            api.copy_default_catalog(project, chosen)
            st.session_state[MESSAGE_KEY] = {
                "what": f"copia en {api.PROJECT_CATALOG}",
                "saved": True,
                "errors": [],
            }
            st.session_state[NEXT_KEY] = api.PROJECT_CATALOG
            st.rerun()


def render(project_root: Path) -> None:
    """Catalogue tab of Entradas."""
    global project, name, raw, technologies  # noqa: PLW0603 (page-like section state)
    project = project_root

    names = api.project_catalogs(project)
    if NEXT_KEY in st.session_state:
        st.session_state[SELECT_KEY] = st.session_state.pop(NEXT_KEY)
    if st.session_state.get(SELECT_KEY) not in names:
        st.session_state.pop(SELECT_KEY, None)
    name = st.selectbox("Catálogo", names, format_func=catalog_label, key=SELECT_KEY)
    editable = name != DEFAULT

    message = st.session_state.pop(MESSAGE_KEY, None)
    if message:
        show_save_message(message, "catálogo")

    path = api.catalog_file(project, name)
    try:
        raw = api.load_catalog_raw(project, name)
    except (api.MilpEnergyError, yaml.YAMLError) as exc:
        st.error(f"No se puede leer {path.name}: {exc}")
        if editable and path.is_file():
            yaml_tab(path, editable)
        return
    technologies = dict(raw.get("technologies") or {})
    usage = api.catalog_usage(project, name)

    if not editable:
        copy_section()

    tabs = st.tabs(["Tecnologías", "Editar", "YAML"] if editable else ["Tecnologías", "YAML"])
    with tabs[0]:
        technologies_tab(raw, usage)
    if editable:
        with tabs[1]:
            edit_tab(usage)
    with tabs[-1]:
        yaml_tab(path, editable)
