"""Scenario model (docs/DATA_SCHEMA.md §2).

Cross-references (bus ids, catalogue, time-series columns) are checked in milp_energy.validation.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from milp_energy.domain.components import Component, Identifier
from milp_energy.domain.quantities import (
    CostPerEnergy,
    CostPerTonne,
    Emissions,
    Fraction,
    Hours,
    Money,
    Seconds,
    Years,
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
    #: Economic life of the project N in years (P-ANN-PRJ). ``None`` keeps the plain annuity over
    #: each technology's lifetime (P-ANN). Shared by all scenarios of a project: when missing,
    #: ``milp_energy.io`` copies it from ``project.yaml`` (``lifetime``). Not the simulated
    #: horizon, which stays one year (``time.periods``).
    project_lifetime: Years | None = None


class Constraints(_Strict):
    #: Annual CO2eq cap in t (C-CO2); ``None`` disables it.
    co2_cap: Emissions | None = None
    #: Required reduction of the annual emissions relative to ``co2_reference`` (C-CO2-RED).
    co2_reduction: Fraction | None = None
    #: Annual emissions of the reference scenario (t/a), taken from one of its valid runs.
    co2_reference: Emissions | None = None
    #: Overnight budget for new capacity, EUR (C-BUDGET). Not prorated.
    max_investment: Money | None = None
    #: Minimum electricity self-sufficiency 1 - import / consumption (C-SS), same as K-SS.
    min_self_sufficiency: Fraction | None = None

    @model_validator(mode="after")
    def _check_reduction(self) -> Constraints:
        if self.co2_reduction is not None and self.co2_reference is None:
            raise ValueError(
                "'co2_reduction' needs 'co2_reference' (annual emissions of the reference "
                "scenario, from one of its valid runs)"
            )
        return self

    def effective_co2_cap(self) -> float | None:
        """Annual cap of C-CO2: the tighter of ``co2_cap`` and (1 - reduction)·reference."""
        caps = []
        if self.co2_cap is not None:
            caps.append(self.co2_cap)
        if self.co2_reduction is not None and self.co2_reference is not None:
            caps.append((1.0 - self.co2_reduction) * self.co2_reference)
        return min(caps) if caps else None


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
    #: Written by older files only; accepted and ignored.
    scale: Scale | None = None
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
