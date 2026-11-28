"""Builders for reference cases: small scenarios in internal units (programmatic mode)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from milp_energy.catalog import load_catalog
from milp_energy.domain import ColumnMeta, Scenario, TimeSeriesMeta, TimeSeriesTable
from milp_energy.results import assert_energy_balance
from milp_energy.solve import RawResults, solve_scenario
from milp_energy.validation import validate_scenario

CATALOG = load_catalog()

#: Overrides that make the annualised cost of a technology equal to ``capex`` EUR/MW/a:
#: r = 0 (scenario) and lifetime 1 a, fom 0 -> ep_costs = capex.
UNIT_ANNUITY = {"lifetime": "1 a", "fom": "0 1/a"}


def table(columns: dict[str, tuple[np.ndarray, str]]) -> TimeSeriesTable:
    """Build a table from ``{name: (values, internal unit)}``."""
    data = pd.DataFrame({k: np.asarray(v, dtype=float) for k, (v, _) in columns.items()})
    meta = TimeSeriesMeta(
        columns={
            k: ColumnMeta(unit_internal=u, unit_source=u, source="reference case")
            for k, (_, u) in columns.items()
        }
    )
    return TimeSeriesTable(data=data, meta=meta)


def scenario(
    *,
    periods: int,
    buses: list[tuple[str, str]],
    components: list[dict[str, Any]],
    discount_rate: float = 0.0,
    co2_price: float = 0.0,
    co2_cap: float | None = None,
    slack: dict[str, Any] | None = None,
    timeseries: bool = False,
    project_lifetime: float | None = None,
    constraints: dict[str, Any] | None = None,
) -> Scenario:
    raw: dict[str, Any] = {
        "name": "reference_case",
        "time": {"periods": periods},
        "economics": {
            "discount_rate": discount_rate,
            "co2_price": co2_price,
            "project_lifetime": project_lifetime,
        },
        "constraints": {"co2_cap": co2_cap, **(constraints or {})},
        "solver": {"mip_gap": 0.0, "slack": slack or {}},
        "timeseries": "reference.parquet" if timeseries else None,
        "buses": [{"id": b, "carrier": c} for b, c in buses],
        "components": components,
    }
    return Scenario.model_validate(raw)


def solve(scn: Scenario, ts: TimeSeriesTable | None = None) -> RawResults:
    """Validate (must be error-free), solve and run all post-solve V-* checks."""
    report = validate_scenario(scn, CATALOG, ts)
    assert report.errors == [], report.errors
    raw = solve_scenario(scn, CATALOG, ts)
    assert_energy_balance(raw)
    return raw


def flow(raw: RawResults, flow_id: str) -> np.ndarray:
    return raw.flows[flow_id].to_numpy()
