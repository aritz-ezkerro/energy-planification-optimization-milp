"""UC-7 in the UI: variant and sweep tabs (Escenario), launching (Ejecutar) and the sweep
preset of Comparar (AppTest)."""

import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from streamlit.testing.v1 import AppTest

from milp_energy import api

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))


def _page(name: str, project: Path) -> AppTest:
    at = AppTest.from_file(str(APP / "pages" / name), default_timeout=60)
    at.session_state["project"] = str(project)
    return at.run()


def _button(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    api.create_project(tmp_path / "p", template="building")
    return tmp_path / "p"


def test_scenario_page_creates_variant_and_sweep(project: Path) -> None:
    at = _page("escenario.py", project)
    assert not at.exception, at.exception
    next(t for t in at.text_input if t.placeholder == "p. ej. tope_co2_500").set_value("v1")
    _button(at, "Crear variante").click().run()
    assert not at.exception, at.exception
    variant = project / "scenarios" / "variants" / "v1.yaml"
    data = yaml.safe_load(variant.read_text(encoding="utf-8"))
    assert data["base"] == "../base.yaml"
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

    at = _page("escenario.py", project)  # both appear as expanders with their status
    labels = [e.label for e in at.expander]
    assert any(label.startswith("**v1**") for label in labels)
    assert any(label.startswith("**s1**") and "5 puntos" in label for label in labels)


def test_scenario_page_rejects_bad_names(project: Path) -> None:
    at = _page("escenario.py", project)
    next(t for t in at.text_input if t.placeholder == "p. ej. tope_co2_500").set_value("1 mal")
    _button(at, "Crear variante").click().run()
    assert any("No se ha guardado" in e.value for e in at.error)
    assert api.list_variants(project) == []


def test_run_page_offers_variants_and_sweeps(project: Path) -> None:
    base = project / "scenarios" / "base.yaml"
    api.save_variant(project, base, "v1", {"constraints.co2_cap": "10 t"})
    api.save_sweep(project, base, "s1", "economics.co2_price", ["0 EUR/t", "100 EUR/t"])
    at = _page("ejecutar.py", project)
    assert not at.exception, at.exception
    box = at.selectbox[0]
    assert box.options == ["base.yaml", "Variante · v1", "Barrido · s1"]
    box.set_value(project / "scenarios" / "sweeps" / "s1.yaml").run()
    assert any(b.label == "Lanzar barrido (2 ejecuciones)" for b in at.button)
    assert any("economics.co2_price=100 EUR/t" in c.value for c in at.caption)
    _button(at, "Validar").click().run()
    assert any("Escenario válido" in s.value for s in at.success)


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
