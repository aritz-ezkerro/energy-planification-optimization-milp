"""Consumptions of a scenario: entities, their groupings and consumptions (ADR 0008).

The Consumos step collects the demand first and the supply is designed afterwards. Each
consumption has a carrier, an annual energy per unit and a normalised hourly profile (8760
values summing to 1). The hourly demand of the scenario is

    D_t = A · N · p_t / dt      (MW)

with ``A`` the annual energy per unit (MWh/a), ``N`` the number of equal units of the entity
and ``p_t`` the profile, so that sum_t D_t·dt = A·N over a full year. Each consumption becomes
one ``demand`` component of the scenario (its block in the diagram) with ``profile:
ts:<column>``; the column is written into the scenario's time series. A new electricity
consumption without a circuit starts on the common electricity bus (``bus_electricidad``,
v0.3); the other demands of one entity, vector and circuit start on a shared bus
(``bus_<entity>_<carrier>[_<circuit>]``, ADR 0009); buses are merged, if wanted, in Diseño del
sistema. Demands already placed keep their bus (older projects keep one electricity bus per
entity).

A building type may have subtypes (:class:`Subtype`: buildings sharing an existing heating
system); :func:`flatten` splits each heat consumption into one per subtype, so the readers of
the consumptions work on a spec without subtypes.

Ids are never typed: they follow the names (:func:`assign_ids`), and the caller carries a
rename to the diagram, the series and the variability cases with :class:`Renames`.

The file lives in ``scenarios/consumptions/<scenario>.yaml``; profiles are shared by the whole
project in ``timeseries/profiles.parquet``. Pure functions: no Streamlit, no solph, no I/O.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from milp_energy.domain import Carrier
from milp_energy.domain.components import Identifier
from milp_energy.domain.quantities import Area, Energy, Power
from milp_energy.scenarios import diagram as dg

FloatArray = npt.NDArray[np.float64]
SCHEMA_VERSION = 1
CONSUMPTIONS_DIR = "consumptions"
PROFILES_FILE = "profiles.parquet"
#: Values of a profile: one hour of a (non-leap) year each.
PROFILE_LENGTH = 8760
#: Tolerance of sum(profile) = 1.
PROFILE_SUM_TOL = 1e-6
DEMAND_PREFIX = "dem"
BUS_PREFIX = "bus"
_MAX_ID = 64


class Sector(StrEnum):
    """Sector an entity belongs to (v0.3)."""

    DOMESTIC = "domestico"
    SERVICES = "servicios"
    INDUSTRY = "industria"
    TRANSPORT = "transporte"


class BuildingType(StrEnum):
    """Type of the buildings of an entity (not used by transport)."""

    SINGLE_FAMILY = "unifamiliar"
    MULTI_FAMILY = "multifamiliar"
    OFFICE = "oficina"
    EDUCATION = "docencia"
    RESTAURANT = "restaurante"
    CARE_HOME = "residencia"
    RETAIL = "comercio"
    HOTEL = "hotel"
    HEALTH = "salud"
    INDUSTRIAL = "industrial"
    OTHER = "otro"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Consumption(_Model):
    id: Identifier
    name: str = Field(min_length=1)
    carrier: Carrier
    #: Annual energy of ONE unit of the entity (MWh/a); YAML with unit, e.g. ``"100 MWh"``.
    annual: Energy
    #: Name of a profile of the project library (``timeseries/profiles.parquet``).
    profile: str = Field(min_length=1)
    #: Free name of the circuit that supplies it (e.g. «Gas natural»); ``None`` = not set.
    circuit: str | None = Field(default=None, min_length=1)
    #: Demand block id when it must differ from the default: only right after importing the
    #: demands of an old scenario; :func:`assign_ids` drops it (the id then follows the name).
    block: Identifier | None = None


class Subtype(_Model):
    """Part of the buildings of a building type that share an existing heating system.

    Each heat (``heat_lt``) consumption of the entity is split among its subtypes in
    proportion to ``units`` (:func:`flatten`); the other vectors are not split.
    """

    id: Identifier
    name: str = Field(min_length=1)
    #: How many of the entity's buildings belong to this subtype.
    units: int = Field(ge=1)
    #: Catalogue technology (category ``boiler``) of the existing heating system.
    heating: str | None = Field(default=None, min_length=1)
    #: Bus of the fuel the existing heating system burns (a bus fed by a ``commodity``).
    fuel_bus: Identifier | None = None
    #: Existing heating power of ALL the subtype's buildings; ``None`` = automatic.
    existing_power: Power | None = None


class Entity(_Model):
    id: Identifier
    name: str = Field(min_length=1)
    description: str = ""
    #: How many equal units (buildings, dwellings...) the entity stands for.
    units: int = Field(default=1, ge=1)
    sector: Sector | None = None
    building_type: BuildingType | None = None
    #: Roof area of ALL the buildings of the entity (not per building), in m².
    roof_area_m2: Area | None = None
    consumptions: list[Consumption] = Field(default_factory=list)
    #: Building subtypes (optional); their ``units`` add up to ``units``.
    subtypes: list[Subtype] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> Entity:
        ids = [c.id for c in self.consumptions]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"entity '{self.id}': repeated consumption ids {dup}")
        return self

    @model_validator(mode="after")
    def _subtypes(self) -> Entity:
        problems = _subtype_rule_problems(self)
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @model_validator(mode="after")
    def _transport_has_no_buildings(self) -> Entity:
        if self.sector == Sector.TRANSPORT and (
            self.building_type is not None or self.roof_area_m2 is not None
        ):
            raise ValueError(
                f"entity '{self.id}': sector 'transporte' has no buildings; leave "
                "'building_type' and 'roof_area_m2' empty"
            )
        return self


class ConsumptionSpec(_Model):
    schema_version: int = SCHEMA_VERSION
    entities: list[Entity] = Field(default_factory=list)
    #: Profiles of the project library hidden in this scenario (and in its later copies).
    hidden_profiles: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> ConsumptionSpec:
        ids = [e.id for e in self.entities]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"repeated entity ids {dup}")
        return self

    def items(self) -> list[tuple[Entity, Consumption]]:
        return [(e, c) for e in self.entities for c in e.consumptions]

    def entity(self, entity_id: str) -> Entity | None:
        return next((e for e in self.entities if e.id == entity_id), None)


STRICT = {"strict_units": True}


#: Fields of older files dropped when reading (``group``: removed by ADR 0009).
_LEGACY_FIELDS = ("group",)


def _drop_legacy(raw: dict[str, Any]) -> dict[str, Any]:
    out = dict(raw)
    entities = out.get("entities")
    if not isinstance(entities, list):
        return out
    clean: list[Any] = []
    for entity in entities:
        if isinstance(entity, dict) and isinstance(entity.get("consumptions"), list):
            consumptions = [
                {k: v for k, v in c.items() if k not in _LEGACY_FIELDS}
                if isinstance(c, dict)
                else c
                for c in entity["consumptions"]
            ]
            clean.append({**entity, "consumptions": consumptions})
        else:
            clean.append(entity)
    out["entities"] = clean
    return out


def parse_spec(raw: dict[str, Any] | None) -> tuple[ConsumptionSpec | None, list[str]]:
    """Validate a raw consumptions mapping (strict units): (spec, problems).

    Fields that older files may have (``group``) are dropped first.
    """
    try:
        return ConsumptionSpec.model_validate(_drop_legacy(raw or {}), context=STRICT), []
    except ValidationError as exc:
        return None, [
            f"{'.'.join(str(p) for p in e['loc']) or '<raíz>'}: {e['msg']}" for e in exc.errors()
        ]


def dump_spec(spec: ConsumptionSpec) -> dict[str, Any]:
    """Raw mapping with explicit units (re-loadable in strict mode).

    An entity without subtypes is written without the ``subtypes`` key (as before them)."""
    data: dict[str, Any] = spec.model_dump(mode="json", exclude_none=True)
    for entity in data.get("entities", []):
        if not entity.get("subtypes"):
            entity.pop("subtypes", None)
    return data


# --- ids -------------------------------------------------------------------------------------


def slug(text: str, *, fallback: str = "x", limit: int | None = 40) -> str:
    """Identifier-safe free name: ``"Residencial tipo A"`` -> ``residencial_tipo_a``.

    Cut to ``limit`` characters (``None``: not cut)."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    out = re.sub(r"[^A-Za-z0-9]+", "_", ascii_text).strip("_").lower()
    if not out or not out[0].isalpha():
        out = f"{fallback}_{out}" if out else fallback
    return out if limit is None else out[:limit]


def circuit_key(circuit: str | None) -> str | None:
    """Identity of a circuit: names with the same slug («Gas natural», «gas-natural») are the
    same circuit."""
    return None if circuit is None else slug(circuit, fallback="circuito", limit=None)


def _short_id(text: str) -> str:
    """``text`` if it fits in an id; else its start plus a stable hash of all of it, so two
    long ids that share their first characters stay different."""
    if len(text) <= _MAX_ID:
        return text
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return f"{text[: _MAX_ID - 9]}_{digest}"


def unique_slug(text: str, taken: set[str], *, fallback: str = "x") -> str:
    base = slug(text, fallback=fallback)
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}_{n}", n + 1
    return candidate


def demand_id(entity: Entity, consumption: Consumption) -> str:
    """Demand component (and time-series column) of a consumption."""
    if consumption.block:
        return consumption.block
    return f"{DEMAND_PREFIX}_{entity.id}_{consumption.id}"[:_MAX_ID]


#: Bus shared by every electricity consumption without a circuit (v0.3).
COMMON_ELECTRICITY_BUS = "bus_electricidad"
COMMON_ELECTRICITY_LABEL = "Electricidad (red común)"


def own_bus_id(entity: Entity, carrier: str, circuit: str | None = None) -> str:
    """Bus of the demands of one entity, vector and circuit (before any merge in Diseño).

    Circuits are told apart by :func:`circuit_key`; an id longer than 64 characters keeps a
    hash of the whole id (:func:`_short_id`), so two circuits never share a bus by truncation.
    """
    base = f"{BUS_PREFIX}_{entity.id}_{carrier}"
    key = circuit_key(circuit)
    if key is not None:
        base = f"{base}_{key}"
    return _short_id(base)


def default_bus_id(entity: Entity, consumption: Consumption) -> str:
    """Bus a new consumption starts on: the common electricity bus for electricity without a
    circuit, else :func:`own_bus_id` of its entity, vector and circuit."""
    carrier = str(consumption.carrier)
    if carrier == str(Carrier.ELECTRICITY) and consumption.circuit is None:
        return COMMON_ELECTRICITY_BUS
    return own_bus_id(entity, carrier, consumption.circuit)


def legacy_bus_id(entity: Entity, consumption: Consumption) -> str:
    """Bus of a consumption before ADR 0009 (one bus per consumption)."""
    return f"{BUS_PREFIX}_{entity.id}_{consumption.id}"[:_MAX_ID]


#: Spanish name of each vector, for the bus labels of the diagram.
CARRIER_NAMES = {
    "electricity": "electricidad",
    "heat_lt": "calor",
    "cold": "frío",
    "natural_gas": "gas natural",
}


def bus_label(entity: Entity, carrier: str, circuit: str | None = None) -> str:
    """Name shown for :func:`own_bus_id`, e.g. «Unifamiliar · calor · Gas natural»."""
    text = f"{entity.name} · {CARRIER_NAMES.get(carrier, carrier)}"
    return text if circuit is None else f"{text} · {circuit}"


def label(entity: Entity, consumption: Consumption) -> str:
    return f"{entity.name} · {consumption.name}"


# --- building subtypes -----------------------------------------------------------------------


def _is_heat(consumption: Consumption) -> bool:
    return str(consumption.carrier) == str(Carrier.HEAT_LT)


def split_consumption(entity: Entity, consumption: Consumption, subtype: Subtype) -> Consumption:
    """Share of a heat consumption that one subtype takes: same profile, circuit = the
    subtype's name and annual energy per unit of the ENTITY scaled by its share of buildings,
    so that sum over subtypes of annual·N equals the type's annual·N."""
    return consumption.model_copy(
        update={
            "id": _short_id(f"{consumption.id}_{subtype.id}"),
            "name": f"{consumption.name} · {subtype.name}",
            "circuit": subtype.name,
            "annual": consumption.annual * subtype.units / entity.units,
            "block": None,
        }
    )


def flatten(spec: ConsumptionSpec) -> ConsumptionSpec:
    """The spec without subtypes, for every reader of the consumptions.

    Each heat consumption of an entity with subtypes becomes one consumption per subtype
    (:func:`split_consumption`); the other consumptions and the entities without subtypes are
    kept as they are. A spec without subtypes is returned unchanged.
    """
    if not any(e.subtypes for e in spec.entities):
        return spec
    entities: list[Entity] = []
    for e in spec.entities:
        if not e.subtypes:
            entities.append(e)
            continue
        consumptions: list[Consumption] = []
        for c in e.consumptions:
            if _is_heat(c):
                consumptions += [split_consumption(e, c, s) for s in e.subtypes]
            else:
                consumptions.append(c)
        entities.append(e.model_copy(update={"consumptions": consumptions, "subtypes": []}))
    return spec.model_copy(update={"entities": entities})


def _subtype_rule_problems(entity: Entity) -> list[str]:
    """Rules an entity with subtypes must always meet (also enforced when loading)."""
    if not entity.subtypes:
        return []
    problems: list[str] = []
    if entity.sector == Sector.TRANSPORT:
        problems.append(
            f"«{entity.name}»: el sector «transporte» no tiene edificios; quita sus subtipos"
        )
    # Names are told apart as circuits are (circuit_key): «Gas 1» and «Gas-1» would share one
    # heat bus. The slug also covers repeated names and case-only differences.
    first: dict[str | None, str] = {}
    for s in entity.subtypes:
        key = circuit_key(s.name)
        if key not in first:
            first[key] = s.name
            continue
        problems.append(
            f"«{entity.name}»: los subtipos «{first[key]}» y «{s.name}» tienen el mismo nombre "
            "o solo se diferencian en mayúsculas, espacios o signos y compartirían el mismo "
            "bus de calor; da a cada subtipo un nombre distinto"
        )
    total = sum(s.units for s in entity.subtypes)
    if total != entity.units:
        problems.append(
            f"«{entity.name}»: los edificios de los subtipos suman {total} y deben sumar "
            f"{entity.units} (los edificios del tipo); corrige los edificios de los subtipos "
            "o el número de edificios del tipo"
        )
    return problems


def subtype_problems(spec: ConsumptionSpec) -> list[str]:
    """Everything wrong with the subtypes of the spec (accumulated, in Spanish for the UI).

    Besides the rules checked on load (sum of buildings, repeated names, transport), a heat
    consumption of a type with subtypes may not have its own circuit (each subtype fixes it)
    and its split ids must not clash with another consumption of the entity.
    """
    problems: list[str] = []
    for e in spec.entities:
        if not e.subtypes:
            continue
        problems += _subtype_rule_problems(e)
        ids = {c.id: c for c in e.consumptions if not _is_heat(c)}
        for c in e.consumptions:
            if not _is_heat(c):
                continue
            if c.circuit is not None:
                problems.append(
                    f"«{label(e, c)}»: quita el circuito «{c.circuit}» del consumo; con "
                    "subtipos el circuito de cada consumo de calor lo fija el subtipo"
                )
            for s in e.subtypes:
                split = split_consumption(e, c, s)
                other = ids.get(split.id)
                if other is not None:
                    problems.append(
                        f"«{label(e, split)}» repite el id «{split.id}» de «{label(e, other)}»; "
                        "cambia el nombre del consumo o del subtipo"
                    )
                ids[split.id] = split
    return problems


# --- ids that follow the names -----------------------------------------------------------------


@dataclass
class Renames:
    """What :func:`assign_ids` renamed, for the files that refer to the old ids."""

    #: Old demand block id -> new one (only the ones that changed).
    demands: dict[str, str] = field(default_factory=dict)
    #: Old bus id -> new one; several old buses may map to one new bus (they are merged).
    buses: dict[str, str] = field(default_factory=dict)
    #: Old entity id -> new one (variability keys ``entity:<id>``).
    entities: dict[str, str] = field(default_factory=dict)
    #: (old entity id, old consumption id) -> (new entity id, new consumption id).
    consumptions: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    #: (old entity id, old subtype id) -> (new entity id, new subtype id).
    subtypes: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    #: New demand ids whose vector or circuit changed: :func:`sync_diagram` places them again.
    #: Not a rename (``bool`` ignores it).
    moved: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(
            self.demands or self.buses or self.entities or self.consumptions or self.subtypes
        )


def assign_ids(
    spec: ConsumptionSpec, previous: ConsumptionSpec | None = None
) -> tuple[ConsumptionSpec, Renames]:
    """Ids from the names: entity ids unique in the spec, consumption ids unique in the entity.

    An entity or consumption of ``spec`` is the same one as in ``previous`` when it carries
    its old id (the UI keeps it, hidden, while the name is edited); without ``previous`` the
    ids of ``spec`` itself are the old ones. The renames cover the demand block, the bus of
    its entity, vector and circuit and the bus of the scheme before ADR 0009 (one per
    consumption), so older projects move to the new buses on the next save (keeping one
    electricity bus per entity). A consumption whose vector or circuit changed renames no bus
    (two circuits must never end on one bus): it goes to ``Renames.moved`` instead.

    Subtype ids follow their names too (unique in the entity, same carrying of the old id);
    for the heat consumptions split among subtypes (:func:`flatten`) the renames also cover
    the split demand and the bus of the subtype's circuit.

    ``spec`` must already be valid (built with :func:`parse_spec` and free of
    :func:`spec_problems`): the output ``ConsumptionSpec`` re-runs the ``Entity`` validators, so
    an entity that breaks the subtype rules (sum of buildings, names) raises here.
    """
    source = previous or spec
    old_items = {(e.id, c.id): (e, c) for e, c in source.items()}
    old_subtypes = {(e.id, s.id): s for e in source.entities for s in e.subtypes}
    renames = Renames()
    entities: list[Entity] = []
    taken_entities: set[str] = set()
    for e in spec.entities:
        new_eid = unique_slug(e.name, taken_entities, fallback="entidad")
        taken_entities.add(new_eid)
        taken: set[str] = set()
        consumptions: list[Consumption] = []
        for c in e.consumptions:
            new_cid = unique_slug(c.name, taken, fallback="consumo")
            taken.add(new_cid)
            consumptions.append(c.model_copy(update={"id": new_cid, "block": None}))
        taken_subtypes: set[str] = set()
        subtypes: list[Subtype] = []
        for s in e.subtypes:
            new_sid = unique_slug(s.name, taken_subtypes, fallback="subtipo")
            taken_subtypes.add(new_sid)
            subtypes.append(s.model_copy(update={"id": new_sid}))
        new_entity = e.model_copy(
            update={"id": new_eid, "consumptions": consumptions, "subtypes": subtypes}
        )
        entities.append(new_entity)
        if e.id != new_eid:
            renames.entities[e.id] = new_eid
        _rename_subtypes(renames, e, new_entity, old_items, old_subtypes)
        for c, new_c in zip(e.consumptions, consumptions, strict=True):
            old_e, old_c = old_items.get((e.id, c.id), (e, c))
            if (old_e.id, old_c.id) != (new_eid, new_c.id):
                renames.consumptions[(old_e.id, old_c.id)] = (new_eid, new_c.id)
            old_block, new_block = demand_id(old_e, old_c), demand_id(new_entity, new_c)
            if old_block != new_block:
                renames.demands[old_block] = new_block
            if old_c.carrier != new_c.carrier or circuit_key(old_c.circuit) != circuit_key(
                new_c.circuit
            ):
                renames.moved.add(new_block)  # sync_diagram places its demand again
                continue
            carrier = str(new_c.carrier)
            new_bus = own_bus_id(new_entity, carrier, new_c.circuit)
            old_buses = (own_bus_id(old_e, carrier, old_c.circuit), legacy_bus_id(old_e, old_c))
            for old_bus in old_buses:
                if old_bus != new_bus:
                    renames.buses.setdefault(old_bus, new_bus)
    out = ConsumptionSpec(
        schema_version=spec.schema_version,
        entities=entities,
        hidden_profiles=list(spec.hidden_profiles),
    )
    return out, renames


def _rename_subtypes(
    renames: Renames,
    entity: Entity,
    new_entity: Entity,
    old_items: dict[tuple[str, str], tuple[Entity, Consumption]],
    old_subtypes: dict[tuple[str, str], Subtype],
) -> None:
    """Renames of the subtypes of ``entity`` and of what they generate: the split heat
    demands and the bus of each subtype's circuit (:func:`assign_ids`)."""
    for s, new_s in zip(entity.subtypes, new_entity.subtypes, strict=True):
        old_s = old_subtypes.get((entity.id, s.id), s)
        if (entity.id, old_s.id) != (new_entity.id, new_s.id):
            renames.subtypes[(entity.id, old_s.id)] = (new_entity.id, new_s.id)
        heat = str(Carrier.HEAT_LT)
        for c, new_c in zip(entity.consumptions, new_entity.consumptions, strict=True):
            old_e, old_c = old_items.get((entity.id, c.id), (entity, c))
            if not (_is_heat(old_c) and _is_heat(new_c)):
                continue  # a consumption whose vector changed is placed again (moved)
            old_block = demand_id(old_e, split_consumption(old_e, old_c, old_s))
            new_block = demand_id(new_entity, split_consumption(new_entity, new_c, new_s))
            if old_block != new_block:
                renames.demands[old_block] = new_block
            old_bus = own_bus_id(old_e, heat, old_s.name)
            new_bus = own_bus_id(new_entity, heat, new_s.name)
            if old_bus != new_bus:
                renames.buses.setdefault(old_bus, new_bus)


# --- profiles and series ---------------------------------------------------------------------


def profile_problems(values: Any, *, name: str = "perfil") -> list[str]:
    """Checks of a normalised profile: length 8760, finite, >= 0, sum 1."""
    arr = np.asarray(values, dtype=np.float64)
    problems = []
    if arr.ndim != 1 or len(arr) != PROFILE_LENGTH:
        problems.append(f"{name}: tiene {arr.size} valores; se esperan {PROFILE_LENGTH} (un año)")
        return problems
    if not np.isfinite(arr).all():
        problems.append(f"{name}: tiene huecos o valores no numéricos")
        return problems
    if (arr < 0).any():
        problems.append(f"{name}: tiene {int((arr < 0).sum())} valores negativos")
    total = float(arr.sum())
    if abs(total - 1.0) > PROFILE_SUM_TOL:
        problems.append(
            f"{name}: suma {total:.6g} y debe sumar 1 (normalízalo dividiendo por la suma)"
        )
    return problems


def normalise(values: Any) -> FloatArray:
    """``values / sum(values)``; ValueError (Spanish message) if it cannot be normalised.

    Negative values are kept: :func:`profile_problems` reports them afterwards."""
    arr = np.asarray(values, dtype=np.float64)
    if not np.isfinite(arr).all():
        raise ValueError("tiene huecos o valores no numéricos")
    total = float(arr.sum())
    if total <= 0:
        raise ValueError("suma cero o negativo: no se puede normalizar")
    out: FloatArray = arr / total
    return out


def spec_problems(spec: ConsumptionSpec, profiles: pd.DataFrame | None) -> list[str]:
    """Everything that blocks the Consumos step (accumulated, in Spanish for the UI)."""
    problems: list[str] = []
    if not spec.entities:
        problems.append("añade al menos una entidad")
    problems += subtype_problems(spec)
    columns = set(profiles.columns) if profiles is not None else set()
    seen: dict[str, str] = {}
    for e in spec.entities:
        if not e.consumptions:
            problems.append(f"«{e.name}»: añade al menos un consumo")
        for c in e.consumptions:
            block = demand_id(e, c)
            if block in seen:
                problems.append(f"«{label(e, c)}» repite el id de demanda de «{seen[block]}»")
            seen[block] = label(e, c)
            if c.profile not in columns:
                problems.append(f"«{label(e, c)}»: el perfil «{c.profile}» no existe")
            elif profiles is not None:
                problems += profile_problems(profiles[c.profile], name=f"perfil «{c.profile}»")
    problems += _split_demand_problems(spec)
    return sorted(set(problems), key=problems.index)


def _split_demand_problems(spec: ConsumptionSpec) -> list[str]:
    """Demand ids of the flattened spec (:func:`flatten`) repeated because of a split.

    :func:`demand_id` cuts at 64 characters, so long names can give two subtypes (or a
    subtype and another consumption) one demand id; the raw ids are checked by
    :func:`spec_problems` itself."""
    problems: list[str] = []
    # demand id -> (text naming it, whether it comes from a split)
    seen: dict[str, tuple[str, bool]] = {}
    for e in spec.entities:
        for c in e.consumptions:
            if e.subtypes and _is_heat(c):
                parts = [
                    (split_consumption(e, c, s), f"«{label(e, c)}» del subtipo «{s.name}»", True)
                    for s in e.subtypes
                ]
            else:
                parts = [(c, f"«{label(e, c)}»", False)]
            for part, text, split in parts:
                block = demand_id(e, part)
                other = seen.get(block)
                if other is not None and (split or other[1]):
                    problems.append(
                        f"{text} y {other[0]} tendrían el mismo id de demanda «{block}» "
                        "(los ids se cortan a 64 caracteres); acorta el nombre del tipo, "
                        "del consumo o de los subtipos"
                    )
                seen.setdefault(block, (text, split))
    return problems


def demand_series(
    spec: ConsumptionSpec, profiles: pd.DataFrame, *, periods: int, dt_h: float
) -> pd.DataFrame:
    """Hourly demand (MW) of every consumption: D_t = A·N·p_t / dt, first ``periods`` steps.

    The spec must be free of :func:`spec_problems`.
    """
    data: dict[str, FloatArray] = {}
    for e, c in spec.items():
        profile = profiles[c.profile].to_numpy(dtype=np.float64)[:periods]
        data[demand_id(e, c)] = c.annual * e.units * profile / dt_h
    return pd.DataFrame(data, index=pd.RangeIndex(periods))


def annual_energy(spec: ConsumptionSpec) -> pd.DataFrame:
    """One row per consumption with its annual energy (per unit and total) in MWh/a."""
    rows = [
        {
            "entity": e.name,
            "entity_id": e.id,
            "sector": None if e.sector is None else str(e.sector),
            "building_type": None if e.building_type is None else str(e.building_type),
            "circuit": c.circuit,
            "units": e.units,
            "consumption": c.name,
            "carrier": str(c.carrier),
            "annual_per_unit_MWh": c.annual,
            "annual_total_MWh": c.annual * e.units,
            "demand_id": demand_id(e, c),
        }
        for e, c in spec.items()
    ]
    return pd.DataFrame(rows)


# --- diagram sync ----------------------------------------------------------------------------


def sync_diagram(
    diagram: dg.Diagram, spec: ConsumptionSpec, *, moved: Collection[str] = ()
) -> dg.Diagram:
    """Make the demand blocks of the diagram match the consumptions.

    ``diagram.managed`` are the demand ids this function created before (layout file).
    An existing demand keeps its bus (it may be a group) unless that bus is gone, carries
    another vector or the demand is in ``moved`` (its vector or circuit changed,
    ``Renames.moved``) or in ``diagram.pending_moves`` (moved by an earlier, incomplete save;
    cleared here). A new or moved demand goes (1) to the bus of another placed demand of
    the same entity, vector and circuit that is not in ``moved``, else (2) to
    :func:`default_bus_id` (the common electricity bus for electricity without a circuit), or
    to the vector group that bus was merged into. Removed consumptions lose their demand
    block, and buses left with nothing connected that were generated here are removed.
    Generated buses get their name (``diagram.labels``).
    """
    new = diagram.copy()
    wanted = {demand_id(e, c): (e, c) for e, c in spec.items()}
    moved_ids = set(moved) | set(diagram.pending_moves)
    new.pending_moves = []
    previous_buses = {str(new.block(b).data.get("bus")) for b in diagram.managed if new.has(b)}
    for block_id in diagram.managed:
        if block_id not in wanted and new.has(block_id):
            new = dg.delete_block(new, block_id)
    _set_bus_labels(new, spec)
    for block_id in moved_ids:
        for group in new.groups.values():
            (group.get("links") or {}).pop(block_id, None)
    for block_id, (e, c) in wanted.items():
        carrier = str(c.carrier)
        data = {
            "id": block_id,
            "type": "demand",
            "description": label(e, c),
            "profile": f"ts:{block_id}",
        }
        buses = new.buses()
        if new.has(block_id):
            block = new.block(block_id)
            bus = block.data.get("bus")
            if block_id not in moved_ids and isinstance(bus, str) and buses.get(bus) == carrier:
                data["bus"] = bus
            block.data = {**{k: v for k, v in block.data.items() if k != "bus"}, **data}
        else:
            new.blocks.append(dg.Block(block_id, "demand", data))
            block = new.blocks[-1]
        if "bus" not in block.data:
            sibling = _placed_sibling(new, wanted, block_id, moved_ids)
            if sibling is not None:
                block.data["bus"] = _join(new, block_id, sibling)
            else:
                block.data["bus"] = _bus_for(new, block_id, default_bus_id(e, c), carrier)
    for bus in sorted(previous_buses):
        _drop_unused_bus(new, bus)
    new.managed = list(wanted)
    new.labels = {k: v for k, v in new.labels.items() if _bus_exists(new, k)}
    return new


def remove_demands(diagram: dg.Diagram, demand_ids: Collection[str]) -> dg.Diagram:
    """Delete the demand blocks of removed entities and the buses generated for them that are
    left with nothing connected (before a rename can give their ids to other blocks)."""
    buses = {str(diagram.block(i).data.get("bus")) for i in demand_ids if diagram.has(i)}
    new = dg.remove_blocks(diagram, demand_ids)
    for bus in sorted(buses):
        _drop_unused_bus(new, bus)
    return new


def _bus_exists(diagram: dg.Diagram, bus_id: str) -> bool:
    return diagram.has(bus_id) or any(
        bus_id in dg.group_members(diagram, g) for g in diagram.groups
    )


def _set_bus_labels(diagram: dg.Diagram, spec: ConsumptionSpec) -> None:
    """:func:`bus_label` of each own (vector, circuit) bus, and the common electricity one.

    Circuit names with the same :func:`circuit_key` share a bus: the first name in
    consumption order gives its label."""
    for e in spec.entities:
        done: set[str] = set()
        for c in e.consumptions:
            carrier = str(c.carrier)
            bus = own_bus_id(e, carrier, c.circuit)
            if bus not in done:
                done.add(bus)
                diagram.labels[bus] = bus_label(e, carrier, c.circuit)
            if carrier == str(Carrier.ELECTRICITY) and c.circuit is None:
                diagram.labels[COMMON_ELECTRICITY_BUS] = COMMON_ELECTRICITY_LABEL


def _placed_sibling(
    diagram: dg.Diagram,
    wanted: dict[str, tuple[Entity, Consumption]],
    block_id: str,
    moved: set[str],
) -> str | None:
    """Another demand of the same entity, vector and circuit, not moved, already on a bus of
    that vector."""
    e, c = wanted[block_id]
    key = (e.id, str(c.carrier), circuit_key(c.circuit))
    buses = diagram.buses()
    for other, (oe, oc) in wanted.items():
        if other == block_id or other in moved:
            continue
        if (oe.id, str(oc.carrier), circuit_key(oc.circuit)) != key:
            continue
        if not diagram.has(other):
            continue
        bus = diagram.block(other).data.get("bus")
        if isinstance(bus, str) and buses.get(bus) == key[1]:
            return other
    return None


def _join(diagram: dg.Diagram, demand: str, sibling: str) -> str:
    """Connect ``demand`` where ``sibling`` is; inside a group it inherits the sibling's
    original bus (what :func:`milp_energy.scenarios.diagram.split_group` restores)."""
    bus = str(diagram.block(sibling).data["bus"])
    group = diagram.groups.get(bus)
    if group is not None:
        link = (group.get("links") or {}).get(sibling)
        if link and "bus" in link:
            group.setdefault("links", {})[demand] = {"bus": link["bus"]}
    return bus


def _bus_for(diagram: dg.Diagram, demand: str, bus_id: str, carrier: str) -> str:
    """Where a demand of ``bus_id`` connects: that bus, the group it was merged into, or a new
    bus (created here)."""
    if diagram.has(bus_id) and diagram.buses().get(bus_id) == carrier:
        return bus_id
    for group_id, group in diagram.groups.items():
        if bus_id in dg.group_members(diagram, group_id):
            group.setdefault("links", {})[demand] = {"bus": bus_id}
            return group_id
    if diagram.has(bus_id):  # a bus of this id with another vector: give it the right one
        diagram.block(bus_id).data["carrier"] = carrier
        return bus_id
    diagram.blocks.append(dg.Block(bus_id, dg.BUS_KIND, {"id": bus_id, "carrier": carrier}))
    return bus_id


def _drop_unused_bus(diagram: dg.Diagram, bus: Any) -> None:
    """Remove a generated bus (``bus_…``) that nothing is connected to any more."""
    if not isinstance(bus, str) or not bus.startswith(f"{BUS_PREFIX}_"):
        return
    if not diagram.has(bus) or dg.is_group(diagram, bus):
        return
    if any(bus in (e.source, e.target) for e in diagram.edges()):
        return
    diagram.blocks = [b for b in diagram.blocks if b.id != bus]
    for ids in diagram.order.values():
        if bus in ids:
            ids.remove(bus)


# --- import from an existing scenario --------------------------------------------------------


IMPORTED_ENTITY = "importado"


def import_from_scenario(
    raw: dict[str, Any], series: pd.DataFrame | None, *, dt_h: float = 1.0
) -> tuple[ConsumptionSpec, dict[str, FloatArray]]:
    """Consumptions equivalent to the ``demand`` components of a scenario made before ADR 0008.

    One entity («Consumos del escenario») with one consumption per demand: the annual energy
    is sum_t D_t·dt and the profile D_t·dt / annual, so the regenerated series is the same.
    Demands keep their ids (``block``). Returns (spec, new profiles by name).
    """
    buses = {str(b.get("id")): str(b.get("carrier")) for b in raw.get("buses") or []}
    consumptions: list[Consumption] = []
    profiles: dict[str, FloatArray] = {}
    for comp in raw.get("components") or []:
        if not isinstance(comp, dict) or comp.get("type") != "demand":
            continue
        cid = str(comp.get("id"))
        values = _demand_values(comp.get("profile"), series)
        if values is None or len(values) != PROFILE_LENGTH or values.sum() <= 0:
            continue
        annual = float(values.sum() * dt_h)
        name = f"perfil_{cid}"
        profiles[name] = values * dt_h / annual
        carrier = buses.get(str(comp.get("bus")), str(Carrier.ELECTRICITY))
        consumptions.append(
            Consumption(
                id=slug(cid, fallback="c"),
                name=str(comp.get("description") or cid),
                carrier=Carrier(carrier),
                annual=annual,
                profile=name,
                block=cid,
            )
        )
    entity = Entity(
        id=IMPORTED_ENTITY,
        name="Consumos del escenario",
        description="Importados de las demandas del escenario",
        consumptions=consumptions,
    )
    return ConsumptionSpec(entities=[entity] if consumptions else []), profiles


def _demand_values(profile: Any, series: pd.DataFrame | None) -> FloatArray | None:
    if isinstance(profile, str) and profile.startswith("ts:"):
        column = profile[3:]
        if series is None or column not in series.columns:
            return None
        values: FloatArray = series[column].to_numpy(dtype=np.float64)
        return values
    return None
