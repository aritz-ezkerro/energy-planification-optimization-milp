"""Pre-solve computations that do not need oemof (docs/MATH_FORMULATION.md §6)."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from milp_energy.domain import SeriesRef, TimeSeriesTable

FloatArray = npt.NDArray[np.float64]
HOURS_PER_YEAR = 8760.0
KELVIN_OFFSET = 273.15


def as_array(value: float | SeriesRef, table: TimeSeriesTable | None, periods: int) -> FloatArray:
    """Broadcast a constant or resolve a ``ts:`` reference to an array of ``periods`` values."""
    if isinstance(value, SeriesRef):
        if table is None:
            raise ValueError(f"series '{value.column}' requested but no time-series table given")
        values = table.data[value.column].to_numpy(dtype=np.float64)
        if len(values) != periods:
            raise ValueError(
                f"series '{value.column}' has {len(values)} values, expected {periods}"
            )
        return values
    return np.full(periods, float(value), dtype=np.float64)


def carnot_cop(
    ambient: FloatArray,
    *,
    sink_temperature: float,
    carnot_efficiency: float,
    cop_max: float,
) -> FloatArray:
    """P-COP: COP_t = eta_q * (T_sink + 273.15) / (T_sink - T_src,t), clipped to [1, COP_max].

    Temperatures in degC. When the source is at or above the sink temperature the COP is COP_max.
    """
    lift = sink_temperature - ambient
    with np.errstate(divide="ignore", invalid="ignore"):
        cop = carnot_efficiency * (sink_temperature + KELVIN_OFFSET) / lift
    cop = np.where(lift <= 0, cop_max, cop)
    return np.clip(cop, 1.0, cop_max)


def annual_weight(periods: int, dt_h: float) -> float:
    """W-PRORATE: share of a year covered by the horizon; annual terms are scaled by it."""
    return periods * dt_h / HOURS_PER_YEAR
