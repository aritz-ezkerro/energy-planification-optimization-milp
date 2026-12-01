"""Cells (entities of Consumos) and the equipment tagged with them (v0.3).

A component of the diagram belongs to a cell through its ``entity`` field; without it the
component is common. Pure functions: no Streamlit, no solph, no I/O.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios.consumptions import BuildingType, Sector

#: Sectors in the order the lists are grouped by.
SECTORS: tuple[str, ...] = tuple(str(s) for s in Sector)
#: Section of the entities without sector.
UNCLASSIFIED = "sin_clasificar"
#: Section of what belongs to no entity; always the last one.
COMMON = "comunes"
SECTOR_LABELS: dict[str, str] = {
    str(Sector.DOMESTIC): "Doméstico",
    str(Sector.SERVICES): "Servicios",
    str(Sector.INDUSTRY): "Industria",
    str(Sector.TRANSPORT): "Transporte",
    UNCLASSIFIED: "Sin clasificar",
    COMMON: "Comunes y externos",
}
BUILDING_TYPE_LABELS: dict[str, str] = {str(t): str(t).capitalize() for t in BuildingType}


def entity_blocks(diagram: dg.Diagram, entity_id: str) -> list[str]:
    """Ids of the blocks tagged with ``entity_id``."""
    return [b.id for b in diagram.blocks if b.data.get("entity") == entity_id]


def retag_blocks(
    diagram: dg.Diagram, renames: Mapping[str, str], removed: Collection[str]
) -> dg.Diagram:
    """Carry the entity tags over a change of the entities.

    First the blocks of the ``removed`` entities are deleted, then the tags are renamed
    (``renames``: old entity id -> new one, applied at once). Both use the old ids, so an
    entity that takes the id of a removed one does not take its equipment.
    """
    new = remove_blocks(diagram, [i for e in removed for i in entity_blocks(diagram, e)])
    for block in new.blocks:
        tag = block.data.get("entity")
        if isinstance(tag, str) and tag in renames:
            block.data["entity"] = renames[tag]
    return new


def remove_blocks(diagram: dg.Diagram, block_ids: Collection[str]) -> dg.Diagram:
    """Delete component blocks and what vector groups and pending moves remember of them.

    ``managed`` is kept: it lists the series columns the next complete save has to drop.
    """
    new = diagram.copy()
    for block_id in block_ids:
        if not new.has(block_id):
            continue
        new = dg.delete_block(new, block_id)
        for group in new.groups.values():
            (group.get("links") or {}).pop(block_id, None)
    new.pending_moves = [i for i in new.pending_moves if i not in set(block_ids)]
    return new
