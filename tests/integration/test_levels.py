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
