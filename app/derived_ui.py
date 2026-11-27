"""Variantes y barridos de un escenario base (UC-7), as two tabs of the Escenario page.

Each variant or sweep is its own YAML file (``scenarios/variants/``, ``scenarios/sweeps/``)
written through ``api.save_variant`` / ``api.save_sweep``; the forms only collect values.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import yaml
from forms import digest, parse, show, show_save_message

from milp_energy import api

MESSAGE_KEY = "derived_message"
DEFAULT_VALUES = "0 EUR/t\n50 EUR/t\n100 EUR/t\n150 EUR/t\n200 EUR/t"
PATH_HELP = (
    "Ruta del campo: `economics.co2_price`, `constraints.co2_cap` o "
    "`components[<id>].<campo>` (p. ej. `components[pv].capacity.max`)."
)


def _remember(subject: str, what: str, report: api.ValidationReport) -> None:
    st.session_state[MESSAGE_KEY] = {
        "subject": subject,
        "what": what,
        "saved": True,
        "errors": report.errors,
        "warnings": report.warnings,
    }
    st.rerun()


def _show_message(subject: str) -> None:
    message = st.session_state.get(MESSAGE_KEY)
    if message and message["subject"] == subject:
        st.session_state.pop(MESSAGE_KEY)
        show_save_message(message, subject)


def _derived_from(files: list[Path], base: Path) -> list[Path]:
    return [f for f in files if api.derived_base(f) == base.resolve()]


def _read(path: Path) -> dict[str, Any]:
    try:
        return api.load_scenario_raw(path)
    except (api.MilpEnergyError, yaml.YAMLError) as exc:
        st.error(f"No se puede leer {path.name}: {exc}")
        return {}


def _paths(raw: dict[str, Any], extra: list[str]) -> list[str]:
    return list(dict.fromkeys([*api.override_paths(raw), *extra]))


def _overrides_editor(raw: dict[str, Any], current: dict[str, Any], key: str) -> pd.DataFrame:
    rows = pd.DataFrame(  # explicit text dtype: an empty table would otherwise be float
        {
            "path": pd.Series(list(current), dtype="string"),
            "value": pd.Series([show(v) for v in current.values()], dtype="string"),
        }
    )
    edited: pd.DataFrame = st.data_editor(
        rows,
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key=key,
        column_config={
            "path": st.column_config.SelectboxColumn(
                "Campo", options=_paths(raw, list(current)), required=True, help=PATH_HELP
            ),
            "value": st.column_config.TextColumn(
                "Valor", required=True, help="Con unidad, p. ej. «500 t» o «5 MW»."
            ),
        },
    )
    return edited


def _overrides_from(table: pd.DataFrame) -> dict[str, Any]:
    """Rows with a field and a value; rows left without a value are ignored."""
    out: dict[str, Any] = {}
    for path, value in zip(table["path"], table["value"], strict=True):
        parsed = parse(str(value)) if isinstance(value, str) else None
        if isinstance(path, str) and path.strip() and parsed is not None:
            out[path.strip()] = parsed
    return out


def _delete_form(project: Path, path: Path, key: str, subject: str) -> None:
    with st.form(key + "delete", border=False):
        d1, d2 = st.columns([3, 1])
        confirm = d1.checkbox(f"Confirmo que quiero eliminar {path.name}", key=key + "confirm")
        if d2.form_submit_button("Eliminar", icon=":material/delete:") and confirm:
            api.delete_derived_scenario(project, path)
            st.session_state[MESSAGE_KEY] = {
                "subject": subject,
                "what": f"{path.stem} eliminado",
                "saved": True,
                "errors": [],
            }
            st.rerun()


def _status(path: Path) -> None:
    report = api.validate_scenario_file(path)
    if report.ok:
        st.caption(f":green[Válido] ({len(report.warnings)} aviso(s)).")
    else:
        st.caption(f":red[NO válido]: {len(report.errors)} error(es).")
        for error in report.errors:
            st.markdown(f"- {error}")


# --- variants --------------------------------------------------------------------------------


def variants_tab(project: Path, base: Path, raw: dict[str, Any]) -> None:
    """Variants of ``base``: list with edit/delete, and a form to create one."""
    _show_message("variante")
    st.caption(
        "Una variante cambia algunos campos del escenario base y hereda el resto: si editas "
        "el base, la variante sigue sus cambios. Se lanza desde «Ejecutar»."
    )
    for path in _derived_from(api.list_variants(project), base):
        spec = _read(path)
        overrides = dict(spec.get("overrides") or {})
        key = f"variant:{path.stem}:{digest(spec)}:"
        with st.expander(f"**{path.stem}** · {len(overrides)} cambio(s)"):
            _status(path)
            with st.form(key + "form", border=False):
                description = st.text_input(
                    "Descripción", show(spec.get("description")), key=key + "desc"
                )
                table = _overrides_editor(raw, overrides, key + "table")
                if st.form_submit_button(
                    "Guardar variante", type="primary", icon=":material/save:"
                ):
                    _save_variant(project, base, path.stem, table, description, overwrite=True)
            _delete_form(project, path, key, "variante")

    with st.form(f"variant:new:{base.name}", border=True):
        st.markdown("**Nueva variante**")
        n1, n2 = st.columns([1, 2])
        name = n1.text_input("Nombre", placeholder="p. ej. tope_co2_500")
        description = n2.text_input("Descripción")
        table = _overrides_editor(
            raw, {"constraints.co2_cap": ""}, f"variant:new:{base.name}:table"
        )
        if st.form_submit_button("Crear variante", icon=":material/add:"):
            _save_variant(project, base, name.strip(), table, description, overwrite=False)


def _save_variant(
    project: Path, base: Path, name: str, table: pd.DataFrame, description: str, *, overwrite: bool
) -> None:
    try:
        _, report = api.save_variant(
            project,
            base,
            name,
            _overrides_from(table),
            description=description.strip(),
            overwrite=overwrite,
        )
    except api.ScenarioValidationError as exc:
        st.error("No se ha guardado: " + "; ".join(exc.problems))
    except api.MilpEnergyError as exc:
        st.error(f"No se ha guardado: {exc}")
    else:
        _remember("variante", f"variante {name}", report)


# --- sweeps ----------------------------------------------------------------------------------


def _values_from(text: str) -> list[Any]:
    return [parse(line) for line in text.splitlines() if line.strip()]


def sweeps_tab(project: Path, base: Path, raw: dict[str, Any]) -> None:
    """Sweeps over ``base``: one run per value of one parameter, launched together."""
    _show_message("barrido")
    st.caption(
        "Un barrido crea un escenario por cada valor de un parámetro (p. ej. 5 precios de "
        "CO₂). Se lanza desde «Ejecutar» y se compara en «Comparar»."
    )
    paths = api.override_paths(raw)
    for path in _derived_from(api.list_sweeps(project), base):
        spec = _read(path)
        values = list(spec.get("values") or [])
        parameter = str(spec.get("parameter", ""))
        key = f"sweep:{path.stem}:{digest(spec)}:"
        with st.expander(f"**{path.stem}** · {parameter} · {len(values)} puntos"):
            _status(path)
            with st.form(key + "form", border=False):
                options = list(dict.fromkeys([parameter, *paths])) if parameter else paths
                new_param = st.selectbox("Parámetro", options, key=key + "param", help=PATH_HELP)
                text = st.text_area(
                    "Valores (uno por línea)",
                    "\n".join(show(v) for v in values),
                    key=key + "values",
                    height=140,
                )
                description = st.text_input(
                    "Descripción", show(spec.get("description")), key=key + "desc"
                )
                if st.form_submit_button("Guardar barrido", type="primary", icon=":material/save:"):
                    _save_sweep(
                        project,
                        base,
                        name=path.stem,
                        parameter=new_param,
                        text=text,
                        description=description,
                        overrides=dict(spec.get("overrides") or {}),
                        overwrite=True,
                    )
            _delete_form(project, path, key, "barrido")

    with st.form(f"sweep:new:{base.name}", border=True):
        st.markdown("**Nuevo barrido**")
        n1, n2 = st.columns([1, 2])
        name = n1.text_input("Nombre", placeholder="p. ej. precio_co2")
        parameter = n2.selectbox("Parámetro", paths, help=PATH_HELP)
        text = st.text_area("Valores (uno por línea)", DEFAULT_VALUES, height=140)
        description = st.text_input("Descripción", key=f"sweep:new:{base.name}:desc")
        if st.form_submit_button("Crear barrido", icon=":material/add:"):
            _save_sweep(
                project,
                base,
                name=name.strip(),
                parameter=parameter,
                text=text,
                description=description,
                overwrite=False,
            )


def _save_sweep(
    project: Path,
    base: Path,
    *,
    name: str,
    parameter: str,
    text: str,
    description: str,
    overrides: dict[str, Any] | None = None,
    overwrite: bool,
) -> None:
    try:
        _, report = api.save_sweep(
            project,
            base,
            name,
            parameter,
            _values_from(text),
            overrides=overrides,
            description=description.strip(),
            overwrite=overwrite,
        )
    except api.ScenarioValidationError as exc:
        st.error("No se ha guardado: " + "; ".join(exc.problems))
    except api.MilpEnergyError as exc:
        st.error(f"No se ha guardado: {exc}")
    else:
        _remember("barrido", f"barrido {name}", report)
