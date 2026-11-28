"""Catálogo and Comparar pages: api helpers, comparison figures and the pages (AppTest)."""

import math
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from streamlit.testing.v1 import AppTest

from milp_energy import api, viz
from milp_energy.catalog import annuity_factor, load_catalog
from milp_energy.domain.catalog import REQUIRED_FIELDS
from milp_energy.jobs import RunStatus
from tests.conftest import ui_page, write_project

APP = Path(__file__).resolve().parents[2] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """The «Edificio terciario» reference project: complete up to Restricciones."""
    return api.create_from_reference(tmp_path, "building", name="p")


SCENARIO = Path("scenarios") / "actual.yaml"


def _yaml(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def _page(name: str, project: Path) -> AppTest:
    at: AppTest = ui_page(name, project)
    return at


def _button(at: AppTest, label: str, nth: int = 0) -> Any:
    return [b for b in at.button if b.label == label][nth]


# --- catalogue: api ----------------------------------------------------------------------------


def test_tech_fields_cover_the_required_fields() -> None:
    for category, required in REQUIRED_FIELDS.items():
        fields = api.TECH_FIELDS[str(category)]
        assert set(required) <= set(fields), category
        assert fields[0] == "name" and fields[-1] == "source"


@pytest.mark.parametrize("category", api.TECH_CATEGORIES)
def test_new_technology_passes_the_schema(category: str) -> None:
    tech = api.new_technology(category)
    assert tech["category"] == category
    assert "PROVISIONAL" in tech["source"]
    assert api.validate_catalog_raw({"technologies": {"x": tech}}) == []


def test_catalog_overview_annualises_capex() -> None:
    raw = api.load_catalog_raw(Path(), "default")
    table = api.catalog_overview(raw, discount_rate=0.05).set_index("id")
    pv = table.loc["pv_rooftop"]
    expected = 1100 * (annuity_factor(0.05, 25) + 0.015)  # EUR/kW·a
    assert math.isclose(pv["annual_cost"], expected, rel_tol=1e-9)
    assert pv["unit"] == "EUR/(kW·a)" and bool(pv["provisional"])
    assert table.loc["li_ion", "unit"] == "EUR/(kWh·a)"
    assert math.isclose(table.loc["li_ion", "capex"], 300.0)
    bad = {"technologies": {"x": {"category": "boiler", "source": "s", "lifetime": "10 a"}}}
    with pytest.raises(api.ScenarioValidationError, match="requires"):
        api.catalog_overview(bad, discount_rate=0.05)


def test_copy_save_and_usage(project: Path) -> None:
    scenario = project / SCENARIO
    assert api.project_catalogs(project) == ["default"]
    usage = api.catalog_usage(project, "default")
    assert usage["pv_rooftop"] == ["actual.yaml"]
    with pytest.raises(api.MilpEnergyError, match="read-only"):
        api.save_catalog_raw(project, "default", {})

    path = api.copy_default_catalog(project, [scenario])
    assert path == project / api.PROJECT_CATALOG
    assert _yaml(scenario)["catalog"] == api.PROJECT_CATALOG
    assert api.project_catalogs(project) == ["default", api.PROJECT_CATALOG]
    assert api.catalog_usage(project, "default") == {}
    assert api.validate_scenario_file(scenario).ok  # the copy resolves like the original
    with pytest.raises(api.MilpEnergyError, match="already exists"):
        api.copy_default_catalog(project, [])

    raw = api.load_catalog_raw(project, api.PROJECT_CATALOG)
    before = path.read_text(encoding="utf-8")
    raw["technologies"]["pv_rooftop"]["capex"] = "mucho"
    errors = api.save_catalog_raw(project, api.PROJECT_CATALOG, raw)
    assert any("pv_rooftop.capex" in e for e in errors)
    assert path.read_text(encoding="utf-8") == before  # untouched
    raw["technologies"]["pv_rooftop"]["capex"] = "1000 EUR/kW"
    assert api.save_catalog_raw(project, api.PROJECT_CATALOG, raw) == []
    capex = load_catalog(path).technologies["pv_rooftop"].capex
    assert capex is not None and math.isclose(capex, 1e6)  # EUR/MW


# --- catalogue: page ---------------------------------------------------------------------------


def test_catalog_page_copies_and_edits(project: Path) -> None:
    at = _page("diseno.py", project)
    assert not at.exception, at.exception
    assert any("PROVISIONALES" in w.value for w in at.warning)
    assert len(at.dataframe) >= 1  # series table (Diseño) + technologies table
    _button(at, "Crear copia en el proyecto").click().run()
    assert not at.exception, at.exception
    assert (project / api.PROJECT_CATALOG).is_file()
    assert at.selectbox(key="catalog_name").value == api.PROJECT_CATALOG

    # add a technology, then edit its CAPEX
    at.text_input(key="tech:add:id").set_value("hp2")
    at.selectbox(key="tech:add:cat").set_value("heat_pump")
    [b for b in at.button if b.label == "Añadir"][-1].click().run()  # the catalogue form
    assert not at.exception, at.exception
    techs = _yaml(project / api.PROJECT_CATALOG)["technologies"]
    assert techs["hp2"]["category"] == "heat_pump"

    at = _page("diseno.py", project)
    at.selectbox(key="catalog_name").set_value(api.PROJECT_CATALOG).run()
    capex = next(
        t for t in at.number_input if t.key and ":hp2:" in t.key and t.key.endswith(":capex")
    )
    capex.set_value(750.0)  # the unit is chosen, not typed (ADR 0009)
    unit = next(
        s for s in at.selectbox if s.key and ":hp2:" in s.key and s.key.endswith(":capex:unit")
    )
    assert unit.value == "EUR/kW"
    index = list(techs).index("hp2")
    _button(at, "Guardar tecnología", index).click().run()
    assert not at.exception, at.exception
    assert _yaml(project / api.PROJECT_CATALOG)["technologies"]["hp2"]["capex"] == "750 EUR/kW"


def test_catalog_page_blocks_deleting_a_used_technology(project: Path) -> None:
    api.copy_default_catalog(project, [project / SCENARIO])
    at = _page("diseno.py", project)
    at.selectbox(key="catalog_name").set_value(api.PROJECT_CATALOG).run()
    techs = list(_yaml(project / api.PROJECT_CATALOG)["technologies"])
    used = techs.index("pv_rooftop")
    assert _button(at, "Eliminar", used).disabled
    unused = techs.index("wind_small")
    next(
        c for c in at.checkbox if c.key and ":wind_small:" in c.key and c.key.endswith("confirm")
    ).check()
    _button(at, "Eliminar", unused).click().run()
    assert not at.exception, at.exception
    assert "wind_small" not in _yaml(project / api.PROJECT_CATALOG)["technologies"]


def test_catalog_page_default_is_read_only(project: Path) -> None:
    at = _page("diseno.py", project)
    assert not [b for b in at.button if b.label in ("Guardar tecnología",)]
    assert at.code  # the packaged YAML is shown read-only


# --- comparison --------------------------------------------------------------------------------


@pytest.fixture
def two_runs(tmp_path: Path, district_raw: dict[str, Any], table: Any) -> tuple[Path, str, str]:
    """The 48 h district solved at 80 and at 400 EUR/t."""
    base = write_project(tmp_path, district_raw, table)
    expensive = base.with_name("caro.yaml")
    district_raw["economics"]["co2_price"] = "400 EUR/t"
    district_raw["name"] = "caro"
    expensive.write_text(yaml.safe_dump(district_raw, sort_keys=False), encoding="utf-8")
    runs = [api.run_scenario(base), api.run_scenario(expensive)]
    assert all(r.status is RunStatus.SUCCEEDED for r in runs)
    return tmp_path, runs[0].run_id, runs[1].run_id


@pytest.mark.solver
def test_compare_runs_and_abatement(two_runs: tuple[Path, str, str]) -> None:
    root, cheap, dear = two_runs
    data = api.compare_runs(root, [cheap, dear])
    kpis = data.kpis
    assert list(kpis.index) == [cheap, dear]
    assert set(api.COMPARISON_KPIS) <= set(kpis.columns)
    assert list(kpis["scenario"]) == ["district_test", "caro"]
    # a higher CO2 price never raises emissions (PR-1)
    assert kpis.at[dear, "co2_t_per_a"] <= kpis.at[cheap, "co2_t_per_a"] + 1e-6
    for run_id in (cheap, dear):
        costs = data.costs[data.costs["run_id"] == run_id].set_index("cost_type")
        total = costs["value_EUR_per_a"].sum()
        assert math.isclose(total, kpis.at[run_id, "cost_EUR_per_a"], rel_tol=1e-6)
        ex_co2 = total - costs["value_EUR_per_a"].get("co2", 0.0)
        assert math.isclose(ex_co2, kpis.at[run_id, "cost_ex_co2_EUR_per_a"], rel_tol=1e-6)
    assert not data.capacities["component_id"].isin(["grid_import", "grid_export"]).any()
    assert not data.capacities.duplicated(["run_id", "component_id", "unit"]).any()

    abat = api.abatement_costs(kpis, cheap)
    assert math.isnan(abat[cheap])
    avoided = kpis.at[cheap, "co2_t_per_a"] - kpis.at[dear, "co2_t_per_a"]
    if avoided > 1e-6:
        extra = kpis.at[dear, "cost_ex_co2_EUR_per_a"] - kpis.at[cheap, "cost_ex_co2_EUR_per_a"]
        assert math.isclose(abat[dear], extra / avoided, rel_tol=1e-9)
        assert abat[dear] >= -1e-6  # abating cannot lower the resource cost at optimum
    with pytest.raises(api.MilpEnergyError, match="not in the comparison"):
        api.abatement_costs(kpis, "nope")


def test_abatement_costs_by_hand() -> None:
    kpis = pd.DataFrame(
        {"cost_ex_co2_EUR_per_a": [100.0, 150.0, 120.0], "co2_t_per_a": [10.0, 5.0, 10.0]},
        index=["ref", "a", "b"],
    )
    abat = api.abatement_costs(kpis, "ref")
    assert math.isnan(abat["ref"])
    assert abat["a"] == pytest.approx(10.0)  # 50 EUR / 5 t
    assert math.isnan(abat["b"])  # nothing avoided: undefined


@pytest.mark.solver
def test_comparison_figures(two_runs: tuple[Path, str, str]) -> None:
    root, cheap, dear = two_runs
    data = api.compare_runs(root, [cheap, dear])
    labels = {cheap: "base", dear: "caro"}
    fig = viz.tradeoff_figure(data.kpis, labels)
    assert [t.name for t in fig.data] == ["base", "caro"]
    assert fig.data[0].marker.color != fig.data[1].marker.color
    fig = viz.comparison_costs_figure(data.costs, labels)
    assert list(fig.data[0].x) == ["base", "caro"]
    assert fig.layout.barmode == "relative"
    two_lines = viz.comparison_costs_figure(data.costs, {cheap: "s · p=1", dear: "s · p=2"})
    assert list(two_lines.data[0].x) == ["s<br>p=1", "s<br>p=2"]
    fig = viz.comparison_capacities_figure(data.capacities, labels, unit="MW")
    assert [t.name for t in fig.data] == ["base", "caro"]
    fig = viz.comparison_bar_figure(data.kpis["co2_t_per_a"], labels, title="Emisiones", unit="t")
    assert list(fig.data[0].x) == ["base", "caro"]


@pytest.mark.solver
def test_compare_page_renders(two_runs: tuple[Path, str, str]) -> None:
    root, cheap, dear = two_runs
    at = _page("comparar.py", root)
    assert not at.exception, at.exception
    assert set(at.multiselect[0].value) == {cheap, dear}
    table = at.dataframe[0].value
    assert "Coste de abatimiento (EUR/tCO₂)" in table.index
    assert len(table.columns) == 2
    assert {c.split(" · ")[0] for c in table.columns} == {"base", "caro"}  # stems, not paths
    assert at.get("plotly_chart")


def test_compare_page_without_runs(project: Path) -> None:
    at = _page("comparar.py", project)
    assert not at.exception, at.exception
    # without a finished run the step is locked (gating)
    # the lock points at the first step left to complete, not just the previous one (F-03)
    assert any("para llegar a «Comparar escenarios»" in w.value for w in at.warning), [
        w.value for w in at.warning
    ]
