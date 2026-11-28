"""Solver-independent description of what the compiler built.

These records are copied into ``solve.RawResults`` so that ``results`` can check physics and
recompute the objective without touching oemof objects.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from milp_energy.compiler.preprocess import FloatArray


class FlowKind(StrEnum):
    GRID_IMPORT = "grid_import"
    GRID_EXPORT = "grid_export"
    COMMODITY = "commodity"
    RENEWABLE = "renewable"
    CONVERTER_INPUT = "converter_input"
    CONVERTER_OUTPUT = "converter_output"
    STORAGE_CHARGE = "storage_charge"
    STORAGE_DISCHARGE = "storage_discharge"
    DEMAND = "demand"
    SLACK_SHORTAGE = "slack_shortage"
    SLACK_EXCESS = "slack_excess"


@dataclass(frozen=True)
class FlowSpec:
    """One flow between a component and a bus."""

    flow_id: str
    component_id: str
    bus_id: str
    #: +1 if the flow enters the bus (supply), -1 if it leaves the bus (consumption).
    sign: int
    kind: FlowKind
    #: EUR/MWh per step, already including the CO2 price (O-VAR + O-CO2).
    variable_cost: FloatArray
    #: tCO2eq/MWh per step, or ``None`` if the flow does not emit.
    emission_factor: FloatArray | None = None
    #: Fixed nominal capacity in MW (``None`` = unbounded or given by an investment).
    nominal_capacity: float | None = None
    #: Investment id if the capacity of this flow is a decision variable.
    investment_id: str | None = None
    nonconvex: bool = False
    startup_cost: float = 0.0
    #: Minimum load (fraction of capacity) of an on/off flow (C-OP-NC-2).
    min_load: float = 0.0
    #: Availability profile pi_{f,t}: upper bound (C-CAP) or fixed value (C-FIX) per step.
    profile: FloatArray | None = None
    #: True if the flow is fixed to the profile (C-FIX), False if bounded by it (C-CAP).
    profile_fixed: bool = False
    #: True if ``profile`` is already in MW (demands); otherwise it is per unit of capacity.
    profile_absolute: bool = False


@dataclass(frozen=True)
class InvestmentSpec:
    """A capacity decision (flow in MW or storage energy in MWh)."""

    investment_id: str
    component_id: str
    #: "flow" or "storage".
    target: str
    existing: float
    maximum: float
    minimum: float
    #: Prorated annualised cost per unit of new capacity (EUR/MW or EUR/MWh), O-CAPEX.
    ep_costs: float
    #: Prorated annualised fixed cost if built (EUR), O-CAPEX with y_f.
    offset: float
    nonconvex: bool
    #: Split of ``ep_costs`` into capital annuity and fixed O&M (both prorated), for reporting.
    capex_cost: float = 0.0
    fom_cost: float = 0.0
    #: Overnight capex per unit of new capacity (EUR/MW or EUR/MWh) and fixed cost if built
    #: (EUR, non-convex only), not annualised: the terms of C-BUDGET.
    overnight: float = 0.0
    overnight_fixed: float = 0.0


@dataclass(frozen=True)
class StorageSpec:
    storage_id: str
    bus_id: str
    charge_flow: str
    discharge_flow: str
    efficiency_charge: float
    efficiency_discharge: float
    loss_rate: float
    min_soc: float
    existing_energy: float
    investment_id: str | None


@dataclass(frozen=True)
class ConversionSpec:
    """C-CONV of one converter: P_out = eta_out * P_in for each output flow."""

    component_id: str
    input_flow: str
    outputs: dict[str, FloatArray]


@dataclass
class CompiledModel:
    """Output of :func:`milp_energy.compiler.compile_scenario`."""

    model: Any  # oemof.solph.Model (kept as Any: solph has no type stubs)
    energy_system: Any
    periods: int
    dt_h: float
    annual_weight: float
    flows: dict[str, FlowSpec] = field(default_factory=dict)
    investments: dict[str, InvestmentSpec] = field(default_factory=dict)
    storages: dict[str, StorageSpec] = field(default_factory=dict)
    #: flow_id -> (source node, target node) as oemof objects.
    flow_nodes: dict[str, tuple[Any, Any]] = field(default_factory=dict)
    #: investment_id -> oemof node or (source, target) used to read the invest variables.
    investment_keys: dict[str, Any] = field(default_factory=dict)
    storage_nodes: dict[str, Any] = field(default_factory=dict)
    conversions: list[ConversionSpec] = field(default_factory=list)
    #: O-FOM-EX: prorated fixed O&M of existing capacity per component (EUR), outside the model.
    fixed_om_existing: dict[str, float] = field(default_factory=dict)
    co2_price: float = 0.0
    slack_enabled: bool = False
    #: Effective CO2 cap for the horizon (annual cap prorated), or ``None``.
    co2_cap: float | None = None
    #: Overnight investment budget in EUR (C-BUDGET), or ``None``.
    max_investment: float | None = None
    #: Minimum electricity self-sufficiency (C-SS), or ``None``.
    min_self_sufficiency: float | None = None
    #: Electricity buses of C-SS (filled when the constraint is added).
    electricity_buses: tuple[str, ...] = ()
