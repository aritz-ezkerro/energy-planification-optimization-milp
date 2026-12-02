"""Existing heating of the building subtypes: one managed boiler per subtype with ``heating``.

A subtype (:class:`milp_energy.scenarios.consumptions.Subtype`) may declare the boiler its
buildings already have. :func:`sync_existing_equipment` keeps one ``boiler`` block per such
subtype in the diagram, generated from the consumptions like the demands
(``Diagram.managed_equipment``, locked in Diseño):

- id ``caldera_<entity id>_<subtype id>`` (:func:`boiler_id`), tagged with ``entity`` and
  ``subtype``;
- ``output`` = the heat bus of the subtype (``own_bus_id(entity, "heat_lt", subtype name)``,
  the bus of its split heat demands) or the vector group it was merged into;
- ``input`` = ``fuel_bus`` when that bus is in the diagram; otherwise the block stays a draft
  and the diagram report shows the missing connection;
- ``capacity.existing`` = ``existing_power`` if set, else the hourly heat peak of the subtype
  (:func:`peak_heat_mw`), recomputed on every save of the consumptions.

Pure functions: no Streamlit, no solph, no I/O.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

import numpy as np
import pandas as pd

from milp_energy.domain import Carrier
from milp_energy.scenarios import consumptions as cs
from milp_energy.scenarios import diagram as dg

BOILER_PREFIX = "caldera"
BOILER_TYPE = "boiler"
_HEAT = str(Carrier.HEAT_LT)


def boiler_id(entity: cs.Entity, subtype: cs.Subtype) -> str:
    """Id of the managed boiler of a subtype (shortened with a hash past 64 characters)."""
    return cs.short_id(f"{BOILER_PREFIX}_{entity.id}_{subtype.id}")


def heat_bus_id(entity: cs.Entity, subtype: cs.Subtype) -> str:
    """Heat bus of a subtype: the bus of its split heat demands (circuit = subtype name)."""
    return cs.own_bus_id(entity, _HEAT, subtype.name)


def find_subtype(
    spec: cs.ConsumptionSpec, entity_id: str, subtype_id: str
) -> tuple[cs.Entity, cs.Subtype]:
    entity = spec.entity(entity_id)
    if entity is None:
        raise ValueError(f"there is no entity '{entity_id}' in the consumptions")
    subtype = next((s for s in entity.subtypes if s.id == subtype_id), None)
    if subtype is None:
        raise ValueError(f"entity '{entity_id}' has no subtype '{subtype_id}'")
    return entity, subtype


def peak_heat_mw(
    spec: cs.ConsumptionSpec,
    profiles: pd.DataFrame,
    entity_id: str,
    subtype_id: str,
    *,
    dt_h: float = 1.0,
) -> float:
    """Hourly peak (MW) of the heat consumptions of one subtype of the raw ``spec``.

    The subtype takes ``annual · units_subtype`` of each heat consumption of its entity
    (``annual`` is per building), so its demand is sum_c annual_c · units · p_c,t / dt and the
    peak is the largest hourly value of that sum. 0 when the entity has no heat consumption or
    its energy or profiles are 0. ``spec`` must be free of ``spec_problems``.
    """
    entity, subtype = find_subtype(spec, entity_id, subtype_id)
    hourly: cs.FloatArray | None = None
    for c in entity.consumptions:
        if str(c.carrier) != _HEAT or c.annual == 0 or c.profile not in profiles.columns:
            continue
        values = c.annual * subtype.units * profiles[c.profile].to_numpy(dtype=np.float64) / dt_h
        hourly = values if hourly is None else hourly + values
    if hourly is None or hourly.size == 0:
        return 0.0
    return max(0.0, float(hourly.max()))


def resolve_bus(diagram: dg.Diagram, bus_id: str) -> str | None:
    """Where a connection to ``bus_id`` goes: that bus, the vector group it was merged into,
    or ``None`` if it is not in the diagram."""
    if bus_id in diagram.buses():
        return bus_id
    for group_id in diagram.groups:
        if bus_id in dg.group_members(diagram, group_id):
            return group_id
    return None


def connect_port(diagram: dg.Diagram, data: dict[str, Any], port: str, bus_id: str) -> None:
    """Set ``port`` of the block ``data`` to ``bus_id`` (or its group, remembering the member
    so that splitting the group restores it); nothing if the bus is not in the diagram."""
    target = resolve_bus(diagram, bus_id)
    if target is None:
        return
    data[port] = target
    if target != bus_id:
        group = diagram.groups[target]
        group.setdefault("links", {}).setdefault(str(data["id"]), {})[port] = bus_id


def _free_id(diagram: dg.Diagram, base: str, taken: Collection[str]) -> str:
    """``base``, or ``base_2``, ``base_3``... when a block that is not managed equipment
    already has it (a managed one keeps its id across saves); never one of ``taken``."""
    candidate, n = base, 2
    while candidate in taken or (
        diagram.has(candidate) and candidate not in diagram.managed_equipment
    ):
        candidate, n = cs.short_id(f"{base}_{n}"), n + 1
    return candidate


def mw_text(value: float) -> str:
    return f"{value:.10g} MW"


def sync_existing_equipment(
    diagram: dg.Diagram, raw_spec: cs.ConsumptionSpec, profiles: pd.DataFrame
) -> dg.Diagram:
    """Make the managed boilers of the diagram match the subtypes of ``raw_spec`` (with
    subtypes, not flattened; free of ``spec_problems``).

    Each subtype with ``heating`` gets (or keeps, rebuilt) its boiler (see the module
    docstring); ``diagram.managed_equipment`` lists them afterwards. The managed boilers of
    subtypes that were deleted or lost their ``heating`` are removed; any other block (manual
    equipment of a deleted subtype included) is left as it is. Call it after
    ``consumptions.sync_diagram``, so the heat buses of the subtypes exist.

    A removed boiler takes with it the generated heat bus it fed when nothing else uses that
    bus any more (``consumptions.drop_unused_bus``: ``sync_diagram`` kept it for the boiler).
    A block that is not managed and already has the boiler's id is never overwritten: the
    boiler takes the first free id ``<id>_2``, ``<id>_3``... (:func:`_free_id`).
    """
    new = diagram.copy()
    wanted: dict[str, tuple[cs.Entity, cs.Subtype]] = {}
    for e in raw_spec.entities:
        for s in e.subtypes:
            if s.heating:
                wanted[_free_id(diagram, boiler_id(e, s), wanted)] = (e, s)
    gone = [i for i in diagram.managed_equipment if i not in wanted and new.has(i)]
    fed = {new.block(i).data.get("output") for i in gone}
    new = dg.remove_blocks(new, gone)
    for bus in sorted(b for b in fed if isinstance(b, str)):
        cs.drop_unused_bus(new, bus)
        if not new.has(bus):
            new.labels.pop(bus, None)
    for block_id, (e, s) in wanted.items():
        for group in new.groups.values():
            (group.get("links") or {}).pop(block_id, None)  # rebuilt below
        power = s.existing_power
        if power is None:
            power = peak_heat_mw(raw_spec, profiles, e.id, s.id)
        data: dict[str, Any] = {
            "id": block_id,
            "type": BOILER_TYPE,
            "description": f"Caldera existente · {e.name} · {s.name}",
            "technology": s.heating,
            "entity": e.id,
            "subtype": s.id,
            "capacity": {"existing": mw_text(power)},
        }
        if s.fuel_bus is not None:
            connect_port(new, data, "input", s.fuel_bus)
        connect_port(new, data, "output", heat_bus_id(e, s))
        if new.has(block_id):
            block = new.block(block_id)
            block.kind, block.data = BOILER_TYPE, dict(data)
        else:
            new.blocks.append(dg.Block(block_id, BOILER_TYPE, dict(data)))
    new.managed_equipment = list(wanted)
    return new
