"""Run status when the solver stops before reaching the target gap (succeeded_suboptimal)."""

import pytest

from milp_energy.api import gap_target_met
from milp_energy.cli import EXIT_CODES
from milp_energy.jobs import RunStatus
from milp_energy.solve import RawResults, SolveStatus


def _raw(status: SolveStatus, gap: float | None) -> RawResults:
    return RawResults(
        status=status,
        termination_condition="maxTimeLimit" if status is SolveStatus.FEASIBLE else "optimal",
        solver="highs",
        objective=1.0,
        best_bound=0.98,
        gap=gap,
        solve_seconds=1.0,
        periods=1,
        dt_h=1.0,
        annual_weight=1 / 8760,
        slack_enabled=False,
    )


@pytest.mark.parametrize(
    ("status", "gap", "met"),
    [
        (SolveStatus.OPTIMAL, None, True),
        (SolveStatus.OPTIMAL, 0.02, True),  # optimal within the solver's own tolerance
        (SolveStatus.FEASIBLE, 0.009, True),
        (SolveStatus.FEASIBLE, 0.01, True),
        (SolveStatus.FEASIBLE, 0.0176, False),
        (SolveStatus.FEASIBLE, None, False),
    ],
)
def test_gap_target_met(status: SolveStatus, gap: float | None, met: bool) -> None:
    assert gap_target_met(_raw(status, gap), 0.01) is met


def test_suboptimal_status_is_finished_and_has_its_own_exit_code() -> None:
    assert RunStatus.SUCCEEDED_SUBOPTIMAL.finished
    assert EXIT_CODES[RunStatus.SUCCEEDED_SUBOPTIMAL] == 6
    assert len(set(EXIT_CODES.values())) == len(EXIT_CODES)
