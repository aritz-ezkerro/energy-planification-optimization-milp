"""Escenario page (UC-3, UC-4): api helpers, topology graph and the Streamlit page (AppTest)."""

import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from streamlit.testing.v1 import AppTest

from milp_energy import api
from milp_energy.domain import Scenario
from milp_energy.viz import topology_dot

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))
STRICT = {"strict_units": True}


@pytest.fixture
def scenario_path(tmp_path: Path) -> Path:
    api.create_project(tmp_path / "p", template="building")
    return tmp_path / "p" / "scenarios" / "base.yaml"


def _yaml(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def test_component_fields_follow_the_schema() -> None:
    assert api.COMPONENT_FIELDS["heat_pump"][:3] == ["id", "description", "technology"]
    assert "cop" in api.COMPONENT_FIELDS["heat_pump"]
    assert "capacity" not in api.COMPONENT_FIELDS["demand"]
    assert api.COMPONENT_CATEGORY["chp"] == "chp"
    assert "grid_import" not in api.COMPONENT_CATEGORY
    assert api.CARRIERS == ["electricity", "heat_lt", "cold", "natural_gas"]


@pytest.mark.parametrize("kind", list(api.COMPONENT_FIELDS))
def test_default_component_passes_the_schema(scenario_path: Path, kind: str) -> None:
    raw = api.load_scenario_raw(scenario_path)
    techs = api.catalog_for_scenario(scenario_path)
    component = api.default_component(kind, f"new_{kind}", ["el", "heat"], techs)
    raw["components"].append(component)
    Scenario.model_validate(raw, context=STRICT)  # raises if the defaults break the schema


def test_default_component_errors(scenario_path: Path) -> None:
    techs = api.catalog_for_scenario(scenario_path)
    with pytest.raises(api.MilpEnergyError, match="add a bus"):
        api.default_component("demand", "d", [], techs)
    with pytest.raises(api.MilpEnergyError, match="unknown component type"):
        api.default_component("nuclear", "n", ["el"], techs)
    with pytest.raises(api.MilpEnergyError, match="no technology of category"):
        api.default_component("chp", "c", ["el"], {})


def test_save_scenario_raw(scenario_path: Path) -> None:
    raw = api.load_scenario_raw(scenario_path)
    before = scenario_path.read_text(encoding="utf-8")
    bad = {**raw, "economics": {"co2_price": "abc"}}
    saved, report = api.save_scenario_raw(scenario_path, bad)
    assert not saved
    assert report.errors
    assert scenario_path.read_text(encoding="utf-8") == before  # untouched
    raw["components"][0]["bus"] = "nowhere"  # schema-valid, semantically wrong
    saved, report = api.save_scenario_raw(scenario_path, raw)
    assert saved
    assert any("nowhere" in e for e in report.errors)
    assert _yaml(scenario_path)["components"][0]["bus"] == "nowhere"


def test_topology_dot(scenario_path: Path) -> None:
    dot = topology_dot(api.load_scenario_raw(scenario_path))
    assert dot.startswith("digraph scenario {")
    assert '"comp:pv" -> "bus:el"' in dot
    assert '"bus:el" -> "comp:demand_el"' in dot
    assert '"bus:el" -> "comp:battery"' in dot and "dir=both" in dot
    assert '"bus:gas" -> "comp:boiler"' in dot
    assert '"comp:boiler" -> "bus:heat"' in dot
    assert "\n(electricity)" not in dot  # labels use DOT escapes, not raw line breaks
    assert topology_dot({}).endswith("}")  # tolerant of an empty scenario


# --- the page --------------------------------------------------------------------------------


def _page(scenario_path: Path) -> AppTest:
    at = AppTest.from_file(str(APP / "pages" / "escenario.py"), default_timeout=60)
    at.session_state["project"] = str(scenario_path.parents[1])
    return at.run()


def _by_key(widgets: Any, suffix: str) -> Any:
    return next(w for w in widgets if w.key and w.key.endswith(suffix))


def _button(at: AppTest, label: str, nth: int = 0) -> Any:
    return [b for b in at.button if b.label == label][nth]


def test_page_renders_and_saves_general_data(scenario_path: Path) -> None:
    at = _page(scenario_path)
    assert not at.exception, at.exception
    assert any("Paso completo" in s.value for s in at.success)
    next(t for t in at.text_input if t.label.startswith("Tope anual de CO₂")).set_value("50 t")
    _button(at, "Guardar datos generales").click().run()
    assert not at.exception, at.exception
    assert _yaml(scenario_path)["constraints"]["co2_cap"] == "50 t"
    assert any("Guardado (datos generales)" in s.value for s in at.success)


def test_page_reports_schema_errors_without_saving(scenario_path: Path) -> None:
    before = scenario_path.read_text(encoding="utf-8")
    at = _page(scenario_path)
    next(t for t in at.text_input if t.label == "Precio del CO₂").set_value("muy caro")
    _button(at, "Guardar datos generales").click().run()
    assert any("No se ha guardado" in e.value for e in at.error)
    assert scenario_path.read_text(encoding="utf-8") == before


def test_diagram_adds_connects_edits_and_deletes_blocks(scenario_path: Path) -> None:
    """Buses, components and topology are edited in the Diagrama tab (manual controls)."""
    at = _page(scenario_path)
    next(s for s in at.selectbox if s.label == "Añadir bloque").set_value("electric_heater")
    _button(at, "Añadir").click().run()
    assert not at.exception, at.exception
    for source, target in [("el", "resistencia"), ("resistencia", "heat")]:
        next(s for s in at.selectbox if s.label == "Conectar desde").set_value(source)
        next(s for s in at.selectbox if s.label == "hasta").set_value(target)
        _button(at, "Conectar").click().run()
        assert not at.exception, at.exception
    heater = next(c for c in _yaml(scenario_path)["components"] if c["id"] == "resistencia")
    assert (heater["input"], heater["output"]) == ("el", "heat")

    # edit: maximum new capacity of the heat pump, selected in the diagram
    at.session_state["diagram_selected"] = "hp"
    at.run()
    _by_key(at.text_input, "cap.max").set_value("80 kW")
    _button(at, "Guardar bloque").click().run()
    assert not at.exception, at.exception
    hp = next(c for c in _yaml(scenario_path)["components"] if c["id"] == "hp")
    assert hp["capacity"]["max"] == "80 kW"
    assert (hp["input"], hp["output"]) == ("el", "heat")

    # a wrong connection is refused with the reason
    next(s for s in at.selectbox if s.label == "Conectar desde").set_value("gas")
    next(s for s in at.selectbox if s.label == "hasta").set_value("hp")
    _button(at, "Conectar").click().run()
    assert any("No se puede conectar" in e.value for e in at.error)

    # delete the heater
    at.session_state["diagram_selected"] = "resistencia"
    at.run()
    _button(at, "Eliminar bloque").click().run()
    assert not at.exception, at.exception
    assert "resistencia" not in [c["id"] for c in _yaml(scenario_path)["components"]]


def test_page_saves_yaml(scenario_path: Path) -> None:
    at = _page(scenario_path)
    area = next(t for t in at.text_area if t.label == "YAML del escenario")
    area.set_value(area.value.replace("name: base", "name: editado", 1))
    _button(at, "Guardar YAML").click().run()
    assert not at.exception, at.exception
    assert _yaml(scenario_path)["name"] == "editado"


def test_page_rejects_invalid_yaml(scenario_path: Path) -> None:
    before = scenario_path.read_text(encoding="utf-8")
    at = _page(scenario_path)
    next(t for t in at.text_area if t.label == "YAML del escenario").set_value("a: b: c")
    _button(at, "Guardar YAML").click().run()
    assert any("YAML no válido" in e.value for e in at.error)
    assert scenario_path.read_text(encoding="utf-8") == before
