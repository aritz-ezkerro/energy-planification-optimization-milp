"""RC-10: start-up costs and prorated max_startups (O-START, C-OP-NC-3). VALIDATION_PLAN §3."""

import numpy as np
import pytest

from tests.reference_cases.helpers import flow, scenario, solve, table

HOURS = 48
GAS = 30.0
STARTUP = 10.0
ETA_A, ETA_B = 0.9, 0.5
# 1 MW of heat during hours 0-5, 12-17, 24-29, 36-41 (4 blocks of 6 h), 0 otherwise.
DEMAND = np.where((np.arange(HOURS) // 6) % 2 == 0, 1.0, 0.0)
BLOCK_COST_A = 6 * GAS / ETA_A + STARTUP  # 210 EUR
BLOCK_COST_B = 6 * GAS / ETA_B  # 360 EUR

BOILER = {"type": "boiler", "input": "gas", "output": "heat", "technology": "gas_boiler"}


def _case(max_startups: int | None) -> tuple[float, np.ndarray, np.ndarray]:
    operation: dict[str, object] = {"nonconvex": True, "min_load": 0.5, "startup_cost": STARTUP}
    if max_startups is not None:
        operation["max_startups"] = max_startups
    scn = scenario(
        periods=HOURS,
        buses=[("gas", "natural_gas"), ("heat", "heat_lt")],
        components=[
            {"id": "gas_supply", "type": "commodity", "bus": "gas", "price": GAS},
            {
                **BOILER,
                "id": "a",
                "capacity": {"existing": 1.0},
                "operation": operation,
                "overrides": {"efficiency": ETA_A, "vom": "0 EUR/MWh"},
            },
            {
                **BOILER,
                "id": "b",
                "capacity": {"existing": 1.0},
                "overrides": {"efficiency": ETA_B, "vom": "0 EUR/MWh"},
            },
            {"id": "load", "type": "demand", "bus": "heat", "profile": "ts:heat"},
        ],
        timeseries=True,
    )
    raw = solve(scn, table({"heat": (DEMAND, "MW")}))
    assert raw.objective is not None
    return raw.objective, raw.startups["a->heat"].to_numpy(), flow(raw, "b->heat")


@pytest.mark.solver
def test_rc10_one_startup_per_block() -> None:
    """A cannot stay on in the empty hours (min_load 0.5, no heat sink), so it starts 4 times.

    The unit is off before t = 0 (u_{-1} = 0), so the first block also counts a start.
    Cost = 4 * (6 h * 30 / 0.9 + 10) = 840 EUR. 730 starts/a * 48/8760 = 4 allowed.
    """
    for max_startups in (None, 730):
        cost, startups, backup = _case(max_startups)
        assert startups.sum() == 4
        assert startups[[0, 12, 24, 36]].tolist() == [1, 1, 1, 1]
        assert backup.sum() == pytest.approx(0.0, abs=1e-9)
        assert cost == pytest.approx(4 * BLOCK_COST_A, rel=1e-9)


@pytest.mark.solver
def test_rc10_max_startups_is_prorated() -> None:
    """547 starts/a over 48 h -> ceil(547 * 48/8760) = ceil(2.997) = 3 starts allowed.

    One block is served by the backup boiler B: cost = 3 * 210 + 360 = 990 EUR.
    """
    cost, startups, backup = _case(547)
    assert startups.sum() == 3
    assert backup.sum() == pytest.approx(6.0, abs=1e-9)
    assert cost == pytest.approx(3 * BLOCK_COST_A + BLOCK_COST_B, rel=1e-9)
