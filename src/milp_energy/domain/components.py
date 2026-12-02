"""Component types of the MVP.

Fields and capacity conventions are documented in docs/DATA_SCHEMA.md §2.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from milp_energy.domain.quantities import (
    EmissionFactorOrSeries,
    Energy,
    Fraction,
    Money,
    Power,
    PowerOrSeries,
    PriceOrSeries,
    ProfileOrSeries,
)

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_\-]*$", max_length=64)]


class TechnologyCategory(StrEnum):
    RENEWABLE = "renewable"
    HEAT_PUMP = "heat_pump"
    BOILER = "boiler"
    ELECTRIC_HEATER = "electric_heater"
    CHILLER = "chiller"
    CHP = "chp"
    STORAGE = "storage"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Capacity(_Strict):
    """Capacity of the main flow (see DATA_SCHEMA §2 'Convención de capacidad')."""

    existing: Power = 0.0
    invest: bool = False
    #: Minimum new capacity if built -> non-convex investment (C-INV-NC).
    min: Power | None = None
    #: Maximum new capacity. Mandatory when ``invest`` (finite big-M, CLAUDE.md rule 7).
    max: Power | None = None
    #: Fixed cost if built -> non-convex investment (C-INV-NC, O-CAPEX).
    fixed_cost: Money | None = None

    @model_validator(mode="after")
    def _check(self) -> Capacity:
        if self.invest:
            if self.max is None:
                raise ValueError("'max' is required when 'invest' is true (finite upper bound)")
            if self.min is not None and self.min > self.max:
                raise ValueError(f"'min' ({self.min}) must not exceed 'max' ({self.max})")
        elif any(v is not None for v in (self.min, self.max, self.fixed_cost)):
            raise ValueError("'min', 'max' and 'fixed_cost' are only allowed when 'invest' is true")
        return self

    @property
    def nonconvex(self) -> bool:
        return self.invest and (bool(self.min) or bool(self.fixed_cost))

    @property
    def upper_bound(self) -> float:
        """Largest total capacity the model may reach (existing + max new)."""
        return self.existing + (self.max or 0.0)


class StorageCapacity(_Strict):
    """Energy capacity of a storage (MWh). Power follows from the catalogue C-rates (C-STO-4)."""

    existing_energy: Energy = 0.0
    invest: bool = False
    min_energy: Energy | None = None
    max_energy: Energy | None = None
    fixed_cost: Money | None = None

    @model_validator(mode="after")
    def _check(self) -> StorageCapacity:
        if self.invest:
            if self.max_energy is None:
                raise ValueError("'max_energy' is required when 'invest' is true")
            if self.min_energy is not None and self.min_energy > self.max_energy:
                raise ValueError("'min_energy' must not exceed 'max_energy'")
        elif any(v is not None for v in (self.min_energy, self.max_energy, self.fixed_cost)):
            raise ValueError(
                "'min_energy', 'max_energy' and 'fixed_cost' are only allowed when 'invest' is true"
            )
        return self

    @property
    def nonconvex(self) -> bool:
        return self.invest and (bool(self.min_energy) or bool(self.fixed_cost))

    @property
    def upper_bound(self) -> float:
        return self.existing_energy + (self.max_energy or 0.0)


class Operation(_Strict):
    """On/off operation (C-OP-NC-*)."""

    nonconvex: bool = False
    min_load: Fraction = 0.0
    startup_cost: Money | None = None
    max_startups: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _check(self) -> Operation:
        needs_nc = (
            self.min_load > 0 or self.startup_cost is not None or self.max_startups is not None
        )
        if needs_nc and not self.nonconvex:
            raise ValueError(
                "'min_load', 'startup_cost' and 'max_startups' require 'nonconvex: true'"
            )
        return self


class _ComponentBase(_Strict):
    id: Identifier
    description: str = ""
    #: Cell (entity of Consumos) the component belongs to; ``None`` = common. The compiler
    #: ignores it: it only groups the diagram and the results.
    entity: Identifier | None = None
    #: Building subtype of that cell the component serves (``Subtype.id``); ``None`` = the
    #: whole cell. Ignored by the compiler like ``entity``: it only groups the results.
    subtype: Identifier | None = None


class _TechnologyComponent(_ComponentBase):
    #: Catalogue category this component type accepts.
    technology_category: ClassVar[TechnologyCategory]
    technology: Identifier
    #: Per-component overrides of catalogue parameters (raw values with units).
    overrides: dict[str, Any] = Field(default_factory=dict)


class GridImport(_ComponentBase):
    type: Literal["grid_import"] = "grid_import"
    bus: Identifier
    price: PriceOrSeries
    emission_factor: EmissionFactorOrSeries = 0.0
    max_power: Power | None = None


class GridExport(_ComponentBase):
    type: Literal["grid_export"] = "grid_export"
    bus: Identifier
    #: Revenue per MWh exported (positive); the compiler applies it with negative sign.
    price: PriceOrSeries
    max_power: Power | None = None


class Commodity(_ComponentBase):
    type: Literal["commodity"] = "commodity"
    bus: Identifier
    price: PriceOrSeries
    emission_factor: EmissionFactorOrSeries = 0.0
    max_power: Power | None = None


class Renewable(_TechnologyComponent):
    technology_category: ClassVar[TechnologyCategory] = TechnologyCategory.RENEWABLE
    type: Literal["renewable"] = "renewable"
    bus: Identifier
    #: Capacity factor [-] per time step.
    profile: ProfileOrSeries
    curtailable: bool = True
    capacity: Capacity = Capacity()


class _Converter(_TechnologyComponent):
    input: Identifier
    output: Identifier
    capacity: Capacity = Capacity()
    operation: Operation = Operation()


class HeatPump(_Converter):
    technology_category: ClassVar[TechnologyCategory] = TechnologyCategory.HEAT_PUMP
    type: Literal["heat_pump"] = "heat_pump"
    #: Explicit COP [-]; if missing it is computed from ``t_ambient`` (P-COP).
    cop: ProfileOrSeries | None = None


class Boiler(_Converter):
    technology_category: ClassVar[TechnologyCategory] = TechnologyCategory.BOILER
    type: Literal["boiler"] = "boiler"


class ElectricHeater(_Converter):
    technology_category: ClassVar[TechnologyCategory] = TechnologyCategory.ELECTRIC_HEATER
    type: Literal["electric_heater"] = "electric_heater"


class Chiller(_Converter):
    technology_category: ClassVar[TechnologyCategory] = TechnologyCategory.CHILLER
    type: Literal["chiller"] = "chiller"
    #: Explicit EER [-]; if missing the catalogue value is used.
    eer: ProfileOrSeries | None = None


class Chp(_TechnologyComponent):
    """Combined heat and power. Capacity refers to the electrical output."""

    technology_category: ClassVar[TechnologyCategory] = TechnologyCategory.CHP
    type: Literal["chp"] = "chp"
    input: Identifier
    output_el: Identifier
    output_heat: Identifier
    capacity: Capacity = Capacity()
    operation: Operation = Operation()


class Storage(_TechnologyComponent):
    technology_category: ClassVar[TechnologyCategory] = TechnologyCategory.STORAGE
    type: Literal["storage"] = "storage"
    bus: Identifier
    capacity: StorageCapacity = StorageCapacity()


class Demand(_ComponentBase):
    type: Literal["demand"] = "demand"
    bus: Identifier
    #: Absolute demand in MW per time step (or a constant).
    profile: PowerOrSeries


Component = Annotated[
    GridImport
    | GridExport
    | Commodity
    | Renewable
    | HeatPump
    | Boiler
    | ElectricHeater
    | Chiller
    | Chp
    | Storage
    | Demand,
    Field(discriminator="type"),
]

TechnologyComponent = Renewable | HeatPump | Boiler | ElectricHeater | Chiller | Chp | Storage
