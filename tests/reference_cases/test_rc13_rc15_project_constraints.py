"""RC-13 (project lifetime, P-ANN-PRJ), RC-14 (budget, C-BUDGET) and RC-15 (self-sufficiency,
C-SS). docs/VALIDATION_PLAN.md §3; analytical solutions in the docstrings."""

import numpy as np
import pytest

from milp_energy.catalog import annuity_factor, project_annuity_factor
from milp_energy.domain import Constraints
from milp_energy.results.checks import investment_spend
from tests.reference_cases.helpers import UNIT_ANNUITY, flow, scenario, solve, table

PRICE = 100.0  # EUR/MWh


def test_p_ann_prj_reduces_to_p_ann() -> None:
    """N = n, N = k·n and r = 0 give P-ANN exactly; N < n credits a residual value."""
    for r in (0.0, 0.03, 0.08):
        for n in (10.0, 20.0, 25.0):
            a = annuity_factor(r, n)
            assert project_annuity_factor(r, n, None) == pytest.approx(a, rel=1e-12)
            assert project_annuity_factor(r, n, n) == pytest.approx(a, rel=1e-12)
            assert project_annuity_factor(r, n, 3 * n) == pytest.approx(a, rel=1e-12)
    assert project_annuity_factor(0.0, 20.0, 7.0) == pytest.approx(1 / 20, rel=1e-12)
    # r = 5 %, n = 20, N = 10: PV = 1 - 0.5 * 1.05^-10, spread over 10 years.
    pv = 1.0 - 0.5 * 1.05**-10
    assert project_annuity_factor(0.05, 20.0, 10.0) == pytest.approx(
        pv * annuity_factor(0.05, 10.0), rel=1e-12
    )
    # r = 5 %, n = 15, N = 20: replacement at 15, residual 10/15 of the 2nd unit at 20.
    pv = 1.0 + 1.05**-15 - (10 / 15) * 1.05**-20
    assert project_annuity_factor(0.05, 15.0, 20.0) == pytest.approx(
        pv * annuity_factor(0.05, 20.0), rel=1e-12
    )


def test_co2_reduction_sets_the_effective_cap() -> None:
    c = Constraints(co2_reduction=0.4, co2_reference=1000.0)
    assert c.effective_co2_cap() == pytest.approx(600.0)
    both = Constraints(co2_cap=500.0, co2_reduction=0.4, co2_reference=1000.0)
    assert both.effective_co2_cap() == 500.0
    with pytest.raises(ValueError, match="co2_reference"):
        Constraints(co2_reduction=0.4)


@pytest.mark.solver
def test_rc13_project_lifetime_annuity() -> None:
    """A firm source (CF = 1) of 1000 EUR/MW, fom 0, n = 20 a must cover 1 MW for 24 h.

    Z = 1 MW * 1000 * a_prj * w with r = 5 %, N = 10 a and w = 24/8760.
    """
    hours = 24
    firm = {
        "id": "firm",
        "type": "renewable",
        "bus": "el",
        "technology": "pv_rooftop",
        "profile": 1.0,
        "curtailable": True,
        "capacity": {"invest": True, "max": 5.0},
        "overrides": {"capex": "1000 EUR/MW", "lifetime": "20 a", "fom": "0 1/a"},
    }
    load = {"id": "load", "type": "demand", "bus": "el", "profile": 1.0}
    w = hours / 8760
    for project_lifetime in (None, 10.0, 40.0):
        raw = solve(
            scenario(
                periods=hours,
                buses=[("el", "electricity")],
                components=[firm, load],
                discount_rate=0.05,
                project_lifetime=project_lifetime,
            )
        )
        expected = 1000.0 * project_annuity_factor(0.05, 20.0, project_lifetime) * w
        assert raw.objective == pytest.approx(expected, rel=1e-9)
    assert project_annuity_factor(0.05, 20.0, 10.0) > annuity_factor(0.05, 20.0)


def _pv_scenario(annual_cost: float, constraints: dict[str, object]) -> tuple[object, object]:
    """48 h, 1 MW load, grid at 100 EUR/MWh, PV with CF 0.5 in even hours.

    Lifetime 1 a and r = 0, so the overnight capex equals the annual cost per MW.
    """
    hours = 48
    cf = np.where(np.arange(hours) % 2 == 0, 0.5, 0.0)
    components = [
        {"id": "grid", "type": "grid_import", "bus": "el", "price": PRICE},
        {"id": "load", "type": "demand", "bus": "el", "profile": 1.0},
        {
            "id": "pv",
            "type": "renewable",
            "bus": "el",
            "technology": "pv_rooftop",
            "profile": "ts:pv_cf",
            "curtailable": True,
            "capacity": {"invest": True, "max": 5.0},
            "overrides": {"capex": f"{annual_cost} EUR/MW", **UNIT_ANNUITY},
        },
    ]
    scn = scenario(
        periods=hours,
        buses=[("el", "electricity")],
        components=components,
        timeseries=True,
        constraints=constraints,
    )
    return scn, table({"pv_cf": (cf, "-")})


@pytest.mark.solver
def test_rc14_budget_limits_investment() -> None:
    """PV at 100 000 EUR/MW pays off (saves 1200 EUR/MW in 48 h > 100 000 * w): without a budget
    it reaches the useful maximum of 2 MW; with B = 150 000 EUR it stops at 1.5 MW.

    Z = 48 * 100 - 1.5 * 1200 + 1.5 * 100 000 * 48/8760.
    """
    w = 48 / 8760
    scn, ts = _pv_scenario(100_000.0, {})
    raw = solve(scn, ts)
    assert float(raw.investments.loc["pv", "new"]) == pytest.approx(2.0, abs=1e-6)

    scn, ts = _pv_scenario(100_000.0, {"max_investment": 150_000.0})
    raw = solve(scn, ts)
    assert float(raw.investments.loc["pv", "new"]) == pytest.approx(1.5, abs=1e-6)
    assert investment_spend(raw) == pytest.approx(150_000.0, rel=1e-9)
    assert raw.objective == pytest.approx(4800 - 1800 + 150_000 * w, rel=1e-9)


@pytest.mark.solver
def test_rc15_self_sufficiency_forces_pv() -> None:
    """PV at 300 000 EUR/MW does not pay off (300 000 * w > 1200), so it is not built; with
    s = 25 %, import <= 0.75 * 48 MWh = 36 MWh, so PV must give 12 MWh -> 1 MW.

    Z = 36 * 100 + 1 * 300 000 * 48/8760.
    """
    w = 48 / 8760
    scn, ts = _pv_scenario(300_000.0, {})
    raw = solve(scn, ts)
    assert float(raw.investments.loc["pv", "new"]) == pytest.approx(0.0, abs=1e-6)

    scn, ts = _pv_scenario(300_000.0, {"min_self_sufficiency": 0.25})
    raw = solve(scn, ts)
    assert float(raw.investments.loc["pv", "new"]) == pytest.approx(1.0, abs=1e-6)
    assert flow(raw, "grid->el").sum() == pytest.approx(36.0, rel=1e-9)
    assert raw.objective == pytest.approx(3600 + 300_000 * w, rel=1e-9)
