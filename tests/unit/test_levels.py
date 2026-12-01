"""v0.3 data fields: sector, building type, roof area, circuit, cell tag; ``scale`` retired."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from milp_energy import api
from milp_energy.scenarios import consumptions as cs
from milp_energy.scenarios.templates import template_scenario


def test_entity_accepts_sector_type_roof_and_circuit() -> None:
    raw = {
        "entities": [
            {
                "id": "unifamiliar",
                "name": "Unifamiliar",
                "sector": "domestico",
                "building_type": "unifamiliar",
                "units": 3880,
                "roof_area_m2": "338968.02 m**2",
                "consumptions": [
                    {
                        "id": "calefaccion_gas",
                        "name": "Calefacción gas",
                        "carrier": "heat_lt",
                        "circuit": "Gas natural",
                        "annual": "1.2 MWh",
                        "profile": "unifamiliar_calefaccion",
                    }
                ],
            }
        ]
    }
    spec, problems = cs.parse_spec(raw)
    assert problems == [] and spec is not None
    entity = spec.entities[0]
    assert entity.sector == "domestico" and entity.roof_area_m2 == pytest.approx(338968.02)
    assert entity.consumptions[0].circuit == "Gas natural"
    assert cs.parse_spec(cs.dump_spec(spec))[0] == spec
    row = cs.annual_energy(spec).iloc[0]
    assert (row.sector, row.circuit, row.annual_total_MWh) == (
        "domestico",
        "Gas natural",
        pytest.approx(1.2 * 3880),
    )
    assert (row.entity_id, row.building_type) == ("unifamiliar", "unifamiliar")


def test_transport_has_no_building_type_or_roof() -> None:
    _, problems = cs.parse_spec(
        {
            "entities": [
                {
                    "id": "ligero",
                    "name": "Ligero",
                    "sector": "transporte",
                    "building_type": "oficina",
                }
            ]
        }
    )
    assert any("ligero" in p and "building_type" in p and "roof_area_m2" in p for p in problems)


def test_old_consumption_files_dump_without_new_fields() -> None:
    spec, _ = cs.parse_spec(
        {"entities": [{"id": "a", "name": "A", "units": 2, "consumptions": []}]}
    )
    assert spec is not None
    dumped = cs.dump_spec(spec)["entities"][0]
    assert not {"sector", "building_type", "roof_area_m2"} & set(dumped)


def test_entity_tag_and_legacy_scale_are_accepted(project_scenario: Path) -> None:
    raw = yaml.safe_load(project_scenario.read_text(encoding="utf-8"))
    assert raw["scale"] == "district"  # legacy key still in the fixture
    raw["components"][0]["entity"] = "unifamiliar"
    project_scenario.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    assert api.validate_scenario_file(project_scenario).errors == []
    assert all("entity" in fields for fields in api.COMPONENT_FIELDS.values())
    assert not any(p.endswith(".entity") for p in api.override_paths(raw))


def test_new_projects_do_not_write_scale(tmp_path: Path) -> None:
    root = api.create_blank_project(tmp_path, name="P", lifetime_years=20)
    assert "scale" not in (root / "project.yaml").read_text(encoding="utf-8")
    assert "scale" not in api.load_scenario_raw(api.scenario_file(root, "actual"))
    assert "scale" not in template_scenario("community")
