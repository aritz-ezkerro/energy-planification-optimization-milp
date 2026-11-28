"""UC-7 in the UI: variant and sweep tabs (Escenario), launching (Ejecutar) and the sweep
preset of Comparar (AppTest)."""

import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from streamlit.testing.v1 import AppTest

from milp_energy import api
from tests.conftest import ui_page

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))


def _page(name: str, project: Path) -> AppTest:
    at: AppTest = ui_page(name, project)
    return at


def _button(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = api.create_from_reference(tmp_path, "building", name="p")
    api.set_unconstrained(root, "actual", on=True)  # Restricciones needs an explicit choice
    return root


def test_scenario_page_creates_variant_and_sweep(project: Path) -> None:
    at = _page("variabilidad.py", project)
    assert not at.exception, at.exception
    next(t for t in at.text_input if t.placeholder == "p. ej. tope_co2_500").set_value("v1")
    _button(at, "Crear variante").click().run()
    assert not at.exception, at.exception
    variant = project / "scenarios" / "variants" / "v1.yaml"
    data = yaml.safe_load(variant.read_text(encoding="utf-8"))
    assert data["base"] == "../actual.yaml"
    assert data.get("overrides", {}) == {}  # the empty default row is ignored
    assert any("Guardado (variante v1)" in s.value for s in at.success)

    next(t for t in at.text_input if t.placeholder == "p. ej. precio_co2").set_value("s1")
    _button(at, "Crear barrido").click().run()
    assert not at.exception, at.exception
    sweep = project / "scenarios" / "sweeps" / "s1.yaml"
    data = yaml.safe_load(sweep.read_text(encoding="utf-8"))
    assert data["parameter"] == "economics.co2_price"
    assert len(data["values"]) == 5
    assert api.validate_scenario_file(sweep).ok

    at = _page("variabilidad.py", project)  # both appear as expanders with their status
    labels = [e.label for e in at.expander]
    assert any(label.startswith("**v1**") for label in labels)
    assert any(label.startswith("**s1**") and "5 puntos" in label for label in labels)


def test_scenario_page_rejects_bad_names(project: Path) -> None:
    at = _page("variabilidad.py", project)
    next(t for t in at.text_input if t.placeholder == "p. ej. tope_co2_500").set_value("1 mal")
    _button(at, "Crear variante").click().run()
    assert any("No se ha guardado" in e.value for e in at.error)
    assert api.list_variants(project) == []


def test_run_page_offers_variants_and_sweeps(project: Path) -> None:
    base = project / "scenarios" / "actual.yaml"
    api.save_variant(project, base, "v1", {"constraints.co2_cap": "10 t"})
    api.save_sweep(project, base, "s1", "economics.co2_price", ["0 EUR/t", "100 EUR/t"])
    at = _page("ejecutar.py", project)
    assert not at.exception, at.exception
    box = next(s for s in at.selectbox if s.label == "Variante o barrido")
    assert box.options == ["v1", "s1"]
    assert _button(at, "Lanzar optimización").disabled  # validate first (ADR 0009)
    _button(at, "Validar").click().run()
    assert any("Escenario válido" in s.value for s in at.success)
    assert not _button(at, "Lanzar optimización").disabled


@pytest.mark.solver
def test_compare_page_selects_a_sweep(project_scenario: Path) -> None:
    root = project_scenario.parents[1]
    api.run_scenario(project_scenario)  # an unrelated run, newest-first order check
    sweep, _ = api.save_sweep(
        root, project_scenario, "precio", "economics.co2_price", ["0 EUR/t", "300 EUR/t"]
    )
    runs = [s.run_id for s in api.run_sweep(sweep)]
    at = _page("comparar.py", root)
    assert not at.exception, at.exception
    preset = next(s for s in at.selectbox if s.label.startswith("Seleccionar las ejecuciones"))
    preset.set_value("precio").run()
    assert not at.exception, at.exception
    assert at.multiselect[0].value == runs
    columns = list(at.dataframe[0].value.columns)
    assert columns == ["precio · co2_price=0 EUR/t", "precio · co2_price=300 EUR/t"]
