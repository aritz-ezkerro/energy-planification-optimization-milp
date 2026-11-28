"""Entradas > Series temporales (UC-2): importar CSV/Excel con unidades, validar, guardar,
asignar y visualizar."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import streamlit as st
from ui_state import fmt, is_dark

from milp_energy import api, viz

defaults = api.defaults

VALID_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


@st.cache_data(show_spinner="Leyendo series…")
def load_table(path: str, modified: float) -> api.TimeSeriesTable:  # modified: cache key
    return api.load_timeseries_file(Path(path))


def view_tab(project: Path, dark: bool) -> None:
    """Browse a series table: stats, week plot and heatmap."""
    files = api.list_timeseries(project)
    if not files:
        st.info("El proyecto no tiene series. Impórtalas en la pestaña «Importar CSV/Excel».")
    else:
        chosen = st.selectbox("Fichero", files, format_func=lambda p: p.name)
        table = load_table(str(chosen), chosen.stat().st_mtime)
        meta = table.meta
        st.caption(
            f"{table.periods} pasos horarios · {len(table.data.columns)} columnas"
            + (f" · zona horaria {meta.timezone}" if meta.timezone else "")
        )
        for note in meta.notes:
            st.markdown(f"- :blue[Nota:] {note}")
        stats = table.data.agg(["min", "mean", "max"]).T
        st.dataframe(
            pd.DataFrame(
                {
                    "columna": list(meta.columns),
                    "unidad": [c.unit_internal for c in meta.columns.values()],
                    "unidad original": [c.unit_source for c in meta.columns.values()],
                    "mín": stats["min"].to_numpy(),
                    "media": stats["mean"].to_numpy(),
                    "máx": stats["max"].to_numpy(),
                    "fuente": [c.source for c in meta.columns.values()],
                    "relleno": [c.filled or "" for c in meta.columns.values()],
                }
            ),
            hide_index=True,
            width="stretch",
            column_config={
                k: st.column_config.NumberColumn(format="%.4g") for k in ("mín", "media", "máx")
            },
        )
        column = st.selectbox("Columna", list(table.data.columns))
        unit = table.unit(column)
        values = table.data[column].rename(column)
        days = max(1, table.periods // 24)
        start_day = 1
        if days > 7:
            start_day = st.slider(
                "Primer día de la semana mostrada", 1, days - 6, 1, key="series_day"
            )
        st.plotly_chart(
            viz.timeseries_figure(
                values, unit=unit, start=(start_day - 1) * 24, hours=168, dark=dark
            ),
            width="stretch",
        )
        st.plotly_chart(viz.heatmap_figure(values, unit=unit, dark=dark), width="stretch")
        if unit == "MW":  # energy only makes sense for power columns (1 h steps)
            summary = f"Energía en el horizonte: {fmt(values.sum(), 'MWh', digits=1)}"
        else:
            summary = f"Media: {fmt(values.mean(), unit, digits=3)}"
        st.caption(f"{summary} · pico: {fmt(values.max(), unit, digits=3)}")


def import_tab(project: Path) -> None:
    """Import a CSV/Excel file (check, then save as Parquet)."""
    st.markdown(
        "Primera columna `timestamp` (ISO 8601) u `hour` (0..n-1); el resto con la unidad en la "
        "cabecera, p. ej. `demand_el [kW]`, `price_import [EUR/MWh]`, `ef_grid [kg/kWh]`, "
        "`t_ambient [degC]`, `pv_cf [-]`. Se convierten a unidades internas al importar."
    )
    upload = st.file_uploader("Fichero CSV o Excel", type=["csv", "txt", "xlsx", "xls"])
    with st.expander("Opciones de lectura"):
        c1, c2, c3 = st.columns(3)
        sep = c1.text_input("Separador (CSV)", value=defaults.IMPORT_OPTIONS["sep"])
        decimal = c2.text_input("Separador decimal (CSV)", value=defaults.IMPORT_OPTIONS["decimal"])
        sheet = c3.text_input(
            "Hoja (Excel)", value=defaults.IMPORT_OPTIONS["sheet"], placeholder="primera"
        )
        c4, c5, c6 = st.columns(3)
        timezone = c4.text_input(
            "Zona horaria de marcas sin desfase", value=defaults.IMPORT_OPTIONS["timezone"]
        )
        fill = c5.selectbox(
            "Huecos",
            ["none", "linear"],
            index=["none", "linear"].index(defaults.IMPORT_OPTIONS["fill"]),
            format_func={"none": "Error si faltan datos", "linear": "Interpolar"}.__getitem__,
        )
        periods = int(
            c6.number_input(
                "Pasos esperados",
                value=defaults.IMPORT_OPTIONS["periods"],
                min_value=24,
                step=24,
            )
        )
    target = st.text_input(
        "Guardar como (timeseries/<nombre>.parquet)", value=defaults.IMPORT_OPTIONS["target"]
    )
    options = {
        "timezone": timezone or None,
        "sep": sep or ",",
        "decimal": decimal or ".",
        "sheet": sheet or None,
        "fill": fill,
        "periods": periods,
    }
    col_check, col_save, _ = st.columns([2, 2, 3])
    check = col_check.button("Comprobar", icon=":material/fact_check:", disabled=upload is None)
    save = col_save.button(
        "Importar y guardar", type="primary", icon=":material/save:", disabled=upload is None
    )
    if upload is not None and (check or save):
        destination = None
        if save:
            if not VALID_NAME.match(target):
                st.error("Nombre no válido: usa letras, números, '_' o '-'.")
                return
            destination = project / "timeseries" / f"{target}.parquet"
        try:
            imported, saved = api.import_timeseries_upload(
                upload.getvalue(), upload.name, destination=destination, **options
            )
        except api.ScenarioValidationError as exc:
            st.error(f"No se puede importar: {len(exc.problems)} problema(s).")
            for problem in exc.problems:
                st.markdown(f"- {problem}")
        else:
            if saved is not None:
                st.success(f"Guardado {saved.name} ({imported.periods} pasos).")
                load_table.clear()
            else:
                n_columns = len(imported.data.columns)
                st.success(f"Fichero correcto: {imported.periods} pasos, {n_columns} columnas.")
            for note in imported.meta.notes:
                st.markdown(f"- :blue[Nota:] {note}")
            st.dataframe(
                pd.DataFrame(
                    {
                        "columna": list(imported.meta.columns),
                        "unidad original": [c.unit_source for c in imported.meta.columns.values()],
                        "unidad interna": [c.unit_internal for c in imported.meta.columns.values()],
                        "relleno": [c.filled or "" for c in imported.meta.columns.values()],
                    }
                ),
                hide_index=True,
                width="stretch",
            )


def assign_section(project: Path) -> None:
    """Point a scenario to a series table of the project."""
    st.markdown("**Asignar series a un escenario**")
    scenarios = api.list_scenarios(project)
    files = api.list_timeseries(project)
    if scenarios and files:
        a1, a2, a3 = st.columns([2, 2, 1])
        scenario = a1.selectbox(
            "Escenario", scenarios, format_func=lambda p: p.name, key="assign_scn"
        )
        series = a2.selectbox("Series", files, format_func=lambda p: p.name, key="assign_ts")
        if a3.button("Asignar", icon=":material/link:"):
            try:
                api.set_scenario_timeseries(scenario, series)
            except api.MilpEnergyError as exc:
                st.error(str(exc))
            else:
                report = api.validate_scenario_file(scenario)
                if report.ok:
                    st.success(f"{scenario.name} usa ahora {series.name} y es válido.")
                else:
                    st.warning(f"{scenario.name} usa ahora {series.name}, pero no es válido:")
                    for error in report.errors:
                        st.markdown(f"- {error}")
    else:
        st.caption("Hace falta al menos un escenario y un fichero de series.")


def render(project: Path) -> None:
    """Series tab of Entradas."""
    tab_view, tab_import = st.tabs(["Ver series", "Importar CSV/Excel"])
    with tab_view:
        view_tab(project, is_dark())
    with tab_import:
        import_tab(project)
        st.divider()
        assign_section(project)
