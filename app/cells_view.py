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
        label = line.label
        average = cell.per_building(line.total)
        if line.maximum is not None and cell.units is not None:
            limit = cell.per_building(line.maximum)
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


def render_cell(cell: api.Cell, *, key: str, add: Callable[[api.Cell], None] | None = None) -> None:
    with st.container(border=True, key=f"{key}:{cell.key}"):
        title = f"**{cell.name}**"
        if cell.units is not None:
            title += f" · × {cell.units} edificios"
        st.markdown(title)
        if cell.networks:
            st.caption("Conectada a: " + ", ".join(cell.networks))
        table = cell_table(cell)
        if table.empty:
            st.caption("Sin consumos ni equipos todavía.")
        else:
            st.dataframe(table, hide_index=True, width="stretch")
        if add is not None:
            add(cell)


def render_sections(
    sections: list[tuple[str, str, list[api.Cell]]],
    *,
    key: str,
    add: Callable[[api.Cell], None] | None = None,
) -> None:
    """One subheader per section and one box per cell; ``add`` draws the cell's add form."""
    for _section, label, cells in sections:
        st.subheader(label)
        for cell in cells:
            render_cell(cell, key=key, add=add)
