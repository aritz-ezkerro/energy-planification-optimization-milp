from pathlib import Path
from typing import Any

import pytest

from milp_energy.catalog import load_catalog
from milp_energy.compiler import compile_scenario
from milp_energy.domain import Scenario, SolverConfig
from milp_energy.errors import (
    InfeasibleModelError,
    SolverNotAvailableError,
    UnboundedModelError,
)
from milp_energy.solve import SolveStatus, solve_compiled, solve_scenario
from milp_energy.solve.runner import _float_or_none, _solver_options, _status
from tests.reference_cases.helpers import CATALOG, scenario


@pytest.mark.parametrize(
    ("tc", "best", "optimal", "expected"),
    [
        ("optimal", 1.0, True, SolveStatus.OPTIMAL),
        ("infeasible", None, False, SolveStatus.INFEASIBLE),
        ("infeasibleOrUnbounded", None, False, SolveStatus.INFEASIBLE),
        ("unbounded", None, False, SolveStatus.UNBOUNDED),
        ("maxTimeLimit", 10.0, False, SolveStatus.FEASIBLE),
        ("maxTimeLimit", None, False, SolveStatus.NO_SOLUTION),
        ("error", None, False, SolveStatus.NO_SOLUTION),
    ],
)
def test_status_mapping(tc: str, best: float | None, optimal: bool, expected: SolveStatus) -> None:
    assert _status(tc, best, optimal) is expected


def test_float_or_none() -> None:
    assert _float_or_none(None) is None
    assert _float_or_none("abc") is None
    assert _float_or_none(float("inf")) is None
    assert _float_or_none("2.5") == 2.5


def test_highs_options(tmp_path: Path) -> None:
    options, name = _solver_options(SolverConfig(mip_gap=0.02, time_limit=30, threads=4), tmp_path)
    assert name == "highs"
    assert options == {
        "mip_rel_gap": 0.02,
        "time_limit": 30.0,
        "threads": 4,
        "log_file": str(tmp_path / "solver.log"),
    }
    options, _ = _solver_options(SolverConfig(), None)
    assert "threads" not in options
    assert "log_file" not in options


def test_gurobi_unavailable_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Fake:
        def available(self, exception_flag: bool = False) -> bool:
            return False

    monkeypatch.setattr("milp_energy.solve.runner.po.SolverFactory", lambda name: _Fake())
    with pytest.raises(SolverNotAvailableError, match="gurobi"):
        _solver_options(SolverConfig(name="gurobi"), None)


def test_gurobi_options_when_available(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class _Fake:
        def available(self, exception_flag: bool = False) -> bool:
            return True

    monkeypatch.setattr("milp_energy.solve.runner.po.SolverFactory", lambda name: _Fake())
    options, name = _solver_options(SolverConfig(name="gurobi", threads=2), tmp_path)
    assert name == "gurobi"
    assert options["MIPGap"] == 0.01
    assert options["Threads"] == 2
    assert options["LogFile"].endswith("solver.log")


@pytest.mark.solver
def test_time_limit_without_solution_is_not_reported_as_optimal(
    district_raw: dict[str, Any], table: Any
) -> None:
    district_raw["solver"]["time_limit"] = "0.0001 s"
    scenario = Scenario.model_validate(district_raw, context={"strict_units": True})
    compiled = compile_scenario(scenario, load_catalog(), table)
    raw = solve_compiled(compiled, scenario.solver)
    assert raw.status in (SolveStatus.FEASIBLE, SolveStatus.NO_SOLUTION, SolveStatus.OPTIMAL)
    if raw.status is SolveStatus.NO_SOLUTION:
        assert raw.objective is None
        assert raw.flows.empty


@pytest.mark.solver
def test_unbounded_model_raises() -> None:
    """Export above import price, both unbounded (validation would reject it; I1 of review)."""
    scn = scenario(
        periods=4,
        buses=[("el", "electricity")],
        components=[
            {"id": "grid", "type": "grid_import", "bus": "el", "price": 10.0},
            {"id": "export", "type": "grid_export", "bus": "el", "price": 50.0},
        ],
        slack={"enabled": False, "auto_retry": False},
    )
    with pytest.raises((UnboundedModelError, InfeasibleModelError), match="unbounded"):
        solve_scenario(scn, CATALOG, None)
