"""Solver-independent raw results (no oemof objects). Consumed by milp_energy.results."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import pandas as pd


class SolveStatus(StrEnum):
    OPTIMAL = "optimal"
    #: Stopped (time limit, interrupt) with a feasible incumbent; ``gap`` tells how good it is.
    FEASIBLE = "feasible"
    INFEASIBLE = "infeasible"
    UNBOUNDED = "unbounded"
    #: Stopped without any feasible solution, or solver error.
    NO_SOLUTION = "no_solution"


@dataclass
class RawResults:
    status: SolveStatus
    termination_condition: str
    solver: str
    objective: float | None
    best_bound: float | None
    gap: float | None
    solve_seconds: float | None
    periods: int
    dt_h: float
    annual_weight: float
    slack_enabled: bool
    #: True if the model was re-solved with slack after being infeasible (ADR 0006).
    retried_with_slack: bool = False
    co2_cap: float | None = None
    #: C-BUDGET limit (EUR, overnight) and C-SS target, for V-BUDGET and V-SS.
    max_investment: float | None = None
    min_self_sufficiency: float | None = None
    #: Electricity buses whose balance defines C-SS.
    electricity_buses: list[str] = field(default_factory=list)
    #: EUR/t, to split variable costs into O-VAR and O-CO2.
    co2_price: float = 0.0
    compile_seconds: float | None = None
    n_variables: int = 0
    n_binary_variables: int = 0
    n_constraints: int = 0

    #: index flow_id; columns component_id, bus_id, sign (+1 into bus), kind, nominal_capacity,
    #: investment_id, nonconvex, startup_cost, profile_fixed, profile_absolute.
    flow_table: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: index t (0..periods-1), columns flow_id, values MW.
    flows: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: index t, columns flow_id, EUR/MWh (incl. CO2 price). Only flows with non-zero cost.
    variable_costs: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: index t, columns flow_id, tCO2eq/MWh. Only emitting flows.
    emission_factors: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: index t, columns flow_id: availability profile (C-CAP upper bound or C-FIX value).
    profiles: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: C-CONV records: (component_id, input flow, {output flow: efficiency per step}).
    conversions: list[tuple[str, str, dict[str, list[float]]]] = field(default_factory=list)
    #: O-FOM-EX per component (EUR, prorated), not in the objective.
    fixed_om_existing: dict[str, float] = field(default_factory=dict)
    #: index investment_id; columns component_id, target, existing, new, total, maximum,
    #: minimum, ep_costs, capex_cost, fom_cost, offset, nonconvex, installed, overnight,
    #: overnight_fixed.
    investments: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: index storage_id; columns bus_id, charge_flow, discharge_flow, efficiency_charge,
    #: efficiency_discharge, loss_rate, min_soc, capacity (MWh, existing + new).
    storages: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: index t' (0..periods): energy content at time points, columns storage_id, MWh.
    storage_content: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: index t, columns flow_id of non-convex flows: on/off status (0/1).
    status_on: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: index t, columns flow_id with start-up costs: start-up indicator (0/1).
    startups: pd.DataFrame = field(default_factory=pd.DataFrame)
    messages: list[str] = field(default_factory=list)
    #: Extra solver information for the manifest (e.g. MIP start: relaxation bound and time).
    solver_details: dict[str, Any] = field(default_factory=dict)

    @property
    def has_solution(self) -> bool:
        return self.status in (SolveStatus.OPTIMAL, SolveStatus.FEASIBLE)

    def slack_energy(self) -> pd.Series:
        """MWh of slack per slack flow (empty if slack is disabled)."""
        if self.flow_table.empty:
            return pd.Series(dtype=float)
        kinds = self.flow_table["kind"]
        ids = kinds[kinds.isin(["slack_shortage", "slack_excess"])].index
        return self.flows[list(ids)].sum() * self.dt_h

    @property
    def slack_used(self) -> bool:
        return bool((self.slack_energy() > 1e-6).any())
