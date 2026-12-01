"""Summary of a persisted run for the results screen: headline indicators, installed capacity
by technology and supply mix. It only reads the result files of docs/DATA_SCHEMA.md §6, so it
also works for runs saved before an indicator existed.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pandas as pd

from milp_energy import defaults
from milp_energy.results.supply import (
    FAMILIES,
    SOURCE_FAMILIES,
    renewable_fraction,
    renewable_share,
    source_family,
)

#: Capacities below this (MW or MWh) are not shown: the technology is not installed.
MIN_CAPACITY = 1e-3
_CONVERTERS = frozenset({"heat_pump", "boiler", "electric_heater", "chiller", "chp"})


@dataclass(frozen=True)
class CapacityRow:
    """Capacity of one technology serving one vector (MW, or MWh for storage energy)."""

    label: str
    #: Carrier of the bus the technology delivers to ("electricity", "heat_lt"...).
    carrier: str
    existing: float
    new: float
    #: Discharge power of a storage (MW); ``None`` otherwise.
    power: float | None = None

    @property
    def total(self) -> float:
        return self.existing + self.new


@dataclass(frozen=True)
class SupplySource:
    key: str
    label: str
    #: Renewable fraction of its energy (1, 0, or the grid's share).
    renewable_fraction: float
    #: Annual energy (MWh/a) and share of the total supply.
    energy_mwh: float
    share: float
    #: Names of the components behind the family.
    details: tuple[str, ...]


@dataclass(frozen=True)
class RunOverview:
    """Headline figures of a run, annualised. ``None`` means the indicator does not apply."""

    cost_eur_per_a: float | None
    mean_cost_eur_per_mwh: float | None
    self_consumption: float | None
    self_sufficiency: float | None
    renewable_share: float | None
    #: Renewable fraction assumed for grid imports in K-REN, and where it comes from.
    grid_renewable_share: float
    grid_renewable_source: str
    co2_t_per_a: float | None
    #: Effective annual cap of C-CO2 / C-CO2-RED (t/a).
    co2_cap_t: float | None
    hours: float
    generators: tuple[CapacityRow, ...]
    storages: tuple[CapacityRow, ...]
    #: Connection limits (MW); ``None`` when there is no link or it has no limit.
    grid_import_mw: float | None
    grid_export_mw: float | None
    sources: tuple[SupplySource, ...]


def _component_name(component: Mapping[str, Any], technologies: Mapping[str, Any]) -> str:
    """Readable name: catalogue technology name, else the user's description."""
    technology = technologies.get(str(component["id"])) or {}
    return str(
        technology.get("name")
        or component.get("description")
        or str(component["id"]).replace("_", " ").capitalize()
    )


def _supply(
    flows: pd.DataFrame,
    components: Mapping[str, Mapping[str, Any]],
    technologies: Mapping[str, Any],
    *,
    dt_h: float,
    weight: float,
) -> tuple[SupplySource, ...]:
    energy = flows.groupby("source", sort=False)["value_MW"].sum() * dt_h / weight
    totals: dict[str, float] = {}
    details: dict[str, list[str]] = {}
    for cid, component in components.items():
        name = _component_name(component, technologies)
        family = source_family(
            str(component["type"]),
            cid,
            str(component.get("description") or ""),
            str(component.get("technology") or ""),
        )
        value = float(energy.get(cid, 0.0))
        if family is None or value <= 1e-6:
            continue
        totals[family] = totals.get(family, 0.0) + value
        if family != "grid" and name not in details.setdefault(family, []):
            details[family].append(name)
    total = sum(totals.values())
    return tuple(
        SupplySource(
            f.key,
            f.label,
            renewable_fraction(f.key),
            totals[f.key],
            totals[f.key] / total,
            tuple(details.get(f.key, [])),
        )
        for f in SOURCE_FAMILIES
        if f.key in totals
    )


def _capacity_rows(
    capacities: pd.DataFrame,
    components: Mapping[str, Mapping[str, Any]],
    technologies: Mapping[str, Any],
    carriers: Mapping[str, str],
) -> tuple[tuple[CapacityRow, ...], tuple[CapacityRow, ...]]:
    """Capacity of the main flow of each component, added up by technology and vector."""
    generators: dict[tuple[str, str], list[float]] = {}
    storages: dict[tuple[str, str], list[float]] = {}
    for cid, component in components.items():
        kind = str(component["type"])
        rows = capacities[capacities["component_id"] == cid]
        if rows.empty:
            continue
        name = _component_name(component, technologies)
        if kind == "storage":
            energy = rows[rows["unit"] == "MWh"]
            discharge = rows[rows["flow_id"].fillna("").str.startswith(f"{cid}->")]
            key = (name, carriers.get(str(component.get("bus")), ""))
            sums = storages.setdefault(key, [0.0, 0.0, 0.0])
            sums[0] += float(energy["existing"].sum())
            sums[1] += float(energy["new"].sum())
            sums[2] += float(discharge["total"].sum())
        elif kind == "renewable" or kind in _CONVERTERS:
            # a CHP is sized on its electrical output (DATA_SCHEMA §2)
            bus = str(
                component.get("bus") or component.get("output_el") or component.get("output") or ""
            )
            main = rows[rows["flow_id"] == f"{cid}->{bus}"]
            key = (name, carriers.get(bus, ""))
            sums = generators.setdefault(key, [0.0, 0.0, 0.0])
            sums[0] += float(main["existing"].sum())
            sums[1] += float(main["new"].sum())

    def build(
        values: dict[tuple[str, str], list[float]], *, storage: bool
    ) -> tuple[CapacityRow, ...]:
        out = [
            CapacityRow(name, carrier, existing, new, power if storage else None)
            for (name, carrier), (existing, new, power) in values.items()
            if existing + new > MIN_CAPACITY
        ]
        return tuple(sorted(out, key=lambda r: -r.total))

    return build(generators, storage=False), build(storages, storage=True)


def _link_limit(
    capacities: pd.DataFrame, components: Mapping[str, Mapping[str, Any]], kind: str
) -> float | None:
    ids = [cid for cid, c in components.items() if c["type"] == kind]
    rows = capacities[capacities["component_id"].isin(ids) & (capacities["unit"] == "MW")]
    return float(rows["total"].sum()) if len(rows) else None


def _optional(value: Any) -> float | None:
    if value is None or not math.isfinite(float(value)):
        return None
    # solver noise such as -2e-16 must not be shown as «-0,0»
    return 0.0 if abs(float(value)) < 1e-9 else float(value)


def build_overview(
    *,
    kpis: Mapping[str, Any],
    flows: pd.DataFrame,
    capacities: pd.DataFrame,
    scenario: Mapping[str, Any],
    technologies: Mapping[str, Any],
    co2_cap_t: float | None,
) -> RunOverview:
    """``scenario`` and ``technologies`` are the two blocks of ``scenario.resolved.yaml``."""
    weight = float(kpis.get("annual_weight") or 1.0)
    hours = float(kpis.get("horizon_hours") or 0.0)
    steps = int(flows["t"].max()) + 1 if len(flows) else 1
    dt_h = hours / steps if hours else 1.0
    components = {str(c["id"]): c for c in scenario.get("components", [])}
    carriers = {str(b["id"]): str(b["carrier"]) for b in scenario.get("buses", [])}
    sources = _supply(flows, components, technologies, dt_h=dt_h, weight=weight)
    generators, storages = _capacity_rows(capacities, components, technologies, carriers)
    cost = _optional((kpis.get("K-COST") or {}).get("annualised_EUR_per_a"))
    served = sum(float(v) for v in (kpis.get("demand_by_bus_MWh") or {}).values()) / weight
    share = renewable_share(
        {s.key: s.energy_mwh for s in sources if s.key in FAMILIES},
    )
    return RunOverview(
        cost_eur_per_a=cost,
        mean_cost_eur_per_mwh=cost / served if cost is not None and served > 1e-9 else None,
        self_consumption=_optional(kpis.get("K-SC")),
        self_sufficiency=_optional(kpis.get("K-SS")),
        renewable_share=_optional(share),
        grid_renewable_share=defaults.GRID_RENEWABLE_SHARE,
        grid_renewable_source=defaults.GRID_RENEWABLE_SOURCE,
        co2_t_per_a=_optional((kpis.get("K-CO2") or {}).get("annualised_t_per_a")),
        co2_cap_t=co2_cap_t,
        hours=hours,
        generators=generators,
        storages=storages,
        grid_import_mw=_link_limit(capacities, components, "grid_import"),
        grid_export_mw=_link_limit(capacities, components, "grid_export"),
        sources=sources,
    )
