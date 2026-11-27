from pathlib import Path

import pytest

from milp_energy.catalog import (
    annualised_cost,
    annuity_factor,
    default_catalog_path,
    load_catalog,
    resolve_technology,
)
from milp_energy.domain import Boiler, Renewable, TechnologyCategory
from milp_energy.errors import ScenarioValidationError


def test_default_catalog_is_complete() -> None:
    catalog = load_catalog()
    categories = {t.category for t in catalog.technologies.values()}
    assert categories == set(TechnologyCategory)
    assert all(t.source for t in catalog.technologies.values())
    pv = catalog.technologies["pv_rooftop"]
    assert pv.capex == pytest.approx(1_100_000.0)  # 1100 EUR/kW
    assert pv.fom == pytest.approx(0.015)  # 1.5 %/a


def test_default_catalog_path_exists() -> None:
    assert default_catalog_path().is_file()


class TestAnnuity:
    def test_zero_discount_rate(self) -> None:
        assert annuity_factor(0.0, 20) == pytest.approx(1 / 20)

    def test_known_value(self) -> None:
        # r = 5 %, n = 20 a -> 0.0802426 (standard capital recovery factor table)
        assert annuity_factor(0.05, 20) == pytest.approx(0.0802426, rel=1e-6)

    def test_annualised_cost(self) -> None:
        a = annuity_factor(0.05, 25)
        assert annualised_cost(1e6, 0.015, 0.05, 25) == pytest.approx(1e6 * (a + 0.015))

    @pytest.mark.parametrize(("rate", "life"), [(0.05, 0), (-0.01, 20)])
    def test_invalid_arguments(self, rate: float, life: float) -> None:
        with pytest.raises(ValueError, match="must be"):
            annuity_factor(rate, life)


class TestResolveTechnology:
    def _pv(self, **kwargs: object) -> Renewable:
        return Renewable.model_validate(
            {"id": "pv", "bus": "el", "technology": "pv_rooftop", "profile": 0.5, **kwargs}
        )

    def test_without_overrides_returns_catalog_entry(self) -> None:
        catalog = load_catalog()
        assert resolve_technology(catalog, self._pv()) is catalog.technologies["pv_rooftop"]

    def test_overrides_are_parsed_with_units(self) -> None:
        tech = resolve_technology(load_catalog(), self._pv(overrides={"capex": "900 EUR/kW"}))
        assert tech.capex == pytest.approx(900_000.0)
        assert tech.lifetime == 25

    def test_invalid_override(self) -> None:
        with pytest.raises(ScenarioValidationError, match=r"overrides: capex: .*explicit unit"):
            resolve_technology(load_catalog(), self._pv(overrides={"capex": 900}))

    def test_unknown_technology(self) -> None:
        with pytest.raises(ScenarioValidationError, match="not found in catalog"):
            resolve_technology(load_catalog(), self._pv(technology="pv_on_the_moon"))

    def test_wrong_category(self) -> None:
        boiler = Boiler(id="b", input="gas", output="heat", technology="pv_rooftop")
        with pytest.raises(ScenarioValidationError, match="category 'boiler'"):
            resolve_technology(load_catalog(), boiler)


def test_load_catalog_errors(tmp_path: Path) -> None:
    with pytest.raises(ScenarioValidationError, match="file not found"):
        load_catalog(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "technologies:\n  pv:\n    category: renewable\n    capex: 1100\n    lifetime: 25\n"
        "    source: x\n",
        encoding="utf-8",
    )
    with pytest.raises(ScenarioValidationError, match=r"technologies\.pv\.capex"):
        load_catalog(bad)
