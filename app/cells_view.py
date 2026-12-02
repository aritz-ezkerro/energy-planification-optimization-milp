"""Drawing of cells (one box per building type, grouped by sector), shared by Diseño and
Resultados. Pure presentation of ``api.Cell``: no modelling logic.

The boxes are bordered containers, so border and text follow the light and dark themes.
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd
import streamlit as st
from ui_state import fmt

from milp_energy import api

COLUMNS = ("Equipo", "Media por edificio", "Total")


def power_text(mw: float, unit: str = "MW") -> str:
    """Power (``MW``) or energy (``MWh``) in kilo units below 1, else in mega units."""
    kilo = "kW" if unit == "MW" else "kWh"
    if abs(mw) < 1:
        return f"{fmt(mw * 1000, kilo, digits=0 if abs(mw) >= 0.1 else 1)}"
    return fmt(mw, unit, digits=1 if abs(mw) < 100 else 0)


def _value(value: float, unit: str) -> str:
    if unit in ("MW", "MWh"):
        return power_text(value, unit)
    return fmt(value, unit, digits=0)


def cell_table(cell: api.Cell) -> pd.DataFrame:
    """Rows of a cell: its consumption and its equipment, average per building and total."""
    rows: list[tuple[str, str, str]] = []
    for line in (*cell.demand, *cell.equipment):
        label = line.title  # «Caldera de gas · Gas natural» for a building subtype
        # a subtype line: over the buildings of its subtype, not of the whole type
        average = cell.line_per_building(line, line.total)
        if line.maximum is not None and cell.units is not None:
            limit = cell.line_per_building(line, line.maximum)
            assert limit is not None
            label += f" (máx. {_value(limit, line.unit)} por edificio)"
        rows.append(
            (
                label,
                "" if average is None else _value(average, line.unit),
                _value(line.total, line.unit),
            )
        )
    return pd.DataFrame(rows, columns=list(COLUMNS))


def result_table(cell: api.Cell) -> pd.DataFrame:
    """Installed equipment of a cell in a run: existing, new and total; the average per
    building only where the cell has buildings (not the common equipment nor transport)."""
    per_building = cell.units is not None
    rows: list[tuple[str, ...]] = []
    for line in cell.equipment:
        row = (
            line.title,
            _value(line.existing, line.unit),
            _value(line.total - line.existing, line.unit),
            _value(line.total, line.unit),
        )
        if per_building:
            average = cell.line_per_building(line, line.total)
            assert average is not None
            row += (_value(average, line.unit),)
        rows.append(row)
    columns = ["Equipo", "Existente", "Nuevo", "Total"] + (["Media por edificio"] * per_building)
    return pd.DataFrame(rows, columns=columns)


def render_cell(
    cell: api.Cell,
    *,
    key: str,
    add: Callable[[api.Cell], None] | None = None,
    table_of: Callable[[api.Cell], pd.DataFrame] = cell_table,
    empty: str = "Sin consumos ni equipos todavía.",
) -> None:
    with st.container(border=True, key=f"{key}:{cell.key}"):
        title = f"**{cell.name}**"
        if cell.units is not None:
            title += f" · × {cell.units} edificios"
        st.markdown(title)
        if cell.networks:
            st.caption("Conectada a: " + ", ".join(cell.networks))
        table = table_of(cell)
        if table.empty:
            st.caption(empty)
        else:
            st.dataframe(table, hide_index=True, width="stretch")
        if add is not None:
            add(cell)


def render_sections(
    sections: list[tuple[str, str, list[api.Cell]]],
    *,
    key: str,
    add: Callable[[api.Cell], None] | None = None,
    table_of: Callable[[api.Cell], pd.DataFrame] = cell_table,
    empty: str = "Sin consumos ni equipos todavía.",
) -> None:
    """One subheader per section and one box per cell; ``add`` draws the cell's add form."""
    for _section, label, cells in sections:
        st.subheader(label)
        for cell in cells:
            render_cell(cell, key=key, add=add, table_of=table_of, empty=empty)
