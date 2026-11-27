"""Technology catalogue model (docs/DATA_SCHEMA.md §5)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from milp_energy.domain.components import Identifier, TechnologyCategory
from milp_energy.domain.quantities import (
    CostPerEnergy,
    CostPerPower,
    Fraction,
    Money,
    PerHour,
    PerYear,
    PositiveFactor,
    Power,
    Temperature,
    Years,
)

#: Fields that must be present for each category (besides ``lifetime`` and ``source``).
REQUIRED_FIELDS: dict[TechnologyCategory, tuple[str, ...]] = {
    TechnologyCategory.RENEWABLE: ("capex",),
    TechnologyCategory.HEAT_PUMP: ("capex", "carnot_efficiency", "sink_temperature", "cop_max"),
    TechnologyCategory.BOILER: ("capex", "efficiency"),
    TechnologyCategory.ELECTRIC_HEATER: ("capex", "efficiency"),
    TechnologyCategory.CHILLER: ("capex", "eer"),
    TechnologyCategory.CHP: ("capex", "efficiency_el", "efficiency_th"),
    TechnologyCategory.STORAGE: (
        "capex_energy",
        "efficiency_charge",
        "efficiency_discharge",
        "c_rate_charge",
        "c_rate_discharge",
    ),
}


class Technology(BaseModel):
    """A catalogue entry. All values are in internal units."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    category: TechnologyCategory
    name: str = ""
    #: Mandatory provenance of the values (DATA_SCHEMA §5).
    source: str = Field(min_length=1)
    lifetime: Years

    # Costs
    capex: CostPerPower | None = None
    capex_energy: CostPerEnergy | None = None
    capex_power: CostPerPower | None = None
    #: Fixed O&M as a fraction of CAPEX per year.
    fom: PerYear = 0.0
    vom: CostPerEnergy = 0.0
    fixed_cost: Money | None = None
    min_size: Power | None = None

    # Conversion
    efficiency: Fraction | None = None
    efficiency_el: Fraction | None = None
    efficiency_th: Fraction | None = None
    eer: PositiveFactor | None = None
    carnot_efficiency: Fraction | None = None
    sink_temperature: Temperature | None = None
    cop_max: PositiveFactor | None = None

    # Storage
    efficiency_charge: Fraction | None = None
    efficiency_discharge: Fraction | None = None
    self_discharge: PerHour = 0.0
    c_rate_charge: PerHour | None = None
    c_rate_discharge: PerHour | None = None
    min_soc: Fraction = 0.0

    @model_validator(mode="after")
    def _required_for_category(self) -> Technology:
        missing = [f for f in REQUIRED_FIELDS[self.category] if getattr(self, f) is None]
        if missing:
            raise ValueError(f"category '{self.category}' requires: {', '.join(missing)}")
        if (
            self.category is TechnologyCategory.CHP
            and self.efficiency_el is not None
            and self.efficiency_th is not None
            and self.efficiency_el + self.efficiency_th > 1.0
        ):
            raise ValueError("efficiency_el + efficiency_th must not exceed 1")
        return self


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    catalog_version: int = Field(default=1, ge=1)
    technologies: dict[Identifier, Technology]
