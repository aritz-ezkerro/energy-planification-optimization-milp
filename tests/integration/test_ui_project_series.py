"""Proyecto (UC-1) and Series (UC-2): api helpers and Streamlit pages (no solver needed)."""

import importlib
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml
from streamlit.testing.v1 import AppTest

from milp_energy import api
from milp_energy.errors import MilpEnergyError, ScenarioValidationError
from milp_energy.viz import heatmap_figure, timeseries_figure

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))


def _csv(hours: int = 8760) -> bytes:
    """Hourly CSV with source units that need conversion (kW, kg/kWh)."""
    frame = pd.DataFrame(
        {
            "hour": np.arange(hours),
            "demand_el [kW]": np.full(hours, 500.0),
            "ef_grid [kg/kWh]": np.full(hours, 0.25),
            "pv_cf [-]": np.zeros(hours),
        }
    )
    return frame.to_csv(index=False).encode("utf-8")


def test_project_info_and_template_scenario(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root, template="building", name="p")
    info = api.project_info(root)
    assert info.name == "p"
    assert info.scale == "building"
    assert [p.name for p in info.scenarios] == ["base.yaml"]
    assert info.scenario_series == {"base.yaml": "timeseries/base.parquet"}
    assert [p.name for p in info.timeseries] == ["base.parquet"]

    path = api.add_template_scenario(root, "district", "variante_a")
    assert path.name == "variante_a.yaml"
    # both templates' synthetic series have the same columns: it reuses timeseries/base.parquet
    assert api.validate_scenario_file(path).errors == []
    with pytest.raises(MilpEnergyError, match="already exists"):
        api.add_template_scenario(root, "district", "variante_a")
    with pytest.raises(MilpEnergyError, match="invalid scenario name"):
        api.add_template_scenario(root, "district", "con espacios")
    with pytest.raises(MilpEnergyError, match="not a project"):
        api.project_info(tmp_path)


def test_template_scenario_creates_missing_series(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    api.create_project(root)
    assert api.list_timeseries(root) == []
    path = api.add_template_scenario(root, "building", "base")
    assert [p.name for p in api.list_timeseries(root)] == ["base.parquet"]
    assert api.validate_scenario_file(path).ok


def test_import_upload_converts_units_and_saves(tmp_path: Path) -> None:
    table, saved = api.import_timeseries_upload(_csv(), "datos.csv")
    assert saved is None
    assert table.unit("demand_el") == "MW"
    assert float(table.data["demand_el"].iloc[0]) == pytest.approx(0.5)
    assert float(table.data["ef_grid"].iloc[0]) == pytest.approx(0.25)  # kg/kWh = t/MWh
    _, saved = api.import_timeseries_upload(
        _csv(), "datos.csv", destination=tmp_path / "timeseries" / "real.parquet"
    )
    assert saved is not None
    assert saved.is_file()
    assert api.load_timeseries_file(saved).meta.columns["demand_el"].unit_source == "kW"


def test_import_upload_reports_all_problems() -> None:
    bad = b"hour,demand_el [kW],price\n0,1,2\n1,x,3\n"
    with pytest.raises(ScenarioValidationError) as info:
        api.import_timeseries_upload(bad, "malo.csv", periods=2)
    assert len(info.value.problems) >= 2
    with pytest.raises(ScenarioValidationError, match=r"\.csv or \.xlsx"):
        api.import_timeseries_upload(b"", "datos.json")


def test_set_scenario_timeseries(tmp_path: Path) -> None:
    root = tmp_path / "p"
    api.create_project(root, template="building")
    scenario = root / "scenarios" / "base.yaml"
    _, saved = api.import_timeseries_upload(
        _csv(), "x.csv", destination=root / "timeseries" / "otra.parquet"
    )
    assert saved is not None
    api.set_scenario_timeseries(scenario, saved)
    data = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    assert data["timeseries"] == "timeseries/otra.parquet"
    # the uploaded table lacks price columns: the scenario is now reported as invalid
    assert not api.validate_scenario_file(scenario).ok
    with pytest.raises(MilpEnergyError, match="not inside the project"):
        api.set_scenario_timeseries(scenario, tmp_path / "fuera.parquet")


def test_timeseries_and_heatmap_figures() -> None:
    values = pd.Series(np.arange(48, dtype=float), name="demand_el")
    fig = timeseries_figure(values, unit="MW", start=24, hours=12)
    assert list(fig.data[0].x) == list(range(24, 36))
    heat = heatmap_figure(values, unit="MW")
    assert np.asarray(heat.data[0].z).shape == (24, 2)  # hours x days
    dark = heatmap_figure(values, unit="MW", dark=True)
    assert dark.data[0].colorscale[0][1] != heat.data[0].colorscale[0][1]


@pytest.fixture
def projects_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(importlib.import_module("ui_state"), "PROJECTS_DIR", tmp_path)
    return tmp_path


def _page(name: str, project: Path | None) -> AppTest:
    at = AppTest.from_file(str(APP / "pages" / name), default_timeout=60)
    if project is not None:
        at.session_state["project"] = str(project)
    return at.run()


def test_project_page_creates_a_project(projects_dir: Path) -> None:
    at = _page("proyecto.py", None)
    assert not at.exception, at.exception
    form_name = next(t for t in at.text_input if "Nombre (carpeta" in t.label)
    form_name.set_value("nuevo")
    template = next(s for s in at.selectbox if s.key == "project_template")
    template.set_value("building")
    next(b for b in at.button if b.label == "Crear proyecto").click().run()
    assert not at.exception, at.exception
    assert (projects_dir / "nuevo" / "scenarios" / "base.yaml").is_file()
    assert at.session_state["project"] == str(projects_dir / "nuevo")
    assert at.subheader[0].value == "nuevo"


def test_project_page_rejects_bad_names(projects_dir: Path) -> None:
    at = _page("proyecto.py", None)
    next(t for t in at.text_input if "Nombre (carpeta" in t.label).set_value("../fuera")
    next(b for b in at.button if b.label == "Crear proyecto").click().run()
    assert any("Nombre no válido" in e.value for e in at.error)
    assert list(projects_dir.iterdir()) == []


def test_series_page_shows_columns(tmp_path: Path, district_raw: dict[str, Any]) -> None:
    root = tmp_path / "p"
    api.create_project(root, template="building")
    at = _page("series.py", root)
    assert not at.exception, at.exception
    assert at.title[0].value == "Series temporales"
    assert any("8760 pasos horarios" in c.value for c in at.caption)
    column = next(s for s in at.selectbox if s.label == "Columna")
    column.set_value("demand_el").run()
    assert not at.exception, at.exception
    assert any("Energía en el horizonte" in c.value for c in at.caption)
