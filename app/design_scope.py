"""Levels of the Conexiones diagram in Diseño: the cells (top level) and one cell inside.

Pure helpers without Streamlit, so the navigation rules can be tested on their own. They
hold no state: ``app/views/diseno.py`` keeps the level in ``st.session_state[SCOPE_KEY]`` as a
cell key (an entity id or :data:`COMMON`), or ``None`` for the top level.
"""

from __future__ import annotations

from collections.abc import Mapping

from milp_energy import api

#: Key of the common and external cell (grids, fuels, shared equipment).
COMMON = "comunes"

#: Component presets (no demands: they come from Consumos).
CELL_PRESETS = [
    p
    for p, spec in api.defaults.BLOCK_PRESETS.items()
    if "component" in spec and spec["component"]["type"] != "demand"
]
# Grid connections and fuel supplies are common or external: not offered inside a building cell.
_COMMON_ONLY = {"grid_import", "grid_export", "commodity"}
ENTITY_PRESETS = [
    p
    for p in CELL_PRESETS
    if api.defaults.BLOCK_PRESETS[p]["component"]["type"] not in _COMMON_ONLY
]
#: Bus presets: a new bus touches no demand, so it belongs to the common cell.
BUS_PRESETS = [p for p, spec in api.defaults.BLOCK_PRESETS.items() if "bus" in spec]


def scope_of(block_id: str) -> str | None:
    """Cell a navigation block leads to: ``cell:<key>``, ``port:<key>:<carrier>`` -> ``<key>``."""
    for prefix in ("cell:", "port:"):
        if block_id.startswith(prefix):
            key = block_id[len(prefix) :]
            if prefix == "port:":
                key = key.split(":", 1)[0]
            return key or None
    return None


def allowed_presets(scope: str) -> list[str]:
    """Presets that may be added inside the cell ``scope`` (palette and «Añadir bloque»)."""
    if scope == COMMON:
        return [*CELL_PRESETS, *BUS_PRESETS]
    return list(ENTITY_PRESETS)


def entity_of(scope: str | None) -> str | None:
    """Entity a block added in ``scope`` is tagged with (``None`` for the common cell)."""
    return None if scope is None or scope == COMMON else scope


def scope_report(
    report: api.DiagramReport, owners: Mapping[str, str], scope: str
) -> api.DiagramReport:
    """The problems of the blocks of the cell ``scope``. Blocks without owner and the problems
    of the diagram as a whole go to the common cell, as in the cell cards."""
    return api.DiagramReport(
        blocks={b: list(ps) for b, ps in report.blocks.items() if owners.get(b, COMMON) == scope},
        general=list(report.general) if scope == COMMON else [],
    )


def breadcrumb(cell: api.Cell) -> list[str]:
    """«Región › sector › celda» (the common cell has no sector of its own)."""
    if cell.section == COMMON:
        return ["Región", cell.name]
    return ["Región", api.SECTOR_LABELS.get(cell.section, cell.section), cell.name]
