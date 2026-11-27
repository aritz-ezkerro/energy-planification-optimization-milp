"""Scenario model (docs/DATA_SCHEMA.md §2).

Cross-references (bus ids, catalogue, time-series columns) are checked in milp_energy.validation.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from milp_energy.domain.components import Component, Identifier
from milp_energy.domain.quantities import (
    CostPerEnergy,
    CostPerTonne,
    Emissions,
    Fraction,
    Hours,
    Seconds,
)

SCHEMA_VERSION: Literal[1] = 1
#: Keyword for the catalogue shipped with the package.
DEFAULT_CATALOG = "default"


class Scale(StrEnum):
    BUILDING = "building"
    DISTRICT = "district"


class Carrier(StrEnum):
    ELECTRICITY = "electricity"
    HEAT_LT = "heat_lt"
    COLD = "cold"
    NATURAL_GAS = "natural_gas"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TimeConfig(_Strict):
    year: int = Field(default=2025, ge=1900, le=2200)
    periods: int = Field(default=8760, gt=0)
    timestep: Hours = 1.0
    timezone: str = "Europe/Madrid"

    @field_validator("timestep")
    @classmethod
    def _hourly_only(cls, value: float) -> float:
        if value != 1.0:
            raise ValueError("only a 1 h time step is supported in the MVP")
        return value


class Economics(_Strict):
    discount_rate: Fraction = 0.05
    co2_price: CostPerTonne = 0.0


class Constraints(_Strict):
    #: Annual CO2eq cap in t (C-CO2); ``None`` disables it.
    co2_cap: Emissions | None = None


class SlackConfig(_Strict):
    #: Slack from the first solve. Off by default: the penalty only dominates variable costs, so
    #: with slack on the optimum may prefer slack over building capacity (ADR 0006).
    enabled: bool = False
    penalty: CostPerEnergy = 1e5
    #: Re-solve with slack if the model without slack is infeasible (VALIDATION_PLAN §5).
    auto_retry: bool = True


class SolverConfig(_Strict):
    name: Literal["highs", "gurobi"] = "highs"
    mip_gap: float = Field(default=0.01, ge=0, le=1)
    time_limit: Seconds = 600.0
    threads: int = Field(default=0, ge=0)
    slack: SlackConfig = SlackConfig()
    #: HiGHS only: MIP start rounded from the LP relaxation when there are on/off binaries
    #: (MATH_FORMULATION S-WARM). Does not change the optimum, only how fast it is reached.
    warm_start: bool = True
    write_lp: bool = True


class Bus(_Strict):
    id: Identifier
    carrier: Carrier


class Scenario(_Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    name: Identifier
    description: str = ""
    scale: Scale = Scale.DISTRICT
    #: Path relative to the project root, or ``"default"`` for the packaged catalogue.
    catalog: str = DEFAULT_CATALOG
    time: TimeConfig = TimeConfig()
    economics: Economics = Economics()
    constraints: Constraints = Constraints()
    solver: SolverConfig = SolverConfig()
    #: Parquet file relative to the project root; required if any value is ``ts:<column>``.
    timeseries: str | None = None
    buses: list[Bus] = Field(min_length=1)
    components: list[Component] = Field(min_length=1)

    def bus(self, bus_id: str) -> Bus | None:
        return next((b for b in self.buses if b.id == bus_id), None)
