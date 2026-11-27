"""Result extraction, KPIs (K-*), post-solve physical checks (V-*) and export."""

from milp_energy.results.checks import (
    FATAL_CHECKS,
    CheckResult,
    assert_energy_balance,
    bus_net_flows,
    emissions,
    failed_fatal,
    flow_capacities,
    objective_terms,
    run_checks,
)
from milp_energy.results.kpis import compute_kpis, cost_table, levelised_costs, total_cost

__all__ = [
    "FATAL_CHECKS",
    "CheckResult",
    "assert_energy_balance",
    "bus_net_flows",
    "compute_kpis",
    "cost_table",
    "emissions",
    "failed_fatal",
    "flow_capacities",
    "levelised_costs",
    "objective_terms",
    "run_checks",
    "total_cost",
]
