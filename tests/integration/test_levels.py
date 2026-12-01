"""Building and region levels (v0.3): circuits, the common electricity bus and cells by
sector."""

from pathlib import Path
from typing import Any

from milp_energy import api
from milp_energy.scenarios import diagram as dg


def _consumption(cid: str, name: str, carrier: str, annual: str, profile: str) -> dict[str, Any]:
    return {"id": cid, "name": name, "carrier": carrier, "annual": annual, "profile": profile}


def _project(tmp_path: Path) -> tuple[Path, Path]:
    root = api.create_blank_project(tmp_path, name="Gorbeia", description="", lifetime_years=20)
    return root, api.scenario_file(root, "actual")


def _cells() -> dict[str, Any]:
    """Three cells: single-family and office (electricity and heating) and multi-family."""
    return {
        "entities": [
            {
                "id": "unifamiliar",
                "name": "Unifamiliar",
                "sector": "domestico",
                "building_type": "unifamiliar",
                "units": 10,
                "roof_area_m2": "338968.02 m**2",
                "consumptions": [
                    _consumption(
                        "electricidad",
                        "Electricidad",
                        "electricity",
                        "3 MWh",
                        "unifamiliar_electricidad",
                    ),
                    _consumption(
                        "calefaccion", "Calefacción", "heat_lt", "8 MWh", "unifamiliar_calefaccion"
                    ),
                ],
            },
            {
                "id": "oficina",
                "name": "Oficina",
                "sector": "servicios",
                "building_type": "oficina",
                "units": 2,
                "consumptions": [
                    _consumption(
                        "electricidad",
                        "Electricidad",
                        "electricity",
                        "20 MWh",
                        "oficina_electricidad",
                    ),
                    _consumption(
                        "calefaccion", "Calefacción", "heat_lt", "30 MWh", "oficina_calefaccion"
                    ),
                ],
            },
            {
                "id": "multifamiliar",
                "name": "Multifamiliar",
                "sector": "domestico",
                "building_type": "multifamiliar",
                "units": 4,
                "consumptions": [
                    _consumption(
                        "calefaccion",
                        "Calefacción",
                        "heat_lt",
                        "6 MWh",
                        "multifamiliar_calefaccion",
                    ),
                ],
            },
        ]
    }


def test_new_electricity_consumptions_share_one_common_bus(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d = api.load_diagram(scenario)
    bus = {b.id: b.data["bus"] for b in d.blocks if b.kind == "demand"}
    assert (
        bus["dem_unifamiliar_electricidad"] == bus["dem_oficina_electricidad"] == "bus_electricidad"
    )
    assert bus["dem_unifamiliar_calefaccion"] == "bus_unifamiliar_heat_lt"
    assert d.labels["bus_electricidad"] == "Electricidad (red común)"


def test_circuits_split_buses_and_are_never_merged_by_a_rename(tmp_path: Path) -> None:
    _, scenario = _project(tmp_path)
    spec = _cells()
    spec["entities"][0]["consumptions"] += [
        _consumption("acs", "ACS", "heat_lt", "2 MWh", "unifamiliar_acs")
    ]
    assert api.apply_consumptions(scenario, spec) == []  # one heat bus, no circuits
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    heat = [c for c in saved["entities"][0]["consumptions"] if c["carrier"] == "heat_lt"]
    heat[0]["circuit"], heat[1]["circuit"] = "Gas natural", "Gasóleo C"
    assert api.apply_consumptions(scenario, saved) == []
    bus = {b.id: b.data["bus"] for b in api.load_diagram(scenario).blocks if b.kind == "demand"}
    assert bus["dem_unifamiliar_calefaccion"] == "bus_unifamiliar_heat_lt_gas_natural"
    assert bus["dem_unifamiliar_acs"] == "bus_unifamiliar_heat_lt_gasoleo_c"


def _demand_buses(scenario: Path) -> dict[str, Any]:
    return {b.id: b.data["bus"] for b in api.load_diagram(scenario).blocks if b.kind == "demand"}


def _with_acs(tmp_path: Path) -> Path:
    _, scenario = _project(tmp_path)
    spec = _cells()
    spec["entities"][0]["consumptions"].append(
        _consumption("acs", "ACS", "heat_lt", "2 MWh", "unifamiliar_acs")
    )
    assert api.apply_consumptions(scenario, spec) == []
    return scenario


def test_circuit_change_saved_while_incomplete_applies_on_the_next_save(
    tmp_path: Path,
) -> None:
    scenario = _with_acs(tmp_path)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["consumptions"][2]["circuit"] = "Gas natural"
    saved["entities"][1]["consumptions"][0]["profile"] = "no_existe"
    assert api.apply_consumptions(scenario, saved) != []  # written, not applied
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][1]["consumptions"][0]["profile"] = "oficina_electricidad"
    assert api.apply_consumptions(scenario, saved) == []
    bus = _demand_buses(scenario)
    assert bus["dem_unifamiliar_acs"] == "bus_unifamiliar_heat_lt_gas_natural"
    assert bus["dem_unifamiliar_calefaccion"] == "bus_unifamiliar_heat_lt"
    assert api.load_diagram(scenario).pending_moves == []


def test_long_circuit_ids_stay_different_after_an_entity_rename(tmp_path: Path) -> None:
    scenario = _with_acs(tmp_path)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    heat = saved["entities"][0]["consumptions"]
    heat[1]["circuit"], heat[2]["circuit"] = "Calefaccion central norte", "Calefaccion central sur"
    assert api.apply_consumptions(scenario, saved) == []
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][0]["name"] = "Unifamiliar adosada del barrio antiguo de Gorbeia"
    assert api.apply_consumptions(scenario, saved) == []
    bus = {k: v for k, v in _demand_buses(scenario).items() if "adosada" in k}
    heat_buses = [v for k, v in bus.items() if not k.endswith("electricidad")]
    assert len(heat_buses) == 2 and len(set(heat_buses)) == 2
    assert all(len(b) <= 64 for b in heat_buses)


def test_circuit_names_with_the_same_slug_share_a_bus_and_the_first_label(
    tmp_path: Path,
) -> None:
    scenario = _with_acs(tmp_path)
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    heat = saved["entities"][0]["consumptions"]
    heat[1]["circuit"], heat[2]["circuit"] = "Gas natural", "gas-natural"
    assert api.apply_consumptions(scenario, saved) == []
    bus = _demand_buses(scenario)
    assert bus["dem_unifamiliar_calefaccion"] == bus["dem_unifamiliar_acs"]
    label = api.load_diagram(scenario).labels[bus["dem_unifamiliar_acs"]]
    assert label == "Unifamiliar · calor · Gas natural"


def test_existing_separate_electricity_buses_are_kept(tmp_path: Path) -> None:
    root, scenario = _project(tmp_path)
    assert api.apply_consumptions(scenario, _cells()) == []
    d = api.load_diagram(scenario)
    d.blocks.append(
        dg.Block(
            "bus_oficina_electricity",
            dg.BUS_KIND,
            {"id": "bus_oficina_electricity", "carrier": "electricity"},
        )
    )
    d.block("dem_oficina_electricidad").data["bus"] = "bus_oficina_electricity"
    assert api.save_diagram(scenario, d)[0]
    saved = api.dump_consumptions(api.load_consumptions(scenario))
    saved["entities"][1]["consumptions"].append(
        _consumption("clima", "Climatización", "electricity", "5 MWh", "oficina_electricidad")
    )
    assert api.apply_consumptions(scenario, saved) == []
    bus = {b.id: b.data["bus"] for b in api.load_diagram(scenario).blocks if b.kind == "demand"}
    assert (
        bus["dem_oficina_electricidad"]
        == bus["dem_oficina_climatizacion"]
        == "bus_oficina_electricity"
    )
    stamp = api.ws.consumptions_path(scenario).stat().st_mtime_ns
    api.migrate_project(root)
    assert api.ws.consumptions_path(scenario).stat().st_mtime_ns == stamp
