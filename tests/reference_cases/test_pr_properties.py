"""PR-1 to PR-4: properties of the optimum on small random 48 h LP systems (hypothesis).
VALIDATION_PLAN §4.

The generated system can always reach zero emissions (PV and battery investable without
binding limits, heat pump investable), so every CO2 cap >= 0 is feasible without slack. All
investments are convex and there are no fixed costs, so the model is an LP solved to gap 0.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from milp_energy.domain import TimeSeriesTable
from milp_energy.results import emissions
from milp_energy.solve import RawResults
from tests.reference_cases.helpers import scenario, solve, table

HOURS = 48
PROPERTY_SETTINGS = settings(
    max_examples=25,
    deadline=None,
    derandomize=True,  # reproducible in CI: same examples every run
    suppress_health_check=[HealthCheck.too_slow],
)
REL = 1e-6  # relative solver tolerance used in the comparisons


@dataclass(frozen=True)
class System:
    """Random data of one test system (internal units: MW, EUR/MWh, t/MWh)."""

    el_demand: np.ndarray
    heat_demand: np.ndarray
    pv_profile: np.ndarray
    el_price: float
    gas_price: float
    ef_el: float
    ef_gas: float
    co2_price: float


@st.composite
def systems(draw: st.DrawFn) -> System:
    rng = np.random.default_rng(draw(st.integers(0, 2**32 - 1)))
    hours = np.arange(HOURS)
    sun = np.clip(np.sin((hours % 24 - 6) / 12 * np.pi), 0.0, None)
    return System(
        el_demand=rng.uniform(0.2, 1.0, HOURS),
        heat_demand=rng.uniform(0.0, 2.0, HOURS),
        pv_profile=sun * rng.uniform(0.5, 1.0, HOURS),
        el_price=draw(st.floats(30.0, 300.0)),
        gas_price=draw(st.floats(10.0, 120.0)),
        ef_el=draw(st.floats(0.05, 0.5)),
        ef_gas=draw(st.floats(0.18, 0.25)),
        co2_price=draw(st.floats(0.0, 300.0)),
    )


def _solve(
    s: System, *, scale: float = 1.0, co2_price: float | None = None, cap: float | None = None
) -> RawResults:
    """Solve the system; ``scale`` multiplies demands and every capacity bound (PR-3)."""
    peak_heat = float(s.heat_demand.max()) * scale
    components: list[dict[str, Any]] = [
        {
            "id": "grid",
            "type": "grid_import",
            "bus": "el",
            "price": s.el_price,
            "emission_factor": s.ef_el,
        },
        {
            "id": "gas_supply",
            "type": "commodity",
            "bus": "gas",
            "price": s.gas_price,
            "emission_factor": s.ef_gas,
        },
        {
            "id": "pv",
            "type": "renewable",
            "bus": "el",
            "technology": "pv_rooftop",
            "profile": "ts:pv",
            "capacity": {"invest": True, "max": 50.0 * scale},
        },
        {
            "id": "battery",
            "type": "storage",
            "bus": "el",
            "technology": "li_ion",
            "capacity": {"invest": True, "max_energy": 500.0 * scale},
        },
        {
            "id": "hp",
            "type": "heat_pump",
            "input": "el",
            "output": "heat",
            "technology": "heat_pump_air_water",
            "cop": 3.0,
            "capacity": {"invest": True, "max": 10.0 * scale},
        },
        {
            "id": "boiler",
            "type": "boiler",
            "input": "gas",
            "output": "heat",
            "technology": "gas_boiler",
            "capacity": {"existing": 1.5 * peak_heat + 0.1 * scale},
        },
        {"id": "el_load", "type": "demand", "bus": "el", "profile": "ts:el"},
        {"id": "heat_load", "type": "demand", "bus": "heat", "profile": "ts:heat"},
    ]
    scn = scenario(
        periods=HOURS,
        buses=[("el", "electricity"), ("gas", "natural_gas"), ("heat", "heat_lt")],
        components=components,
        discount_rate=0.05,
        co2_price=s.co2_price if co2_price is None else co2_price,
        co2_cap=cap,
        timeseries=True,
    )
    ts: TimeSeriesTable = table(
        {
            "el": (s.el_demand * scale, "MW"),
            "heat": (s.heat_demand * scale, "MW"),
            "pv": (s.pv_profile, "-"),
        }
    )
    raw = solve(scn, ts)  # validates, solves and runs every V-* check
    assert not raw.slack_used
    assert raw.n_binary_variables == 0  # the property set is about LPs
    return raw


def _objective(raw: RawResults) -> float:
    assert raw.objective is not None
    return raw.objective


@pytest.mark.solver
@pytest.mark.slow
@PROPERTY_SETTINGS
@given(systems(), st.floats(0.0, 200.0), st.floats(1.0, 400.0))
def test_pr1_higher_co2_price_never_raises_emissions(s: System, low: float, step: float) -> None:
    e_low = emissions(_solve(s, co2_price=low))
    e_high = emissions(_solve(s, co2_price=low + step))
    assert e_high <= e_low + REL * max(1.0, e_low)


@pytest.mark.solver
@pytest.mark.slow
@PROPERTY_SETTINGS
@given(systems(), st.floats(0.3, 1.0), st.floats(0.05, 0.9))
def test_pr2_tighter_co2_cap_never_lowers_cost(s: System, loose: float, ratio: float) -> None:
    free = emissions(_solve(s))
    cap_loose = loose * free
    cap_tight = ratio * cap_loose
    z_loose = _objective(_solve(s, cap=cap_loose))
    z_tight = _objective(_solve(s, cap=cap_tight))
    assert z_tight >= z_loose - REL * max(1.0, abs(z_loose))


@pytest.mark.solver
@pytest.mark.slow
@PROPERTY_SETTINGS
@given(systems(), st.sampled_from([0.25, 0.5, 2.0, 3.7]))
def test_pr3_scaling_demands_and_capacities_scales_the_objective(s: System, k: float) -> None:
    z1 = _objective(_solve(s))
    zk = _objective(_solve(s, scale=k))
    assert zk == pytest.approx(k * z1, rel=1e-5)


@pytest.mark.solver
@pytest.mark.slow
@PROPERTY_SETTINGS
@given(systems(), st.one_of(st.none(), st.floats(0.0, 1.0)))
def test_pr4_feasible_random_systems_balance_without_slack(
    s: System, cap_fraction: float | None
) -> None:
    """``_solve`` asserts V-BAL (and every other V-*) and that no slack is used."""
    cap = None if cap_fraction is None else cap_fraction * emissions(_solve(s))
    raw = _solve(s, cap=cap)
    if cap is not None:
        assert emissions(raw) <= cap + REL * max(1.0, cap)
