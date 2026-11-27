"""Time-series import (CSV/Excel) and Parquet storage (docs/DATA_SCHEMA.md §4)."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd
import yaml

from milp_energy.domain import ColumnMeta, TimeSeriesMeta, TimeSeriesTable
from milp_energy.errors import ScenarioValidationError, UnitError
from milp_energy.units import internal_unit_for_series, to_internal

HOURS_PER_YEAR = 8760
HOURS_LEAP_YEAR = 8784
#: 0-based hour index of 29 February 00:00 in a leap year starting on 1 January.
_FEB29_FIRST_HOUR = 59 * 24
_HEADER = re.compile(r"^\s*(?P<name>[A-Za-z][A-Za-z0-9_\-]*)\s*\[(?P<unit>[^\]]*)\]\s*$")
_MAX_LISTED = 10

FillMethod = Literal["none", "linear"]


def import_timeseries(
    source: Path,
    *,
    timezone: str | None = None,
    sep: str = ",",
    decimal: str = ".",
    sheet: str | int | None = None,
    fill: FillMethod = "none",
    periods: int = HOURS_PER_YEAR,
    source_label: str = "",
) -> TimeSeriesTable:
    """Read a CSV/Excel file and return a table in internal units with index 0..periods-1.

    The first column is ``timestamp`` (ISO 8601 with offset/UTC, or naive + ``timezone``) or
    ``hour`` (0..n-1). Other columns are named ``<name> [<unit>]``.
    """
    raw = _read_table(source, sep=sep, decimal=decimal, sheet=sheet)
    problems: list[str] = []
    notes: list[str] = []
    if raw.shape[1] < 2:
        raise ScenarioValidationError(
            [f"{source.name}: expected an index column and at least one data column"]
        )

    index_name = str(raw.columns[0]).strip().lower()
    start_utc: str | None = None
    keep: pd.Series
    if index_name == "timestamp":
        keep, start_utc = _check_timestamps(raw.iloc[:, 0], timezone, periods, problems, notes)
    elif index_name == "hour":
        keep = _check_hours(raw.iloc[:, 0], periods, problems, notes)
    else:
        raise ScenarioValidationError(
            [f"{source.name}: first column must be 'timestamp' or 'hour', got '{raw.columns[0]}'"]
        )

    columns: dict[str, pd.Series] = {}
    meta: dict[str, ColumnMeta] = {}
    imported_at = date.today().isoformat()
    for header in raw.columns[1:]:
        parsed = _parse_header(str(header), problems)
        if parsed is None:
            continue
        name, unit = parsed
        if name in columns:
            problems.append(f"column '{name}': duplicated")
            continue
        values = _numeric(raw[header], name, problems)
        if values is None:
            continue
        values = values[keep.to_numpy()].reset_index(drop=True) if len(keep) else values
        filled = _handle_missing(values, name, fill, problems)
        try:
            internal = internal_unit_for_series(unit)
            offset = to_internal(0.0, unit, internal)
            scale = to_internal(1.0, unit, internal) - offset
        except UnitError as exc:
            problems.append(f"column '{name}': {exc}")
            continue
        columns[name] = filled.series * scale + offset
        meta[name] = ColumnMeta(
            unit_internal=internal,
            unit_source=unit.strip() or "-",
            source=source_label or source.name,
            imported_at=imported_at,
            filled=filled.note,
        )

    if problems:
        raise ScenarioValidationError([f"{source.name}: {p}" for p in problems])

    data = pd.DataFrame(columns)
    data.index = pd.RangeIndex(len(data))
    return TimeSeriesTable(
        data=data,
        meta=TimeSeriesMeta(start_utc=start_utc, timezone=timezone, notes=notes, columns=meta),
    )


def save_timeseries(table: TimeSeriesTable, path: Path) -> Path:
    """Write ``<name>.parquet`` and ``<name>.meta.yaml``. Returns the parquet path."""
    parquet = path.with_suffix(".parquet")
    parquet.parent.mkdir(parents=True, exist_ok=True)
    table.data.reset_index(drop=True).to_parquet(parquet, index=False)
    _meta_path(parquet).write_text(
        yaml.safe_dump(table.meta.model_dump(), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )
    return parquet


def load_timeseries(path: Path) -> TimeSeriesTable:
    """Load a table written by :func:`save_timeseries`."""
    meta_path = _meta_path(path)
    if not meta_path.is_file():
        raise ScenarioValidationError([f"timeseries: metadata file not found: {meta_path}"])
    data = pd.read_parquet(path)
    data.index = pd.RangeIndex(len(data))
    meta = TimeSeriesMeta.model_validate(yaml.safe_load(meta_path.read_text(encoding="utf-8")))
    if list(data.columns) != list(meta.columns):
        raise ScenarioValidationError(
            [f"timeseries: columns of {path.name} and {meta_path.name} do not match"]
        )
    return TimeSeriesTable(data=data, meta=meta)


# --- helpers -------------------------------------------------------------------------------


def _meta_path(parquet: Path) -> Path:
    return parquet.with_name(parquet.stem + ".meta.yaml")


def _read_table(source: Path, *, sep: str, decimal: str, sheet: str | int | None) -> pd.DataFrame:
    if not source.is_file():
        raise ScenarioValidationError([f"file not found: {source}"])
    suffix = source.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(source, sep=sep, decimal=decimal, encoding="utf-8-sig")
    if suffix in (".xlsx", ".xlsm"):
        return pd.read_excel(source, sheet_name=0 if sheet is None else sheet)
    raise ScenarioValidationError([f"{source.name}: unsupported format (use .csv or .xlsx)"])


def _check_timestamps(
    col: pd.Series,
    timezone: str | None,
    periods: int,
    problems: list[str],
    notes: list[str],
) -> tuple[pd.Series, str | None]:
    """Return a boolean mask of rows to keep and the UTC start, appending problems/notes."""
    as_text = col.astype(str)
    naive = not as_text.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True).any()
    try:
        if naive:
            if timezone is None:
                problems.append(
                    "timestamps have no UTC offset; pass a timezone (e.g. Europe/Madrid) "
                    "or use ISO 8601 with offset"
                )
                return pd.Series(dtype=bool), None
            local = pd.to_datetime(col).dt.tz_localize(
                timezone, ambiguous="infer", nonexistent="raise"
            )
            utc = local.dt.tz_convert("UTC")
            notes.append(f"naive timestamps localised to {timezone} (DST inferred)")
        else:
            utc = pd.to_datetime(col, utc=True)
    except (ValueError, TypeError) as exc:
        problems.append(f"cannot interpret timestamps: {exc}")
        return pd.Series(dtype=bool), None

    diffs = utc.diff().iloc[1:]
    irregular = diffs[diffs != pd.Timedelta(hours=1)]
    if not irregular.empty:
        rows = ", ".join(str(int(i) + 2) for i in irregular.index[:_MAX_LISTED])
        problems.append(f"timestamps must be consecutive hours; irregular step at file rows {rows}")
        return pd.Series(dtype=bool), None

    keep = pd.Series(True, index=col.index)
    if len(col) == HOURS_LEAP_YEAR and periods == HOURS_PER_YEAR:
        local_dates = utc.dt.tz_convert(timezone or "UTC")
        keep = ~((local_dates.dt.month == 2) & (local_dates.dt.day == 29))
        notes.append("leap year: 29 February removed (P-LEAP)")
    if int(keep.sum()) != periods:
        problems.append(f"expected {periods} hourly values, got {len(col)}")
    start = utc[keep].iloc[0] if keep.any() else None
    return keep, (start.isoformat() if start is not None else None)


def _check_hours(col: pd.Series, periods: int, problems: list[str], notes: list[str]) -> pd.Series:
    hours = pd.to_numeric(col, errors="coerce")
    expected = pd.Series(range(len(col)), index=col.index)
    if hours.isna().any() or not (hours == expected).all():
        problems.append("column 'hour' must be the consecutive integers 0, 1, 2, ...")
        return pd.Series(dtype=bool)
    keep = pd.Series(True, index=col.index)
    if len(col) == HOURS_LEAP_YEAR and periods == HOURS_PER_YEAR:
        keep.iloc[_FEB29_FIRST_HOUR : _FEB29_FIRST_HOUR + 24] = False
        notes.append("8784 values: hours 1416-1439 (29 February) removed (P-LEAP)")
    if int(keep.sum()) != periods:
        problems.append(f"expected {periods} hourly values, got {len(col)}")
    return keep


def _parse_header(header: str, problems: list[str]) -> tuple[str, str] | None:
    match = _HEADER.match(header)
    if match is None:
        problems.append(
            f"column header '{header}' must look like 'name [unit]' (use [-] if dimensionless)"
        )
        return None
    return match["name"], match["unit"]


def _numeric(col: pd.Series, name: str, problems: list[str]) -> pd.Series | None:
    values = pd.to_numeric(col, errors="coerce")
    bad = values.isna() & col.notna()
    if bad.any():
        rows = ", ".join(str(int(i) + 2) for i in bad[bad].index[:_MAX_LISTED])
        problems.append(f"column '{name}': non-numeric values at file rows {rows}")
        return None
    return values.astype(float)


class _Filled:
    def __init__(self, series: pd.Series, note: str | None) -> None:
        self.series = series
        self.note = note


def _handle_missing(values: pd.Series, name: str, fill: FillMethod, problems: list[str]) -> _Filled:
    missing = values.isna()
    if not missing.any():
        return _Filled(values, None)
    if fill == "linear" and not missing.all():
        return _Filled(
            values.interpolate(method="linear", limit_direction="both"),
            f"linear: {int(missing.sum())} values",
        )
    steps = ", ".join(str(int(i)) for i in missing[missing].index[:_MAX_LISTED])
    problems.append(
        f"column '{name}': {int(missing.sum())} missing values (steps {steps}); "
        "fix the data or import with fill='linear'"
    )
    return _Filled(values, None)
