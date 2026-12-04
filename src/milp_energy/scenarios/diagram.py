"""Energy-flow diagram of a scenario: blocks in three fixed columns and their connections.

The diagram is what the Escenario page edits; the scenario YAML is derived from it
(``to_scenario``) and keeps ``schema_version: 1`` unchanged. One block is one component or one
bus of the YAML. A connection is a bus field of a component (``bus``, ``input``, ``output``,
``output_el``, ``output_heat``), so connections need no storage of their own.

What the YAML cannot hold is kept in a layout file (``scenarios/diagrams/<name>.yaml``): the
order of the blocks inside each column, the *draft* blocks, i.e. components that are not
connected yet or do not pass the schema, and the *vector groups*. Drafts never reach the YAML,
so the scenario file always passes the schema.

A vector group is a bus that replaces several buses of the same carrier (``merge_buses``), so
that their consumers share one supply system. It is still one balance node of the single-node
model (C-BAL), not a network. The group remembers its member buses and the connections it
redirected, so ``split_group`` restores them exactly (ADR 0008).

Pure functions on plain dicts: no Streamlit, no solph (docs/ARCHITECTURE.md §2).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from milp_energy import defaults
from milp_energy.domain import Carrier, Component
from milp_energy.errors import MilpEnergyError

Column = Literal["tech", "bus", "load"]
COLUMNS: tuple[Column, ...] = ("tech", "bus", "load")
COLUMN_LABELS: dict[Column, str] = {"tech": "Tecnología", "bus": "Bus", "load": "Consumos"}

BUS_KIND = "bus"
#: Component types that only feed a bus (field ``bus``).
SUPPLY_TYPES = frozenset({"grid_import", "commodity", "renewable"})
#: Component types that only draw from a bus (field ``bus``); drawn in the Consumos column.
LOAD_TYPES = frozenset({"demand", "grid_export"})
CONVERTER_TYPES = frozenset({"heat_pump", "boiler", "electric_heater", "chiller", "chp"})
STORAGE_TYPE = "storage"

#: Bus fields of each component type, in schema order.
PORTS: dict[str, tuple[str, ...]] = {
    "grid_import": ("bus",),
    "grid_export": ("bus",),
    "commodity": ("bus",),
    "renewable": ("bus",),
    "storage": ("bus",),
    "demand": ("bus",),
    "heat_pump": ("input", "output"),
    "boiler": ("input", "output"),
    "electric_heater": ("input", "output"),
    "chiller": ("input", "output"),
    "chp": ("input", "output_el", "output_heat"),
}
#: Carrier a bus field must have (same rule as validation/checks.py ``_expected_carrier``).
EXPECTED_CARRIER: dict[tuple[str, str], str] = {
    ("grid_import", "bus"): "electricity",
    ("grid_export", "bus"): "electricity",
    ("renewable", "bus"): "electricity",
    ("heat_pump", "input"): "electricity",
    ("heat_pump", "output"): "heat_lt",
    ("boiler", "input"): "natural_gas",
    ("boiler", "output"): "heat_lt",
    ("electric_heater", "input"): "electricity",
    ("electric_heater", "output"): "heat_lt",
    ("chiller", "input"): "electricity",
    ("chiller", "output"): "cold",
    ("chp", "input"): "natural_gas",
    ("chp", "output_el"): "electricity",
    ("chp", "output_heat"): "heat_lt",
}
#: Component types whose technology must come from the catalogue, and its category.
TECH_CATEGORY: dict[str, str] = {
    "renewable": "renewable",
    "heat_pump": "heat_pump",
    "boiler": "boiler",
    "electric_heater": "electric_heater",
    "chiller": "chiller",
    "chp": "chp",
    "storage": "storage",
}
CARRIERS = frozenset(str(c) for c in Carrier)
_VALID_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
_COMPONENT = TypeAdapter(Component)
_STRICT = {"strict_units": True}


class DiagramError(MilpEnergyError):
    """An edit the diagram cannot apply (the message says why)."""


def column_of(kind: str) -> Column:
    if kind == BUS_KIND:
        return "bus"
    return "load" if kind in LOAD_TYPES else "tech"


@dataclass
class Block:
    """A bus (``kind == "bus"``) or a component (``kind`` = its ``type``)."""

    id: str
    kind: str
    #: The raw bus/component dict as in the YAML (unit strings), ``id`` and ``type`` included.
    data: dict[str, Any]

    @property
    def column(self) -> Column:
        return column_of(self.kind)

    @property
    def is_bus(self) -> bool:
        return self.kind == BUS_KIND


@dataclass(frozen=True)
class Edge:
    """A connection drawn in the diagram, in the direction of the energy."""

    source: str
    target: str
    #: The component bus field this connection sets.
    port: str
    bidirectional: bool = False


@dataclass
class Diagram:
    #: Global order: YAML order of buses and components, then new blocks.
    blocks: list[Block] = field(default_factory=list)
    #: Order inside each column (ids); blocks missing here go last.
    order: dict[str, list[str]] = field(default_factory=dict)
    #: Vector groups: group bus id -> {"members": [bus dicts], "links": {component id:
    #: {port: member bus id}}}. See :func:`merge_buses`.
    groups: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Demand blocks generated from the consumptions (``scenarios.consumptions.sync_diagram``).
    managed: list[str] = field(default_factory=list)
    #: Display name of generated buses (``bus id -> «Servicios · electricidad»``).
    labels: dict[str, str] = field(default_factory=dict)
    #: Demand ids whose vector or circuit changed while the consumptions were incomplete:
    #: ``scenarios.consumptions.sync_diagram`` places them again on the next complete save.
    pending_moves: list[str] = field(default_factory=list)
    #: Equipment blocks generated from the consumptions (the existing heating of each building
    #: subtype, ``scenarios.subtypes.sync_existing_equipment``); edited in Consumos only.
    managed_equipment: list[str] = field(default_factory=list)

    def is_managed(self, block_id: str) -> bool:
        """Whether a block is generated from the consumptions (a demand or the existing
        equipment of a subtype): Diseño shows it locked."""
        return block_id in self.managed or block_id in self.managed_equipment

    def block(self, block_id: str) -> Block:
        for b in self.blocks:
            if b.id == block_id:
                return b
        raise DiagramError(f"there is no block '{block_id}' in the diagram")

    def has(self, block_id: str) -> bool:
        return any(b.id == block_id for b in self.blocks)

    def column(self, column: Column) -> list[Block]:
        """Blocks of a column in display order."""
        members = [b for b in self.blocks if b.column == column]
        rank = {bid: i for i, bid in enumerate(self.order.get(column, []))}
        return sorted(members, key=lambda b: rank.get(b.id, len(rank)))

    def buses(self) -> dict[str, str]:
        """bus id -> carrier."""
        return {b.id: str(b.data.get("carrier", "")) for b in self.blocks if b.is_bus}

    def edges(self) -> list[Edge]:
        buses = self.buses()
        out: list[Edge] = []
        for b in self.blocks:
            for port in PORTS.get(b.kind, ()):
                bus = b.data.get(port)
                if not isinstance(bus, str) or bus not in buses:
                    continue
                if b.kind == STORAGE_TYPE:
                    out.append(Edge(bus, b.id, port, bidirectional=True))
                elif b.kind in LOAD_TYPES or port == "input":
                    out.append(Edge(bus, b.id, port))
                else:
                    out.append(Edge(b.id, bus, port))
        return out

    def copy(self) -> Diagram:
        return copy.deepcopy(self)


# --- YAML <-> diagram ----------------------------------------------------------------------


def from_scenario(raw: dict[str, Any], layout: dict[str, Any] | None = None) -> Diagram:
    """Diagram of a raw scenario dict plus its layout (column order and draft blocks)."""
    layout = layout or {}
    blocks: list[Block] = []
    for bus in raw.get("buses") or []:
        if isinstance(bus, dict):
            blocks.append(Block(str(bus.get("id", "")), BUS_KIND, dict(bus)))
    for comp in raw.get("components") or []:
        if isinstance(comp, dict):
            blocks.append(Block(str(comp.get("id", "")), str(comp.get("type", "")), dict(comp)))
    known = {b.id for b in blocks}
    for draft in layout.get("drafts") or []:
        if isinstance(draft, dict) and str(draft.get("id", "")) not in known:
            blocks.append(Block(str(draft["id"]), str(draft.get("type", "")), dict(draft)))
    order = {
        str(col): [str(i) for i in ids]
        for col, ids in (layout.get("order") or {}).items()
        if isinstance(ids, list)
    }
    buses = {b.id for b in blocks if b.is_bus}
    groups = {
        str(gid): copy.deepcopy(g)
        for gid, g in (layout.get("groups") or {}).items()
        if isinstance(g, dict) and str(gid) in buses
    }
    managed = [str(i) for i in layout.get("consumptions") or []]
    labels = {str(k): str(v) for k, v in (layout.get("labels") or {}).items()}
    pending = [str(i) for i in layout.get("pending_moves") or []]
    equipment = [str(i) for i in layout.get("equipment") or []]
    return Diagram(
        blocks=blocks,
        order=order,
        groups=groups,
        managed=managed,
        labels=labels,
        pending_moves=pending,
        managed_equipment=equipment,
    )


def is_draft(block: Block, buses: dict[str, str]) -> bool:
    """True if a component cannot go to the YAML yet (unconnected or failing the schema)."""
    if block.is_bus:
        return False
    if any(block.data.get(p) not in buses for p in PORTS.get(block.kind, ("bus",))):
        return True
    return bool(schema_problems(block.data))


def to_scenario(raw: dict[str, Any], diagram: Diagram) -> tuple[dict[str, Any], dict[str, Any]]:
    """(new scenario dict, layout dict). Keys other than buses/components are kept as they are."""
    buses = diagram.buses()
    new = copy.deepcopy(raw)
    new["buses"] = [copy.deepcopy(b.data) for b in diagram.blocks if b.is_bus]
    new["components"] = [
        copy.deepcopy(b.data) for b in diagram.blocks if not b.is_bus and not is_draft(b, buses)
    ]
    drafts = [copy.deepcopy(b.data) for b in diagram.blocks if is_draft(b, buses)]
    layout: dict[str, Any] = {"order": {c: [b.id for b in diagram.column(c)] for c in COLUMNS}}
    if drafts:
        layout["drafts"] = drafts
    groups = {gid: g for gid, g in diagram.groups.items() if diagram.has(gid)}
    if groups:
        layout["groups"] = copy.deepcopy(groups)
    if diagram.managed:
        layout["consumptions"] = list(diagram.managed)
    if diagram.labels:
        layout["labels"] = dict(diagram.labels)
    if diagram.pending_moves:
        layout["pending_moves"] = list(diagram.pending_moves)
    if diagram.managed_equipment:
        layout["equipment"] = list(diagram.managed_equipment)
    return new, layout


# --- edits ---------------------------------------------------------------------------------


def _unique_id(diagram: Diagram, base: str) -> str:
    if not diagram.has(base):
        return base
    n = 2
    while diagram.has(f"{base}_{n}"):
        n += 1
    return f"{base}_{n}"


def add_block(diagram: Diagram, preset: str, *, index: int | None = None) -> tuple[Diagram, str]:
    """New block from ``defaults.BLOCK_PRESETS[preset]``; returns (diagram, new id)."""
    spec = defaults.BLOCK_PRESETS.get(preset)
    if spec is None:
        raise DiagramError(f"unknown block preset '{preset}'")
    new = diagram.copy()
    block_id = _unique_id(new, str(spec["id"]))
    if "bus" in spec:
        block = Block(block_id, BUS_KIND, {"id": block_id, **copy.deepcopy(spec["bus"])})
    else:
        data = {"id": block_id, **copy.deepcopy(spec["component"])}
        block = Block(block_id, str(data["type"]), data)
    new.blocks.append(block)
    ids = [b.id for b in new.column(block.column)]
    ids.remove(block_id)
    ids.insert(len(ids) if index is None else max(0, min(index, len(ids))), block_id)
    new.order[block.column] = ids
    return new, block_id


def move_block(diagram: Diagram, block_id: str, index: int) -> Diagram:
    new = diagram.copy()
    block = new.block(block_id)
    ids = [b.id for b in new.column(block.column)]
    ids.remove(block_id)
    ids.insert(max(0, min(index, len(ids))), block_id)
    new.order[block.column] = ids
    return new


def delete_block(diagram: Diagram, block_id: str) -> Diagram:
    """Remove a block; deleting a bus disconnects the components that used it.

    Deleting a vector group dissolves it instead (no member bus or connection is lost).
    """
    if block_id in diagram.groups:
        return split_group(diagram, block_id)
    new = diagram.copy()
    block = new.block(block_id)
    new.blocks = [b for b in new.blocks if b.id != block_id]
    for ids in new.order.values():
        if block_id in ids:
            ids.remove(block_id)
    if block.is_bus:
        for b in new.blocks:
            for port in PORTS.get(b.kind, ()):
                if b.data.get(port) == block_id:
                    del b.data[port]
    return new


def remove_blocks(diagram: Diagram, block_ids: Collection[str]) -> Diagram:
    """Delete component blocks and what vector groups and pending moves remember of them.

    ``managed`` is kept: it lists the series columns the next complete save has to drop.
    """
    new = diagram.copy()
    for block_id in block_ids:
        if not new.has(block_id):
            continue
        new = delete_block(new, block_id)
        for group in new.groups.values():
            (group.get("links") or {}).pop(block_id, None)
    new.pending_moves = [i for i in new.pending_moves if i not in set(block_ids)]
    return new


def _port_for(component: Block, bus_carrier: str, *, into_component: bool) -> str:
    """Bus field set by a connection between ``component`` and a bus of ``bus_carrier``."""
    kind = component.kind
    if kind in SUPPLY_TYPES:
        if into_component:
            raise DiagramError(
                f"'{component.id}' is a supply: connect it from the block to a bus, not the reverse"
            )
        return "bus"
    if kind in LOAD_TYPES or kind == STORAGE_TYPE:
        return "bus"
    if kind not in CONVERTER_TYPES:
        raise DiagramError(f"block '{component.id}' of type '{kind}' cannot be connected")
    if into_component:
        return "input"
    if kind == "chp":
        return "output_el" if bus_carrier == "electricity" else "output_heat"
    return "output"


def connect(diagram: Diagram, source: str, target: str) -> Diagram:
    """Connect two blocks (one must be a bus): sets the matching component bus field."""
    new = diagram.copy()
    a, b = new.block(source), new.block(target)
    if a.is_bus == b.is_bus:
        raise DiagramError(
            f"'{source}' and '{target}': connect a technology or a consumer through a bus"
        )
    bus, comp = (a, b) if a.is_bus else (b, a)
    carrier = str(bus.data.get("carrier", ""))
    # Consumers and storage take the bus whatever way the user drew the line.
    into_component = a.is_bus and comp.kind not in LOAD_TYPES
    port = _port_for(comp, carrier, into_component=into_component)
    expected = EXPECTED_CARRIER.get((comp.kind, port))
    if expected is not None and expected != carrier:
        raise DiagramError(
            f"'{comp.id}' ({port}) needs a bus of carrier '{expected}', "
            f"but '{bus.id}' carries '{carrier}'"
        )
    comp.data[port] = bus.id
    return new


def disconnect(diagram: Diagram, source: str, target: str) -> Diagram:
    new = diagram.copy()
    for edge in new.edges():
        if {edge.source, edge.target} == {source, target}:
            comp = new.block(edge.target if new.block(edge.source).is_bus else edge.source)
            comp.data.pop(edge.port, None)
            return new
    raise DiagramError(f"there is no connection between '{source}' and '{target}'")


def update_block(diagram: Diagram, block_id: str, data: dict[str, Any]) -> Diagram:
    """Replace a block's fields (from its form). Keeps its connections; renames references."""
    new = diagram.copy()
    block = new.block(block_id)
    new_id = str(data.get("id", block_id)).strip()
    if not _VALID_ID.match(new_id):
        raise DiagramError(
            f"invalid id '{new_id}': start with a letter; use letters, digits, '_' or '-'"
        )
    if new_id != block_id and new.has(new_id):
        raise DiagramError(f"id '{new_id}' is already used by another block")
    updated = {k: v for k, v in data.items() if v is not None}
    updated["id"] = new_id
    if block.is_bus:
        updated.pop("type", None)
    else:
        updated["type"] = block.kind
        for port in PORTS.get(block.kind, ()):  # connections are edited in the diagram
            updated.pop(port, None)
            if port in block.data:
                updated[port] = block.data[port]
    block.id, block.data = new_id, updated
    if new_id != block_id:
        _rename_references(new, block_id, new_id, bus=block.is_bus)
    return new


def _rename_references(diagram: Diagram, old: str, new: str, *, bus: bool) -> None:
    for ids in diagram.order.values():
        if old in ids:
            ids[ids.index(old)] = new
    if bus:
        if old in diagram.groups:
            diagram.groups[new] = diagram.groups.pop(old)
        for b in diagram.blocks:
            for port in PORTS.get(b.kind, ()):
                if b.data.get(port) == old:
                    b.data[port] = new


def rename_ids(diagram: Diagram, components: dict[str, str], buses: dict[str, str]) -> Diagram:
    """Rename components and buses everywhere (ports, order, groups, managed demands and
    equipment, pending moves, labels).

    Both mappings apply at once (old ids of the diagram as it is). A component that reads its
    own series column (``profile: ts:<old id>``) reads the renamed one. When several buses end
    with the same id they become one bus: their connections are joined, and inside a vector
    group the duplicated members are kept once. Ids missing from the diagram are ignored.
    """
    new = diagram.copy()

    def comp(i: str) -> str:
        return components.get(i, i)

    def bus(i: str) -> str:
        return buses.get(i, i)

    kept: list[Block] = []
    seen: set[str] = set()
    for b in new.blocks:
        if b.is_bus:
            b.id = bus(b.id)
        else:
            old = b.id
            b.id = comp(old)
            if b.data.get("profile") == f"ts:{old}":
                b.data["profile"] = f"ts:{b.id}"
            for port in PORTS.get(b.kind, ()):
                value = b.data.get(port)
                if isinstance(value, str):
                    b.data[port] = bus(value)
        b.data["id"] = b.id
        if b.id in seen:
            continue  # two buses renamed to one: keep the first
        seen.add(b.id)
        kept.append(b)
    new.blocks = kept
    new.order = {
        col: list(dict.fromkeys(bus(i) if col == "bus" else comp(i) for i in ids))
        for col, ids in new.order.items()
    }
    groups: dict[str, dict[str, Any]] = {}
    for gid, group in new.groups.items():
        members: list[dict[str, Any]] = []
        for m in group.get("members") or []:
            if isinstance(m, dict):
                member = {**m, "id": bus(str(m.get("id")))}
                if all(x["id"] != member["id"] for x in members):
                    members.append(member)
        links = {
            comp(str(c)): {p: bus(str(v)) for p, v in (ports or {}).items()}
            for c, ports in (group.get("links") or {}).items()
        }
        groups[bus(gid)] = {**group, "members": members, "links": links}
    new.groups = groups
    new.managed = list(dict.fromkeys(comp(i) for i in new.managed))
    new.pending_moves = list(dict.fromkeys(comp(i) for i in new.pending_moves))
    new.managed_equipment = list(dict.fromkeys(comp(i) for i in new.managed_equipment))
    new.labels = {bus(k): v for k, v in new.labels.items()}
    return new


# --- vector groups -------------------------------------------------------------------------

GROUP_PREFIX = "grupo"


def is_group(diagram: Diagram, block_id: str) -> bool:
    return block_id in diagram.groups


def group_members(diagram: Diagram, group_id: str) -> list[str]:
    """Ids of the buses merged into a group, in merge order."""
    group = diagram.groups.get(group_id) or {}
    return [str(m.get("id")) for m in group.get("members") or [] if isinstance(m, dict)]


#: Spanish name of each carrier (UI text).
CARRIER_LABELS = {
    "electricity": "electricidad",
    "heat_lt": "calor",
    "cold": "frío",
    "natural_gas": "combustibles",
}

_SUFFIX = re.compile(r"_(\d+)$")


def block_label(diagram: Diagram, block_id: str) -> str:
    """Name a block is shown with (UI text), so that ids stay out of sight.

    A component shows its name (``description``); a generated bus its label («Servicios ·
    electricidad»); a vector group «Grupo calor (2)»; any other bus «Bus de <vector>» (with the
    number of its id, if any). The id is only the last resort.
    """
    if not diagram.has(block_id):
        return block_id
    block = diagram.block(block_id)
    if not block.is_bus:
        return str(block.data.get("description") or diagram.labels.get(block_id) or block_id)
    carrier = str(block.data.get("carrier", ""))
    vector = CARRIER_LABELS.get(carrier, carrier)
    members = group_members(diagram, block_id)
    if members:
        return f"Grupo {vector} ({len(members)})"
    if block_id in diagram.labels:
        return diagram.labels[block_id]
    match = _SUFFIX.search(block_id)
    return f"Bus de {vector}" + (f" {match.group(1)}" if match else "")


def _ports_on(diagram: Diagram, bus_id: str) -> dict[str, dict[str, str]]:
    """component id -> {port: bus_id} for every connection to ``bus_id``."""
    out: dict[str, dict[str, str]] = {}
    for b in diagram.blocks:
        for port in PORTS.get(b.kind, ()):
            if b.data.get(port) == bus_id:
                out.setdefault(b.id, {})[port] = bus_id
    return out


def merge_buses(diagram: Diagram, source: str, target: str) -> tuple[Diagram, str]:
    """Merge bus ``source`` into bus ``target`` (same carrier); returns (diagram, group id).

    Both may already be groups. The result is one group bus whose members are all the original
    buses; every connection to them now points to the group, and the group records where each
    one pointed before, so :func:`split_group` can undo the merge without losing anything.
    """
    if source == target:
        raise DiagramError("drop the bus on a different bus to merge them")
    new = diagram.copy()
    a, b = new.block(source), new.block(target)
    if not (a.is_bus and b.is_bus):
        raise DiagramError(f"only buses can be merged ('{source}', '{target}')")
    carrier = str(b.data.get("carrier"))
    if str(a.data.get("carrier")) != carrier:
        raise DiagramError(
            f"'{source}' carries '{a.data.get('carrier')}' and '{target}' carries '{carrier}': "
            "only buses of the same vector can be merged"
        )
    members: list[dict[str, Any]] = []
    links: dict[str, dict[str, str]] = {}
    for bus in (b, a):  # the target first: it anchors the group in the column order
        _absorb(new, bus, members, links)
    n = 1
    while new.has(f"{GROUP_PREFIX}_{carrier}_{n}") or f"{GROUP_PREFIX}_{carrier}_{n}" in new.groups:
        n += 1
    group_id = f"{GROUP_PREFIX}_{carrier}_{n}"
    position = [x.id for x in new.column("bus")].index(target)
    new.blocks = [x for x in new.blocks if x.id not in (source, target)]
    new.blocks.append(Block(group_id, BUS_KIND, {"id": group_id, "carrier": carrier}))
    ids = [x for x in new.order.get("bus", []) if x not in (source, target)]
    ids.insert(min(position, len(ids)), group_id)
    new.order["bus"] = ids
    for comp, ports in links.items():
        if new.has(comp):
            for port in ports:
                new.block(comp).data[port] = group_id
    new.groups[group_id] = {"members": members, "links": links}
    return new, group_id


def _absorb(
    diagram: Diagram, bus: Block, members: list[dict[str, Any]], links: dict[str, dict[str, str]]
) -> None:
    """Add a bus (or the members of a group) and its connections to a new group."""
    group = diagram.groups.pop(bus.id, None)
    if group is None:
        members.append(copy.deepcopy(bus.data))
        for comp, ports in _ports_on(diagram, bus.id).items():
            links.setdefault(comp, {}).update(ports)
        return
    members += [copy.deepcopy(m) for m in group.get("members") or []]
    for comp, ports in (group.get("links") or {}).items():
        links.setdefault(str(comp), {}).update(ports)
    # connections made to the group after it was created go back to its first member
    anchor = str((group.get("members") or [{}])[0].get("id", bus.id))
    for comp, ports in _ports_on(diagram, bus.id).items():
        for port in ports:
            links.setdefault(comp, {}).setdefault(port, anchor)


def split_group(diagram: Diagram, group_id: str) -> Diagram:
    """Dissolve a vector group: restore its member buses and the connections it redirected.

    A connection made to the group after merging goes to its first member bus.
    """
    group = diagram.groups.get(group_id)
    if group is None:
        raise DiagramError(f"'{group_id}' is not a group of buses")
    new = diagram.copy()
    group = new.groups.pop(group_id)
    members = [m for m in group.get("members") or [] if isinstance(m, dict)]
    member_ids = [str(m.get("id")) for m in members]
    position = [x.id for x in new.column("bus")].index(group_id)
    new.blocks = [x for x in new.blocks if x.id != group_id]
    taken = {x.id for x in new.blocks}
    restored = [m for m in members if str(m.get("id")) not in taken]
    for m in restored:
        new.blocks.append(Block(str(m["id"]), BUS_KIND, copy.deepcopy(m)))
    ids = [x for x in new.order.get("bus", []) if x != group_id]
    for k, m in enumerate(restored):
        ids.insert(min(position + k, len(ids)), str(m["id"]))
    new.order["bus"] = ids
    links: dict[str, dict[str, str]] = group.get("links") or {}
    anchor = member_ids[0] if member_ids else None
    for b in new.blocks:
        for port in PORTS.get(b.kind, ()):
            if b.data.get(port) != group_id:
                continue
            original = (links.get(b.id) or {}).get(port, anchor)
            if original is None:
                del b.data[port]
            else:
                b.data[port] = original
    return new


def merge_by_carrier(diagram: Diagram, carrier: str) -> Diagram:
    """Merge every bus of ``carrier`` into one group (no-op with fewer than two)."""
    new = diagram
    while True:
        ids = [b.id for b in new.column("bus") if b.data.get("carrier") == carrier]
        if len(ids) < 2:
            return new
        new, _ = merge_buses(new, ids[1], ids[0])


# --- validation ----------------------------------------------------------------------------


def schema_problems(component: dict[str, Any]) -> list[str]:
    """Schema errors of one component dict (strict units), ignoring missing bus fields."""
    probe = dict(component)
    for port in PORTS.get(str(component.get("type")), ()):
        probe.setdefault(port, "placeholder_bus")
    try:
        _COMPONENT.validate_python(probe, context=_STRICT)
    except PydanticValidationError as exc:
        return [
            f"{'.'.join(str(p) for p in err['loc'][1:]) or 'type'}: {err['msg']}"
            for err in exc.errors()
        ]
    return []


@dataclass
class DiagramReport:
    #: block id -> problems of that block.
    blocks: dict[str, list[str]] = field(default_factory=dict)
    #: Problems of the diagram as a whole.
    general: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.general and not any(self.blocks.values())

    def messages(self) -> list[str]:
        return [*self.general, *(f"{b}: {p}" for b, ps in self.blocks.items() for p in ps)]


def _series_refs(value: Any) -> list[str]:
    if isinstance(value, str) and value.startswith("ts:"):
        return [value[3:]]
    if isinstance(value, dict):
        return [ref for v in value.values() for ref in _series_refs(v)]
    return []


def _connection_problems(block: Block, buses: dict[str, str]) -> list[str]:
    problems = []
    for port in PORTS.get(block.kind, ("bus",)):
        value = block.data.get(port)
        if value is None:
            problems.append(f"missing connection: {port}")
        elif value not in buses:
            problems.append(f"{port} '{value}' is not a bus of the diagram")
        else:
            expected = EXPECTED_CARRIER.get((block.kind, port))
            if expected is not None and buses[value] != expected:
                problems.append(
                    f"{port} bus '{value}' carries '{buses[value]}', needs '{expected}'"
                )
    return problems


def _reference_problems(
    block: Block, technologies: dict[str, str] | None, series_columns: set[str] | None
) -> list[str]:
    problems = []
    category = TECH_CATEGORY.get(block.kind)
    tech = block.data.get("technology")
    if technologies is not None and category is not None:
        if tech not in technologies:
            problems.append(f"technology '{tech}' is not in the catalogue")
        elif technologies[str(tech)] != category:
            problems.append(
                f"technology '{tech}' is a '{technologies[str(tech)]}', not '{category}'"
            )
    if series_columns is not None:
        problems += [
            f"series column '{ref}' does not exist in Entradas"
            for ref in _series_refs(block.data)
            if ref not in series_columns
        ]
    return problems


def _bus_problems(block: Block, producers: int, consumers: int) -> list[str]:
    problems = []
    if block.data.get("carrier") not in CARRIERS:
        problems.append(f"unknown carrier '{block.data.get('carrier')}'")
    if producers == 0:
        problems.append("the bus has no supply (connect a technology or a grid to it)")
    if consumers == 0:
        problems.append("the bus feeds nothing (connect a consumer or a technology)")
    return problems


def validate(
    diagram: Diagram,
    *,
    technologies: dict[str, str] | None = None,
    series_columns: set[str] | None = None,
) -> DiagramReport:
    """Live checks of the editor.

    ``technologies`` maps catalogue ids to categories and ``series_columns`` lists the columns
    of the scenario's series; when given, references to them are checked too.
    """
    report = DiagramReport()
    buses = diagram.buses()
    edges = diagram.edges()
    linked = {e.source for e in edges} | {e.target for e in edges}

    ids = [b.id for b in diagram.blocks]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        report.general.append(f"id '{dup}' is used by more than one block")
    if not any(b.kind == "demand" for b in diagram.blocks):
        report.general.append("add at least one consumer (demand) block")

    producers: dict[str, int] = dict.fromkeys(buses, 0)
    consumers: dict[str, int] = dict.fromkeys(buses, 0)
    for e in edges:
        if diagram.block(e.source).is_bus:
            consumers[e.source] += 1  # storage counts as a consumer, never as a source
        else:
            producers[e.target] += 1

    for b in diagram.blocks:
        if b.is_bus:
            problems = _bus_problems(b, producers[b.id], consumers[b.id])
        else:
            problems = [] if b.id in linked else ["the block is not connected"]
            problems += _connection_problems(b, buses)
            problems += [f"invalid field {p}" for p in schema_problems(b.data)]
            problems += _reference_problems(b, technologies, series_columns)
            bus = b.data.get("bus")
            if b.kind == "demand" and bus in buses and producers[str(bus)] == 0:
                problems.append(f"nothing supplies its bus '{bus}'")
        if problems:
            report.blocks[b.id] = problems
    return report
