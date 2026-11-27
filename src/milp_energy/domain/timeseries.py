"""In-memory time-series table: values already in internal units, integer index 0..n-1."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd
from pydantic import BaseModel, ConfigDict


class ColumnMeta(BaseModel):
    """Provenance of one column (stored in ``<name>.meta.yaml``)."""

    model_config = ConfigDict(extra="forbid")

    unit_internal: str
    unit_source: str
    source: str = ""
    imported_at: str = ""
    #: Description of any filling applied on import (e.g. ``"linear: 3 values"``).
    filled: str | None = None


class TimeSeriesMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: UTC ISO timestamp of the first step, if the source had timestamps.
    start_utc: str | None = None
    timezone: str | None = None
    #: Human-readable notes about transformations on import (DST, 29 Feb removal...).
    notes: list[str] = []
    columns: dict[str, ColumnMeta]


@dataclass
class TimeSeriesTable:
    data: pd.DataFrame
    meta: TimeSeriesMeta
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if list(self.data.columns) != list(self.meta.columns):
            raise ValueError("data columns and metadata columns differ")

    @property
    def periods(self) -> int:
        return len(self.data)

    def unit(self, column: str) -> str:
        return self.meta.columns[column].unit_internal
