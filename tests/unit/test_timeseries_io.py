from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from milp_energy.errors import ScenarioValidationError
from milp_energy.io import import_timeseries, load_timeseries, save_timeseries


def write_csv(path: Path, frame: pd.DataFrame, **kwargs: object) -> Path:
    frame.to_csv(path, index=False, encoding="utf-8", **kwargs)  # type: ignore[call-overload]
    return path


def hourly(n: int, **columns: object) -> pd.DataFrame:
    return pd.DataFrame({"hour": range(n), **columns})


def test_hour_index_and_unit_conversion(tmp_path: Path) -> None:
    n = 48
    src = write_csv(
        tmp_path / "in.csv",
        hourly(
            n,
            **{
                "demand_el [kW]": np.full(n, 1500.0),
                "price [EUR/kWh]": np.full(n, 0.1),
                "ef_grid [kg/kWh]": np.full(n, 0.25),
                "pv_cf [-]": np.full(n, 0.5),
                "t_ambient [degF]": np.full(n, 212.0),
            },
        ),
    )
    table = import_timeseries(src, periods=n)
    assert table.periods == n
    assert list(table.data.index) == list(range(n))
    assert table.data["demand_el"].iloc[0] == pytest.approx(1.5)
    assert table.data["price"].iloc[0] == pytest.approx(100.0)
    assert table.data["ef_grid"].iloc[0] == pytest.approx(0.25)
    assert table.data["t_ambient"].iloc[0] == pytest.approx(100.0)
    assert table.meta.columns["demand_el"].unit_internal == "MW"
    assert table.meta.columns["demand_el"].unit_source == "kW"
    assert table.meta.columns["pv_cf"].unit_internal == "-"
    assert table.meta.start_utc is None


def test_utc_timestamps(tmp_path: Path) -> None:
    stamps = pd.date_range("2025-01-01", periods=24, freq="h", tz="UTC")
    frame = pd.DataFrame(
        {"timestamp": stamps.strftime("%Y-%m-%dT%H:%M:%SZ"), "x [MW]": np.ones(24)}
    )
    table = import_timeseries(write_csv(tmp_path / "in.csv", frame), periods=24)
    assert table.meta.start_utc == "2025-01-01T00:00:00+00:00"


def test_mixed_offsets_across_dst(tmp_path: Path) -> None:
    stamps = pd.date_range("2025-03-29 12:00", periods=48, freq="h", tz="Europe/Madrid")
    frame = pd.DataFrame({"timestamp": stamps.map(pd.Timestamp.isoformat), "x [MW]": np.ones(48)})
    table = import_timeseries(write_csv(tmp_path / "in.csv", frame), periods=48)
    assert table.periods == 48


@pytest.mark.parametrize("start", ["2025-03-29 12:00", "2025-10-25 12:00"])
def test_naive_local_timestamps_with_dst(tmp_path: Path, start: str) -> None:
    local = pd.date_range(start, periods=48, freq="h", tz="Europe/Madrid").tz_localize(None)
    frame = pd.DataFrame({"timestamp": local.strftime("%Y-%m-%d %H:%M"), "x [MW]": np.ones(48)})
    src = write_csv(tmp_path / "in.csv", frame)

    with pytest.raises(ScenarioValidationError, match="no UTC offset"):
        import_timeseries(src, periods=48)

    table = import_timeseries(src, periods=48, timezone="Europe/Madrid")
    assert table.periods == 48
    assert any("DST" in note for note in table.meta.notes)


def test_irregular_timestamps(tmp_path: Path) -> None:
    stamps = list(pd.date_range("2025-01-01", periods=24, freq="h", tz="UTC"))
    stamps[10] = stamps[10] + pd.Timedelta(minutes=30)
    frame = pd.DataFrame({"timestamp": [s.isoformat() for s in stamps], "x [MW]": np.ones(24)})
    with pytest.raises(ScenarioValidationError, match="consecutive hours"):
        import_timeseries(write_csv(tmp_path / "in.csv", frame), periods=24)


def test_wrong_length(tmp_path: Path) -> None:
    src = write_csv(tmp_path / "in.csv", hourly(10, **{"x [MW]": np.ones(10)}))
    with pytest.raises(ScenarioValidationError, match="expected 8760 hourly values, got 10"):
        import_timeseries(src)


def test_leap_year_hour_index(tmp_path: Path) -> None:
    values = np.arange(8784, dtype=float)
    src = write_csv(tmp_path / "in.csv", hourly(8784, **{"x [MW]": values}))
    table = import_timeseries(src)
    assert table.periods == 8760
    # 29 February (hours 1416-1439) removed: hour 1415 is followed by hour 1440.
    assert table.data["x"].iloc[1415] == 1415.0
    assert table.data["x"].iloc[1416] == 1440.0
    assert any("P-LEAP" in note for note in table.meta.notes)


def test_leap_year_timestamps(tmp_path: Path) -> None:
    stamps = pd.date_range("2024-01-01", periods=8784, freq="h", tz="UTC")
    frame = pd.DataFrame(
        {"timestamp": stamps.strftime("%Y-%m-%dT%H:%M:%SZ"), "x [MW]": stamps.month.to_numpy()}
    )
    table = import_timeseries(write_csv(tmp_path / "in.csv", frame))
    assert table.periods == 8760
    assert table.data["x"].iloc[59 * 24 - 1] == 2  # 28 Feb 23:00
    assert table.data["x"].iloc[59 * 24] == 3  # 1 Mar 00:00


def test_missing_values_error_and_linear_fill(tmp_path: Path) -> None:
    values = np.ones(24)
    values[[3, 4]] = np.nan
    values[5] = 3.0
    src = write_csv(tmp_path / "in.csv", hourly(24, **{"x [MW]": values}))
    with pytest.raises(ScenarioValidationError, match=r"2 missing values \(steps 3, 4\)"):
        import_timeseries(src, periods=24)
    table = import_timeseries(src, periods=24, fill="linear")
    assert table.data["x"].iloc[3] == pytest.approx(1 + 2 / 3)
    assert table.meta.columns["x"].filled == "linear: 2 values"


def test_non_numeric_values(tmp_path: Path) -> None:
    src = write_csv(tmp_path / "in.csv", hourly(3, **{"x [MW]": ["1", "dos", "3"]}))
    with pytest.raises(ScenarioValidationError, match="non-numeric values at file rows 3"):
        import_timeseries(src, periods=3)


@pytest.mark.parametrize(
    ("columns", "message"),
    [
        ({"x": [1.0]}, "must look like 'name \\[unit\\]'"),
        ({"x [MW]": [1.0], "x [kW]": [1.0]}, "duplicated"),
        ({"x [EUR]": [1.0]}, "not valid for a time series"),
        ({"x [parsecs_per_banana]": [1.0]}, "Unknown unit"),
    ],
)
def test_header_problems(tmp_path: Path, columns: dict[str, list[float]], message: str) -> None:
    frame = pd.DataFrame({"hour": [0]})
    for name, values in columns.items():
        frame[name] = values
    src = write_csv(tmp_path / "in.csv", frame)
    with pytest.raises(ScenarioValidationError, match=message):
        import_timeseries(src, periods=1)


def test_structural_errors(tmp_path: Path) -> None:
    with pytest.raises(ScenarioValidationError, match="file not found"):
        import_timeseries(tmp_path / "missing.csv")
    (tmp_path / "data.txt").write_text("hour,x [MW]\n0,1\n", encoding="utf-8")
    with pytest.raises(ScenarioValidationError, match="unsupported format"):
        import_timeseries(tmp_path / "data.txt")
    only_index = write_csv(tmp_path / "a.csv", pd.DataFrame({"hour": [0]}))
    with pytest.raises(ScenarioValidationError, match="at least one data column"):
        import_timeseries(only_index, periods=1)
    wrong_index = write_csv(tmp_path / "b.csv", pd.DataFrame({"t": [0], "x [MW]": [1]}))
    with pytest.raises(ScenarioValidationError, match="'timestamp' or 'hour'"):
        import_timeseries(wrong_index, periods=1)
    bad_hours = write_csv(tmp_path / "c.csv", pd.DataFrame({"hour": [0, 2], "x [MW]": [1, 1]}))
    with pytest.raises(ScenarioValidationError, match="consecutive integers"):
        import_timeseries(bad_hours, periods=2)
    bad_stamp = write_csv(
        tmp_path / "d.csv", pd.DataFrame({"timestamp": ["yesterday"], "x [MW]": [1]})
    )
    with pytest.raises(ScenarioValidationError, match="cannot interpret timestamps"):
        import_timeseries(bad_stamp, periods=1, timezone="UTC")


def test_european_csv_format(tmp_path: Path) -> None:
    src = tmp_path / "eu.csv"
    src.write_text("hour;x [kW]\n0;1,5\n1;2,5\n", encoding="utf-8")
    table = import_timeseries(src, sep=";", decimal=",", periods=2)
    assert table.data["x"].tolist() == pytest.approx([0.0015, 0.0025])


def test_excel_import(tmp_path: Path) -> None:
    src = tmp_path / "in.xlsx"
    hourly(24, **{"x [kW]": np.full(24, 500.0)}).to_excel(src, index=False, sheet_name="datos")
    table = import_timeseries(src, sheet="datos", periods=24)
    assert table.data["x"].iloc[0] == pytest.approx(0.5)


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    src = write_csv(tmp_path / "in.csv", hourly(24, **{"x [kW]": np.arange(24.0)}))
    table = import_timeseries(src, periods=24, source_label="contador 2024")
    parquet = save_timeseries(table, tmp_path / "out" / "base")
    assert parquet.name == "base.parquet"
    assert (tmp_path / "out" / "base.meta.yaml").is_file()
    loaded = load_timeseries(parquet)
    pd.testing.assert_frame_equal(loaded.data, table.data)
    assert loaded.meta == table.meta
    assert loaded.meta.columns["x"].source == "contador 2024"


def test_load_errors(tmp_path: Path) -> None:
    pd.DataFrame({"x": [1.0]}).to_parquet(tmp_path / "a.parquet")
    with pytest.raises(ScenarioValidationError, match="metadata file not found"):
        load_timeseries(tmp_path / "a.parquet")
    (tmp_path / "a.meta.yaml").write_text(
        "columns:\n  y: {unit_internal: MW, unit_source: kW}\n", encoding="utf-8"
    )
    with pytest.raises(ScenarioValidationError, match="do not match"):
        load_timeseries(tmp_path / "a.parquet")
