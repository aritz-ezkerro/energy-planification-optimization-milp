"""Consumptions of a scenario: entities, their groupings and consumptions (ADR 0008).

The Consumos step collects the demand first and the supply is designed afterwards. Each
consumption has a carrier, an annual energy per unit and a normalised hourly profile (8760
values summing to 1). The hourly demand of the scenario is

    D_t = A · N · p_t / dt      (MW)

with ``A`` the annual energy per unit (MWh/a), ``N`` the number of equal units of the entity
and ``p_t`` the profile, so that sum_t D_t·dt = A·N over a full year. Each consumption becomes
one ``demand`` component of the scenario (its block in the diagram) with ``profile:
ts:<column>``; the column is written into the scenario's time series.

The file lives in ``scenarios/consumptions/<scenario>.yaml``; profiles are shared by the whole
project in ``timeseries/profiles.parquet``. Pure functions: no Streamlit, no solph, no I/O.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from milp_energy.domain import Carrier
from milp_energy.domain.components import Identifier
from milp_energy.domain.quantities import Energy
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


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Consumption(_Model):
    id: Identifier
    name: str = Field(min_length=1)
    #: Free grouping inside the entity (e.g. ``consumo_residencial``); empty = no group.
    group: str = ""
    carrier: Carrier
    #: Annual energy of ONE unit of the entity (MWh/a); YAML with unit, e.g. ``"100 MWh"``.
    annual: Energy
    #: Name of a profile of the project library (``timeseries/profiles.parquet``).
    profile: str = Field(min_length=1)
    #: Demand block id when it must differ from the default (consumptions imported from a
    #: scenario keep the id of their demand component).
    block: Identifier | None = None


class Entity(_Model):
    id: Identifier
    name: str = Field(min_length=1)
    description: str = ""
    #: How many equal units (buildings, dwellings...) the entity stands for.
    units: int = Field(default=1, ge=1)
    consumptions: list[Consumption] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> Entity:
        ids = [c.id for c in self.consumptions]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"entity '{self.id}': repeated consumption ids {dup}")
        return self


class ConsumptionSpec(_Model):
    schema_version: int = SCHEMA_VERSION
    entities: list[Entity] = Field(default_factory=list)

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


def parse_spec(raw: dict[str, Any] | None) -> tuple[ConsumptionSpec | None, list[str]]:
    """Validate a raw consumptions mapping (strict units): (spec, problems)."""
    try:
        return ConsumptionSpec.model_validate(raw or {}, context=STRICT), []
    except ValidationError as exc:
        return None, [
            f"{'.'.join(str(p) for p in e['loc']) or '<raíz>'}: {e['msg']}" for e in exc.errors()
        ]


def dump_spec(spec: ConsumptionSpec) -> dict[str, Any]:
    """Raw mapping with explicit units (re-loadable in strict mode)."""
    data: dict[str, Any] = spec.model_dump(mode="json", exclude_none=True)
    return data


# --- ids -------------------------------------------------------------------------------------


def slug(text: str, *, fallback: str = "x") -> str:
    """Identifier-safe free name: ``"Residencial tipo A"`` -> ``residencial_tipo_a``."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    out = re.sub(r"[^A-Za-z0-9]+", "_", ascii_text).strip("_").lower()
    if not out or not out[0].isalpha():
        out = f"{fallback}_{out}" if out else fallback
    return out[:40]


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


def own_bus_id(entity: Entity, consumption: Consumption) -> str:
    """Bus a new consumption gets before any vector group is made."""
    return f"{BUS_PREFIX}_{entity.id}_{consumption.id}"[:_MAX_ID]


def label(entity: Entity, consumption: Consumption) -> str:
    return f"{entity.name} · {consumption.name}"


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
    return sorted(set(problems), key=problems.index)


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
            "units": e.units,
            "group": c.group,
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


def sync_diagram(diagram: dg.Diagram, spec: ConsumptionSpec) -> dg.Diagram:
    """Make the demand blocks of the diagram match the consumptions.

    ``diagram.managed`` are the demand ids this function created before (layout file).
    A new consumption gets a demand block on its own bus; an existing one keeps its bus (it
    may be a vector group) unless that bus is gone or carries another vector. Removed
    consumptions lose their demand block, and their own bus if nothing else uses it.
    """
    new = diagram.copy()
    wanted = {demand_id(e, c): (e, c) for e, c in spec.items()}
    for block_id in diagram.managed:
        if block_id not in wanted and new.has(block_id):
            bus = new.block(block_id).data.get("bus")
            new = dg.delete_block(new, block_id)
            _drop_unused_bus(new, bus)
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
            if isinstance(bus, str) and buses.get(bus) == carrier:
                data["bus"] = bus
            block.data = {**{k: v for k, v in block.data.items() if k != "bus"}, **data}
        else:
            new.blocks.append(dg.Block(block_id, "demand", data))
            block = new.blocks[-1]
        if "bus" not in block.data:
            bus_id = own_bus_id(e, c)
            if not new.has(bus_id):
                new.blocks.append(dg.Block(bus_id, dg.BUS_KIND, {"id": bus_id, "carrier": carrier}))
            elif buses.get(bus_id) != carrier:
                new.block(bus_id).data["carrier"] = carrier
            block.data["bus"] = bus_id
    new.managed = list(wanted)
    return new


def _drop_unused_bus(diagram: dg.Diagram, bus: Any) -> None:
    if not isinstance(bus, str) or not diagram.has(bus) or dg.is_group(diagram, bus):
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
                group="",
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
