"""scenarios/overrides.py: path overrides, variant and sweep files (DATA_SCHEMA §3)."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from milp_energy.errors import ScenarioValidationError
from milp_energy.scenarios.overrides import (
    apply_overrides,
    parse_path,
    resolve_raw,
    run_label,
    scenario_kind,
    sweep_size,
)

BASE: dict[str, Any] = {
    "name": "base",
    "economics": {"co2_price": "80 EUR/t"},
    "constraints": None,
    "components": [
        {"id": "pv", "type": "renewable", "capacity": {"max": "1 MW"}},
        {"id": "hp", "type": "heat_pump"},
    ],
}


def _write(path: Path, data: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def test_parse_path() -> None:
    assert parse_path("constraints.co2_cap") == [("constraints", None), ("co2_cap", None)]
    assert parse_path("components[pv].capacity.max") == [
        ("components", "pv"),
        ("capacity", None),
        ("max", None),
    ]
    with pytest.raises(ValueError, match="invalid override path"):
        parse_path("components[pv.capacity")
    with pytest.raises(ValueError, match="invalid override path"):
        parse_path("a..b")


def test_apply_overrides_copies_and_creates_mappings() -> None:
    out = apply_overrides(
        BASE,
        {
            "constraints.co2_cap": "500 t",  # constraints was null
            "components[pv].capacity.max": "5 MW",
            "components[hp].capacity.existing": "10 kW",  # capacity missing
            "solver.mip_gap": 0.0,  # whole section missing
        },
    )
    assert out["constraints"] == {"co2_cap": "500 t"}
    assert out["components"][0]["capacity"]["max"] == "5 MW"
    assert out["components"][1]["capacity"] == {"existing": "10 kW"}
    assert out["solver"] == {"mip_gap": 0.0}
    assert BASE["components"][0]["capacity"]["max"] == "1 MW"  # original untouched
    assert BASE["constraints"] is None


def test_apply_overrides_reports_all_bad_paths() -> None:
    with pytest.raises(ScenarioValidationError) as info:
        apply_overrides(
            BASE,
            {
                "components[nope].capacity.max": "1 MW",
                "economics.co2_price.value": 1,  # co2_price is not a mapping
                "components[pv]": {},  # must name a field
                "name[x].y": 1,  # name is not a list
            },
        )
    problems = info.value.problems
    assert len(problems) == 4
    assert any("no item with id 'nope'" in p for p in problems)


def test_resolve_variant_and_sweep(tmp_path: Path) -> None:
    base = _write(tmp_path / "scenarios" / "base.yaml", BASE)
    variant = _write(
        tmp_path / "scenarios" / "variants" / "cap.yaml",
        {"base": "../base.yaml", "name": "cap", "overrides": {"constraints.co2_cap": "5 t"}},
    )
    sweep = _write(
        tmp_path / "scenarios" / "sweeps" / "price.yaml",
        {
            "base": "../variants/cap.yaml",  # a sweep over a variant
            "name": "price",
            "parameter": "economics.co2_price",
            "values": ["0 EUR/t", "100 EUR/t"],
            "overrides": {"components[pv].capacity.max": "2 MW"},
        },
    )
    assert scenario_kind(BASE) == "base"
    assert resolve_raw(base) == BASE
    v = resolve_raw(variant)
    assert v["name"] == "cap" and v["constraints"]["co2_cap"] == "5 t"
    assert sweep_size(sweep) == 2
    p1 = resolve_raw(sweep, 1)
    assert p1["name"] == "price_2"
    assert p1["economics"]["co2_price"] == "100 EUR/t"
    assert p1["constraints"]["co2_cap"] == "5 t"  # inherited from the variant
    assert p1["components"][0]["capacity"]["max"] == "2 MW"
    assert run_label(base) is None
    assert run_label(variant) == "cap"
    assert run_label(sweep, 1) == "price: economics.co2_price=100 EUR/t"
    with pytest.raises(ScenarioValidationError, match="choose a sweep point"):
        resolve_raw(sweep)
    with pytest.raises(ScenarioValidationError, match="only a sweep has points"):
        resolve_raw(variant, 0)


def test_resolve_errors(tmp_path: Path) -> None:
    loop = _write(tmp_path / "a.yaml", {"base": "a.yaml", "name": "a"})
    with pytest.raises(ScenarioValidationError, match="too many nested bases"):
        resolve_raw(loop)
    bad = _write(tmp_path / "b.yaml", {"base": "x.yaml", "name": "1bad", "extra": 1})
    with pytest.raises(ScenarioValidationError) as info:
        resolve_raw(bad)
    assert len(info.value.problems) == 2  # name pattern + unknown key
    missing = _write(tmp_path / "c.yaml", {"base": "nowhere.yaml", "name": "c"})
    with pytest.raises(ScenarioValidationError, match="not found"):
        resolve_raw(missing)
    empty = _write(
        tmp_path / "d.yaml", {"base": "a.yaml", "name": "d", "parameter": "x", "values": []}
    )
    with pytest.raises(ScenarioValidationError, match="values"):
        resolve_raw(empty, 0)
