from pathlib import Path
from typing import Any

import pytest
import yaml

from milp_energy.catalog import default_catalog_path
from milp_energy.domain import TimeSeriesTable
from milp_energy.errors import ScenarioValidationError
from milp_energy.io import dump_scenario, find_project_root, load_bundle, load_scenario
from tests.conftest import PERIODS, write_project


def test_load_bundle(project_scenario: Path) -> None:
    bundle = load_bundle(project_scenario)
    assert bundle.scenario.name == "district_test"
    assert bundle.project_root == project_scenario.parent.parent.resolve()
    assert bundle.timeseries is not None
    assert bundle.timeseries.periods == PERIODS
    assert "pv_rooftop" in bundle.catalog.technologies


def test_project_root_detection(tmp_path: Path) -> None:
    loose = tmp_path / "loose" / "s.yaml"
    loose.parent.mkdir()
    assert find_project_root(loose) == loose.parent.resolve()
    (tmp_path / "project.yaml").write_text("name: p\n", encoding="utf-8")
    nested = tmp_path / "scenarios" / "variants" / "v.yaml"
    assert find_project_root(nested) == tmp_path.resolve()


def test_custom_catalog_relative_to_project(
    tmp_path: Path, district_raw: dict[str, Any], table: TimeSeriesTable
) -> None:
    (tmp_path / "catalog").mkdir()
    (tmp_path / "catalog" / "mine.yaml").write_text(
        default_catalog_path().read_text(encoding="utf-8"), encoding="utf-8"
    )
    district_raw["catalog"] = "catalog/mine.yaml"
    bundle = load_bundle(write_project(tmp_path, district_raw, table))
    assert "li_ion" in bundle.catalog.technologies


def test_missing_timeseries_file(tmp_path: Path, district_raw: dict[str, Any]) -> None:
    with pytest.raises(ScenarioValidationError, match="timeseries: file not found"):
        load_bundle(write_project(tmp_path, district_raw, None))


def test_error_messages_name_components(tmp_path: Path, district_raw: dict[str, Any]) -> None:
    district_raw["components"][4]["capacity"] = {"invest": True}
    district_raw["components"][0]["max_power"] = 5
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump(district_raw), encoding="utf-8")
    with pytest.raises(ScenarioValidationError) as info:
        load_scenario(path)
    problems = info.value.problems
    assert any(p.startswith("components[hp].capacity:") and "'max'" in p for p in problems)
    assert any(
        p.startswith("components[grid_import].max_power:") and "explicit unit" in p
        for p in problems
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [("a: [1, 2", "invalid YAML"), ("- 1\n- 2\n", "must be a mapping")],
)
def test_malformed_files(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "s.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ScenarioValidationError, match=message):
        load_scenario(path)


def test_missing_scenario_file(tmp_path: Path) -> None:
    with pytest.raises(ScenarioValidationError, match="scenario file not found"):
        load_scenario(tmp_path / "nope.yaml")


def test_dump_and_reload(tmp_path: Path, project_scenario: Path) -> None:
    original = load_scenario(project_scenario)
    out = tmp_path / "copy" / "resolved.yaml"
    dump_scenario(original, out)
    assert load_scenario(out) == original
    text = out.read_text(encoding="utf-8")
    assert "ts:price_import" in text
    assert "0.2 MW" in text
