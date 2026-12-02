"""Cells (entities of Consumos) and the equipment tagged with them (v0.3).

A component of the diagram belongs to a cell through its ``entity`` field; without it the
component is common. :func:`build_cells` is the one model of "what each building type has",
used both with the design (:func:`design_sizes`) and with the results of a run. Pure
functions: no Streamlit, no solph, no I/O.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple

from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from milp_energy import defaults
from milp_energy.domain import Carrier, Component
from milp_energy.domain.components import Commodity, Demand, GridExport, GridImport, Storage
from milp_energy.scenarios import diagram as dg
from milp_energy.scenarios import subtypes as sub
from milp_energy.scenarios.consumptions import (
    CARRIER_NAMES,
    STRICT,
    BuildingType,
    ConsumptionSpec,
    Entity,
    Sector,
    Subtype,
    demand_id,
    flatten,
)
from milp_energy.units import parse_value

if TYPE_CHECKING:
    import pandas as pd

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
    diagram: dg.Diagram,
    renames: Mapping[str, str],
    removed: Collection[str],
    subtypes: Mapping[tuple[str, str], tuple[str, str]] | None = None,
) -> dg.Diagram:
    """Carry the entity and subtype tags over a change of the entities.

    First the blocks of the ``removed`` entities are deleted, then the tags are renamed
    (``renames``: old entity id -> new one; ``subtypes``: (old entity id, old subtype id) ->
    (new entity id, new subtype id); all applied at once). All use the old ids, so an entity
    that takes the id of a removed one does not take its equipment.
    """
    new = dg.remove_blocks(diagram, [i for e in removed for i in entity_blocks(diagram, e)])
    for block in new.blocks:
        tag = block.data.get("entity")
        if not isinstance(tag, str):
            continue
        sub = block.data.get("subtype")
        if subtypes and isinstance(sub, str) and (tag, sub) in subtypes:
            block.data["subtype"] = subtypes[(tag, sub)][1]
        if tag in renames:
            block.data["entity"] = renames[tag]
    return new


_COMPONENT: TypeAdapter[Component] = TypeAdapter(Component)


def roof_pv_limit_mw(roof_area_m2: float) -> float:
    """Largest roof PV of a cell in MW, from the roof area of all its buildings."""
    kwp = roof_area_m2 * defaults.ROOF_PV_DENSITY_KWP_PER_M2 * defaults.ROOF_PV_USABLE_SHARE
    return kwp / 1000  # P-ROOF


class Sizing(NamedTuple):
    """Capacity of one component, in ``unit`` (``"MW"`` or ``"MWh"``)."""

    existing: float
    total: float
    #: Largest total the model may reach; ``None`` = no investment.
    maximum: float | None
    unit: str


@dataclass(frozen=True)
class SubtypeInfo:
    """A building subtype of an entity, as a run keeps it (``entities.json``)."""

    id: str
    name: str
    #: How many of the entity's buildings belong to it.
    units: int

    @classmethod
    def from_subtype(cls, subtype: Subtype) -> SubtypeInfo:
        return cls(id=subtype.id, name=subtype.name, units=subtype.units)


@dataclass(frozen=True)
class EntityInfo:
    """What a cell needs to know of an entity of Consumos (kept with each run).

    Built from the entity as stored (with its subtypes): the annual energy per vector is the
    same as that of the flattened entity, since :func:`flatten` keeps the type's total.
    """

    id: str
    name: str
    sector: str | None
    building_type: str | None
    units: int
    #: Roof area of all the buildings of the entity, in m².
    roof_area_m2: float | None
    #: Annual energy of all the units per vector (MWh/a).
    annual_mwh: dict[str, float]
    #: Building subtypes (empty if the entity has none).
    subtypes: tuple[SubtypeInfo, ...] = ()

    @classmethod
    def from_entity(cls, entity: Entity) -> EntityInfo:
        annual: dict[str, float] = {}
        for c in entity.consumptions:
            carrier = str(c.carrier)
            annual[carrier] = annual.get(carrier, 0.0) + c.annual * entity.units
        return cls(
            id=entity.id,
            name=entity.name,
            sector=None if entity.sector is None else str(entity.sector),
            building_type=None if entity.building_type is None else str(entity.building_type),
            units=entity.units,
            roof_area_m2=entity.roof_area_m2,
            annual_mwh=annual,
            subtypes=tuple(SubtypeInfo.from_subtype(s) for s in entity.subtypes),
        )

    @classmethod
    def from_snapshot(cls, data: Mapping[str, Any]) -> EntityInfo:
        """Read an item of ``entities.json`` (the area may carry its unit)."""
        area = data.get("roof_area_m2")
        subtypes = tuple(
            SubtypeInfo(id=str(s["id"]), name=str(s.get("name") or s["id"]), units=int(s["units"]))
            for s in data.get("subtypes") or []
        )
        return cls(
            id=str(data["id"]),
            name=str(data.get("name") or data["id"]),
            sector=data.get("sector"),
            building_type=data.get("building_type"),
            units=int(data.get("units", 1)),
            roof_area_m2=None if area is None else parse_value(area, "m**2", allow_bare=True),
            annual_mwh={str(k): float(v) for k, v in (data.get("annual_MWh") or {}).items()},
            subtypes=subtypes,
        )

    def to_snapshot(self) -> dict[str, Any]:
        """Item of ``entities.json``; ``subtypes`` only when there are some (as before them)."""
        out: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "sector": self.sector,
            "building_type": self.building_type,
            "units": self.units,
            "roof_area_m2": self.roof_area_m2,
            "annual_MWh": dict(self.annual_mwh),
        }
        if self.subtypes:
            out["subtypes"] = [
                {"id": s.id, "name": s.name, "units": s.units} for s in self.subtypes
            ]
        return out

    @property
    def section(self) -> str:
        return self.sector if self.sector in SECTORS else UNCLASSIFIED


@dataclass(frozen=True)
class CellLine:
    """One technology (or one demand vector) of a cell, added over its components."""

    label: str
    carrier: str
    unit: str
    existing: float
    total: float
    maximum: float | None
    components: tuple[str, ...]
    #: Name of the building subtype its components serve (their ``subtype`` tag); ``None`` =
    #: the whole cell (no tag, or a tag naming no subtype of the entity).
    subtype: str | None = None
    #: Id of that subtype (``None`` with ``subtype``).
    subtype_id: str | None = None

    @property
    def title(self) -> str:
        """What the line is shown as: «<label> · <subtype>», or the label alone."""
        return self.label if self.subtype is None else f"{self.label} · {self.subtype}"


@dataclass(frozen=True)
class Cell:
    key: str
    name: str
    section: str
    building_type: str | None
    #: Number of buildings; ``None`` = only totals make sense (transport, common, unknown).
    units: int | None
    equipment: tuple[CellLine, ...]
    demand: tuple[CellLine, ...]
    networks: tuple[str, ...] = ()
    #: Building subtypes of the entity (empty without them, and for the common cell).
    subtypes: tuple[SubtypeInfo, ...] = ()

    def per_building(self, value: float) -> float | None:
        """Average per building of a total of the cell."""
        return None if self.units is None else value / self.units

    def units_of(self, line: CellLine) -> int | None:
        """Buildings a line serves: those of its subtype, else all of the cell."""
        if self.units is None:
            return None
        found = next((s for s in self.subtypes if s.id == line.subtype_id), None)
        return self.units if found is None else found.units

    def line_per_building(self, line: CellLine, value: float) -> float | None:
        """Average per building of a total of ``line`` (over its subtype's buildings)."""
        units = self.units_of(line)
        return None if units is None else value / units


def _output_bus(component: Mapping[str, Any]) -> str:
    for port in ("output", "output_el", "bus"):
        if component.get(port):
            return str(component[port])
    return ""


def _line(
    label: str,
    carrier: str,
    unit: str,
    parts: Sequence[tuple[str, Sizing]],
    subtype: tuple[str, str] | None = None,
) -> CellLine:
    maximum = None
    if any(s.maximum is not None for _, s in parts):
        # a part without investment can only reach what it already has
        maximum = sum(s.total if s.maximum is None else s.maximum for _, s in parts)
    return CellLine(
        label=label,
        carrier=carrier,
        unit=unit,
        existing=sum(s.existing for _, s in parts),
        total=sum(s.total for _, s in parts),
        maximum=maximum,
        components=tuple(i for i, _ in parts),
        subtype=None if subtype is None else subtype[1],
        subtype_id=None if subtype is None else subtype[0],
    )


def build_cells(
    entities: Sequence[EntityInfo],
    components: Sequence[Mapping[str, Any]],
    sizes: Mapping[str, Sizing],
    names: Mapping[str, str],
    *,
    carriers: Mapping[str, str],
    networks: Mapping[str, tuple[str, ...]] | None = None,
    min_total: float | None = None,
    unknown_tags_common: bool = False,
) -> list[Cell]:
    """One cell per entity (even without equipment) plus the common one, in section order.

    ``sizes`` and ``names`` are keyed by component id (components without size are left
    out), ``carriers`` by bus id and ``networks`` by cell key. Equipment lines are added by
    (name, unit, subtype): a component tagged with a ``subtype`` of its entity gets a line of
    that subtype (:attr:`CellLine.subtype` = its name), the rest one by type, as before the
    subtypes; ``min_total`` hides the ones below it. Demands are not equipment: the
    demand lines of a cell come from the annual energy of its entity.

    A tag naming no entity gets its own «Sin clasificar» cell (a run keeps what it had);
    with ``unknown_tags_common`` its equipment goes to the common cell instead, as
    :func:`block_owners` places it in the design.
    """
    networks = networks or {}
    known = {e.id: e for e in entities}
    subtype_of = {(e.id, s.id): (s.id, s.name) for e in entities for s in e.subtypes}
    # cell key -> (label, unit, (subtype id, name)) -> carrier and (component id, size)
    parts: dict[
        str | None,
        dict[tuple[str, str, tuple[str, str] | None], tuple[str, list[tuple[str, Sizing]]]],
    ] = {}
    unknown: list[str] = []
    for component in components:
        component_id = str(component.get("id", ""))
        size = sizes.get(component_id)
        if component.get("type") == "demand" or size is None:
            continue
        tag = component.get("entity")
        key = str(tag) if tag else None
        if key is not None and key not in known:
            if unknown_tags_common:
                key = None
            elif key not in unknown:
                unknown.append(key)
        label = names.get(component_id, component_id)
        carrier = carriers.get(_output_bus(component), "")
        tagged = component.get("subtype")
        subtype = subtype_of.get((key, str(tagged))) if key and tagged else None
        lines = parts.setdefault(key, {})
        lines.setdefault((label, size.unit, subtype), (carrier, []))[1].append((component_id, size))

    def equipment(key: str | None) -> tuple[CellLine, ...]:
        found = (
            _line(label, carrier, unit, items, subtype)
            for (label, unit, subtype), (carrier, items) in parts.get(key, {}).items()
        )
        return tuple(x for x in found if min_total is None or x.total >= min_total)

    cells = [
        Cell(
            key=e.id,
            name=e.name,
            section=e.section,
            building_type=e.building_type,
            units=None if e.sector == str(Sector.TRANSPORT) else e.units,
            equipment=equipment(e.id),
            demand=tuple(
                CellLine(
                    label=f"Consumo {CARRIER_NAMES.get(carrier, carrier)}",
                    carrier=carrier,
                    unit="MWh/a",
                    existing=value,
                    total=value,
                    maximum=None,
                    components=(),
                )
                for carrier, value in e.annual_mwh.items()
            ),
            networks=networks.get(e.id, ()),
            subtypes=e.subtypes,
        )
        for e in entities
    ]
    cells += [
        Cell(key, key, UNCLASSIFIED, None, None, equipment(key), (), networks.get(key, ()))
        for key in unknown
    ]
    order = (*SECTORS, UNCLASSIFIED)
    cells.sort(key=lambda c: order.index(c.section))  # stable: input order within a section
    common = Cell(
        COMMON,
        SECTOR_LABELS[COMMON],
        COMMON,
        None,
        None,
        equipment(None),
        (),
        networks.get(COMMON, ()),
    )
    return [*cells, common]


def sections(cells: Sequence[Cell]) -> list[tuple[str, str, list[Cell]]]:
    """(key, label, cells) by section; empty sections are left out, except the common one."""
    out: list[tuple[str, str, list[Cell]]] = []
    for key in (*SECTORS, UNCLASSIFIED, COMMON):
        group = [c for c in cells if c.section == key]
        if group or key == COMMON:
            out.append((key, SECTOR_LABELS[key], group))
    return out


def design_sizes(components: Sequence[Mapping[str, Any]]) -> dict[str, Sizing]:
    """Sizes of the components as designed; the ones that do not validate are left out.

    Technologies: what exists now, and the largest total if it may invest. Grids and
    supplies: their connection limit (0 if unlimited). Demands have no size.
    """
    out: dict[str, Sizing] = {}
    for raw in components:
        try:
            c = _COMPONENT.validate_python(dict(raw), context=STRICT)
        except PydanticValidationError:
            continue
        if isinstance(c, GridImport | GridExport | Commodity):
            if c.max_power is None:
                continue  # no connection limit: nothing to show as a size
            limit = c.max_power
            out[c.id] = Sizing(limit, limit, None, "MW")
        elif isinstance(c, Storage):
            energy = c.capacity
            maximum = energy.upper_bound if energy.invest else None
            out[c.id] = Sizing(energy.existing_energy, energy.existing_energy, maximum, "MWh")
        elif not isinstance(c, Demand):
            power = c.capacity
            maximum = power.upper_bound if power.invest else None
            out[c.id] = Sizing(power.existing, power.existing, maximum, "MW")
    return out


# --- editing by cell ---------------------------------------------------------------------------

#: Vector of the bus of each storage preset.
STORAGE_CARRIER: dict[str, str] = {"battery": "electricity", "heat_storage": "heat_lt"}
#: Preset of the roof PV (its limit comes from the roof area, P-ROOF).
ROOF_PV_PRESET = "pv"


def _preset_kind(preset: str) -> str:
    spec = defaults.BLOCK_PRESETS.get(preset)
    if spec is None or "component" not in spec:
        raise dg.DiagramError(f"unknown component preset '{preset}'")
    return str(spec["component"]["type"])


def cell_buses(diagram: dg.Diagram, spec: ConsumptionSpec, entity_id: str) -> dict[str, list[str]]:
    """Vector -> buses (or groups) the demands of an entity are connected to, without repeats.

    Read on the flattened spec (:func:`flatten`): an entity with subtypes has one heat demand,
    and so one heat bus, per subtype."""
    entity = flatten(spec).entity(entity_id)
    out: dict[str, list[str]] = {}
    if entity is None:
        return out
    buses = diagram.buses()
    for consumption in entity.consumptions:
        block_id = demand_id(entity, consumption)
        if not diagram.has(block_id):
            continue
        bus = diagram.block(block_id).data.get("bus")
        if isinstance(bus, str) and bus in buses:
            found = out.setdefault(buses[bus], [])
            if bus not in found:
                found.append(bus)
    return out


#: Component types whose main output is heat: born with the subtype's peak as maximum.
HEAT_PRODUCERS: frozenset[str] = frozenset({"heat_pump", "boiler", "electric_heater"})
_HEAT = str(Carrier.HEAT_LT)


def _subtype(
    spec: ConsumptionSpec, entity_id: str | None, subtype_id: str
) -> tuple[Entity, Subtype]:
    if entity_id is None:
        raise dg.DiagramError(f"subtype '{subtype_id}' needs a cell")
    try:
        return sub.find_subtype(spec, entity_id, subtype_id)
    except ValueError as exc:
        raise dg.DiagramError(str(exc)) from exc


def _subtype_buses(diagram: dg.Diagram, entity: Entity, subtype: Subtype) -> list[str]:
    """Buses of a subtype as the diagram has them (merged ones: their group): heat, fuel."""
    out: list[str] = []
    for bus in (sub.heat_bus_id(entity, subtype), subtype.fuel_bus):
        target = None if bus is None else sub.resolve_bus(diagram, bus)
        if target is not None and target not in out:
            out.append(target)
    return out


def port_options(
    diagram: dg.Diagram,
    spec: ConsumptionSpec,
    entity_id: str | None,
    preset: str,
    *,
    subtype_id: str | None = None,
) -> dict[str, list[str]]:
    """Buses each port of a new block of ``preset`` may take, first the ones of the cell.

    A port whose vector the cell has no bus for (the fuel of a boiler) offers every bus of
    that vector in the diagram; so does a block without cell. With ``subtype_id`` (a subtype
    of the entity; ``spec`` as stored, with its subtypes) the buses of that subtype (its heat
    bus, its fuel bus) come first.
    """
    kind = _preset_kind(preset)
    in_cell = {} if entity_id is None else cell_buses(diagram, spec, entity_id)
    all_buses = diagram.buses()
    out: dict[str, list[str]] = {}
    for port in dg.PORTS.get(kind, ("bus",)):
        carrier = (
            STORAGE_CARRIER.get(preset)
            if kind == dg.STORAGE_TYPE
            else dg.EXPECTED_CARRIER.get((kind, port))
        )
        every = [
            b.id for b in diagram.column("bus") if carrier is None or all_buses[b.id] == carrier
        ]
        out[port] = (in_cell.get(carrier, []) if carrier else []) or every
    if subtype_id is not None:
        first = _subtype_buses(diagram, *_subtype(spec, entity_id, subtype_id))
        for port, options in out.items():
            front = [b for b in first if b in options]
            out[port] = front + [b for b in options if b not in front]
    return out


def add_to_cell(
    diagram: dg.Diagram,
    spec: ConsumptionSpec,
    entity_id: str | None,
    preset: str,
    ports: Mapping[str, str],
    *,
    subtype_id: str | None = None,
    profiles: pd.DataFrame | None = None,
) -> tuple[dg.Diagram, str]:
    """New block of ``preset`` in a cell (``None`` = common), connected to the given buses.

    A port without bus leaves the block as a draft. The roof PV takes its limit from the
    roof area of the entity (P-ROOF).

    With ``subtype_id`` (a subtype of the entity; ``spec`` as stored, with its subtypes) the
    block is also tagged with ``subtype``, a heat port without bus goes to the subtype's heat
    bus (or the group it was merged into) and a heat producer (:data:`HEAT_PRODUCERS`) may
    invest up to the subtype's heat peak: its maximum is born equal to
    ``subtypes.peak_heat_mw`` over ``profiles`` (spec decision 7; editable afterwards; the
    preset's maximum is replaced; nothing set with a zero peak or without ``profiles``). The
    preset's ``existing`` capacity is dropped: equipment added to a subtype is new
    (investable); the subtype's existing heating is its managed boiler. An unknown subtype
    raises ``DiagramError``.
    """
    kind = _preset_kind(preset)
    chosen = None if subtype_id is None else _subtype(spec, entity_id, subtype_id)
    new, block_id = dg.add_block(diagram, preset)
    block = new.block(block_id)
    entity = None if entity_id is None else spec.entity(entity_id)
    if entity is not None:  # a tag pointing to no entity would leave the block orphaned
        block.data["entity"] = entity_id
        if preset == ROOF_PV_PRESET and entity.roof_area_m2:
            limit = round(roof_pv_limit_mw(entity.roof_area_m2), 6)
            block.data["capacity"] = {"invest": True, "max": f"{limit} MW"}
    if chosen is not None:
        given = {port for port, bus in ports.items() if bus}
        _born_in_subtype(
            new, block, spec=spec, preset=preset, chosen=chosen, profiles=profiles, given=given
        )
    for port, bus in ports.items():
        if not bus:
            continue
        into = port == "input" or kind in dg.LOAD_TYPES or kind == dg.STORAGE_TYPE
        new = dg.connect(new, bus, block_id) if into else dg.connect(new, block_id, bus)
    return new, block_id


def _born_in_subtype(
    diagram: dg.Diagram,
    block: dg.Block,
    *,
    spec: ConsumptionSpec,
    preset: str,
    chosen: tuple[Entity, Subtype],
    profiles: pd.DataFrame | None,
    given: Collection[str],
) -> None:
    """Tag, default heat port (unless ``given``) and default maximum of a block added to a
    subtype."""
    kind = block.kind
    entity, subtype = chosen
    block.data["subtype"] = subtype.id
    carriers = {
        port: STORAGE_CARRIER.get(preset)
        if kind == dg.STORAGE_TYPE
        else dg.EXPECTED_CARRIER.get((kind, port))
        for port in dg.PORTS.get(kind, ())
    }
    for port, carrier in carriers.items():
        if carrier == _HEAT and port not in given and not block.data.get(port):
            sub.connect_port(diagram, block.data, port, sub.heat_bus_id(entity, subtype))
    capacity = dict(block.data.get("capacity") or {})
    if "existing" in capacity:
        # no phantom existing capacity: new equipment of a subtype is investable only
        capacity.pop("existing")
        capacity["invest"] = True
        block.data["capacity"] = capacity
    if kind not in HEAT_PRODUCERS or profiles is None:
        return
    peak = sub.peak_heat_mw(spec, profiles, entity.id, subtype.id)
    if peak > 0:  # spec decision 7: the maximum is born equal to the peak
        block.data["capacity"] = {**capacity, "invest": True, "max": sub.mw_text(peak)}


def move_to_subtype(
    diagram: dg.Diagram, spec: ConsumptionSpec, block_id: str, subtype_id: str
) -> dg.Diagram:
    """Connect the heat ports of the tagged block ``block_id`` to the heat bus of its
    building subtype ``subtype_id`` (or the group it was merged into), as
    :func:`add_to_cell` does for a new block; its other ports keep their buses.

    A heat port is one whose expected vector is ``heat_lt`` (for a storage, the vector of the
    bus it is on). Used when the subtype of existing equipment changes in Diseño. ``spec`` as
    stored, with its subtypes; an unknown subtype raises ``DiagramError``.
    """
    new = diagram.copy()
    block = new.block(block_id)
    entity, subtype = _subtype(spec, block.data.get("entity"), subtype_id)
    buses = new.buses()
    target = sub.heat_bus_id(entity, subtype)
    for port in dg.PORTS.get(block.kind, ()):
        if block.kind == dg.STORAGE_TYPE:
            carrier = buses.get(str(block.data.get(port)))
        else:
            carrier = dg.EXPECTED_CARRIER.get((block.kind, port))
        if carrier != _HEAT or sub.resolve_bus(new, target) is None:
            continue
        for group in new.groups.values():  # a member remembered for the old bus goes
            links = group.get("links") or {}
            (links.get(block_id) or {}).pop(port, None)
            if block_id in links and not links[block_id]:
                links.pop(block_id)
        sub.connect_port(new, block.data, port, target)
    return new


def connect_heat_network(
    diagram: dg.Diagram, spec: ConsumptionSpec, entity_ids: Sequence[str], label: str
) -> tuple[dg.Diagram, str]:
    """Merge the ``heat_lt`` buses of the cells into one group named ``label``."""
    heat = str(Carrier.HEAT_LT)
    found: list[str] = []
    for entity_id in entity_ids:
        for bus in cell_buses(diagram, spec, entity_id).get(heat, []):
            if bus not in found:
                found.append(bus)
    if len(found) < 2:
        raise dg.DiagramError(
            "una red de calor necesita al menos dos buses de calor distintos: elige "
            "dos o más celdas con consumo de calor, o un tipo con varios subtipos"
        )
    new, group = diagram, found[0]
    for bus in found[1:]:
        new, group = dg.merge_buses(new, bus, group)
    new.labels[group] = label.strip() or "Red de calor"
    return new, group


def cell_networks(diagram: dg.Diagram, spec: ConsumptionSpec) -> dict[str, tuple[str, ...]]:
    """Entity -> labels of the heat groups its demands are in (entities without one left out)."""
    heat = str(Carrier.HEAT_LT)
    out: dict[str, tuple[str, ...]] = {}
    for entity in spec.entities:
        groups = [
            b for b in cell_buses(diagram, spec, entity.id).get(heat, []) if b in diagram.groups
        ]
        if groups:
            out[entity.id] = tuple(diagram.labels.get(g, g) for g in groups)
    return out


# --- owners and links ----------------------------------------------------------------------------


@dataclass(frozen=True)
class CellLink:
    """Energy of one vector between two cells (keys in lexicographic order, no repeats)."""

    source: str
    target: str
    carrier: str


def block_owners(diagram: dg.Diagram, spec: ConsumptionSpec) -> dict[str, str]:
    """Block id -> key of its cell (entity id or :data:`COMMON`).

    A component belongs to the entity it is tagged with (if the spec has it), a managed
    demand to the entity that generates it. A bus (or a vector group) belongs to the only
    entity whose demands touch it; with several, or with none, it is common. A tag naming no
    entity of the spec is common too (as in :func:`build_cells` with ``unknown_tags_common``).
    The demands are those of the flattened spec (one heat demand per subtype).
    """
    spec = flatten(spec)
    entities = {e.id for e in spec.entities}
    owners: dict[str, str] = {}
    demands = {demand_id(e, c): e.id for e in spec.entities for c in e.consumptions}
    touching: dict[str, set[str]] = {}
    for entity in spec.entities:
        for found in cell_buses(diagram, spec, entity.id).values():
            for bus in found:
                touching.setdefault(bus, set()).add(entity.id)
    for block in diagram.blocks:
        if block.is_bus:
            cells = touching.get(block.id, set())
            owners[block.id] = next(iter(cells)) if len(cells) == 1 else COMMON
        elif block.id in demands:
            owners[block.id] = demands[block.id]
        else:
            tag = block.data.get("entity")
            owners[block.id] = tag if isinstance(tag, str) and tag in entities else COMMON
    return owners


def cell_links(diagram: dg.Diagram, owners: Mapping[str, str]) -> list[CellLink]:
    """One link per pair of cells and vector joined by an edge between different owners."""
    buses = diagram.buses()
    found: dict[CellLink, None] = {}
    for edge in diagram.edges():
        a = owners.get(edge.source, COMMON)
        b = owners.get(edge.target, COMMON)
        if a == b:
            continue
        bus = edge.source if edge.source in buses else edge.target
        first, second = sorted((a, b))
        found[CellLink(first, second, buses[bus])] = None
    return list(found)
