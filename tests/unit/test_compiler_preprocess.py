import numpy as np
import pytest

from milp_energy.compiler import annual_weight, as_array, carnot_cop
from milp_energy.domain import SeriesRef
from tests.conftest import make_table


def test_as_array_constant_and_series() -> None:
    table = make_table(4)
    assert as_array(2.5, None, 3).tolist() == [2.5, 2.5, 2.5]
    ref = SeriesRef(column="demand_el", unit="MW")
    assert as_array(ref, table, 4).tolist() == table.data["demand_el"].tolist()
    with pytest.raises(ValueError, match="no time-series table"):
        as_array(ref, None, 4)
    with pytest.raises(ValueError, match="expected 5"):
        as_array(ref, table, 5)


def test_carnot_cop() -> None:
    ambient = np.array([-10.0, 7.0, 35.0, 60.0])
    cop = carnot_cop(ambient, sink_temperature=55.0, carnot_efficiency=0.45, cop_max=6.0)
    expected_7 = 0.45 * (55 + 273.15) / (55 - 7)
    assert cop[1] == pytest.approx(expected_7)
    assert cop[0] == pytest.approx(0.45 * 328.15 / 65)
    assert cop[2] == pytest.approx(6.0)  # 0.45*328.15/20 = 7.4 -> clipped to COP_max
    assert cop[3] == pytest.approx(6.0)  # source above sink -> COP_max
    low = carnot_cop(np.array([-200.0]), sink_temperature=55.0, carnot_efficiency=0.1, cop_max=6)
    assert low[0] == pytest.approx(1.0)  # clipped to 1


def test_annual_weight() -> None:
    assert annual_weight(8760, 1.0) == 1.0
    assert annual_weight(48, 1.0) == pytest.approx(48 / 8760)
