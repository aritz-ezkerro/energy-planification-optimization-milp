"""Cells of a run (v0.3): installed equipment per cell and the table across runs.

The same model as the design (:func:`milp_energy.scenarios.cells.build_cells`), fed with the
capacities of a run and the entity snapshot saved with it. Pure functions: no oemof, no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd

from milp_energy.results import overview
from milp_energy.scenarios import cells as cl

_SUPPLY_TYPES = frozenset({"grid_import", "grid_export", "commodity"})


def installed_sizes(
    capacities: pd.DataFrame, components: Mapping[str, Mapping[str, Any]]
) -> dict[str, cl.Sizing]:
    """Installed capacity of the main flow of each component (``capacities`` of a run).

    Converters and renewables: their main flow in MW (a CHP on its electrical output);
    storage: its energy in MWh; grids and supplies: the total of their row in MW. The
    maximum is not known after the run (``None``).
    """
    out: dict[str, cl.Sizing] = {}
    for cid, component in components.items():
        kind = str(component["type"])
        rows = capacities[capacities["component_id"] == cid]
        if rows.empty or kind == "demand":
            continue
        if kind == "storage":
            energy = rows[rows["unit"] == "MWh"]
            out[cid] = cl.Sizing(
                float(energy["existing"].sum()), float(energy["total"].sum()), None, "MWh"
            )
        elif kind in _SUPPLY_TYPES:
            power = rows[rows["unit"] == "MW"]
            out[cid] = cl.Sizing(
                float(power["existing"].sum()), float(power["total"].sum()), None, "MW"
            )
        else:
            bus = str(
                component.get("bus") or component.get("output_el") or component.get("output") or ""
            )
            main = rows[rows["flow_id"] == f"{cid}->{bus}"]
            out[cid] = cl.Sizing(
                float(main["existing"].sum()), float(main["total"].sum()), None, "MW"
            )
    return out


def run_cells(
    *,
    scenario: Mapping[str, Any],
    capacities: pd.DataFrame,
    technologies: Mapping[str, Any],
    entities: Sequence[Mapping[str, Any]],
) -> list[cl.Cell]:
    """The cells of a run: its entities, their installed equipment and the common one.

    Components tagged with a ``subtype`` of their entity (``scenario.resolved.yaml``) give
    lines by subtype (:func:`milp_energy.scenarios.cells.build_cells`); an old run without
    the tag shows them by type only."""
    components = {str(c["id"]): c for c in scenario.get("components", [])}
    carriers = {str(b["id"]): str(b["carrier"]) for b in scenario.get("buses", [])}
    names = {cid: overview._component_name(c, technologies) for cid, c in components.items()}
    return cl.build_cells(
        [cl.EntityInfo.from_snapshot(e) for e in entities],
        list(components.values()),
        installed_sizes(capacities, components),
        names,
        carriers=carriers,
        min_total=overview.MIN_CAPACITY,
    )


def compare_cells(cells_by_run: Mapping[str, Sequence[cl.Cell]]) -> pd.DataFrame:
    """Installed equipment per cell of each run, one column per run (``NaN`` = not there).

    Columns: ``section``, ``cell``, ``equipment``, ``unit`` and the run ids. Only equipment,
    no demands; rows follow the order of the sections. Equipment of a building subtype is a
    row of its own («<equipment> · <subtype>», :attr:`CellLine.title`); runs made before the
    subtypes (no ``subtype`` tag in their components) only have rows by type.
    """
    run_ids = list(cells_by_run)
    rows: dict[tuple[str, str, str, str, str], dict[str, float]] = {}
    for run_id, run_cells in cells_by_run.items():
        for cell in run_cells:
            for line in cell.equipment:
                key = (cell.section, cell.key, cell.name, line.title, line.unit)
                rows.setdefault(key, {})[run_id] = line.total
    order = (*cl.SECTORS, cl.UNCLASSIFIED, cl.COMMON)
    keys = sorted(rows, key=lambda k: order.index(k[0]) if k[0] in order else len(order))
    records = [
        {
            "section": cl.SECTOR_LABELS.get(section, section),
            "cell": name,
            "equipment": label,
            "unit": unit,
            **{r: rows[(section, key, name, label, unit)].get(r, float("nan")) for r in run_ids},
        }
        for section, key, name, label, unit in keys
    ]
    return pd.DataFrame(records, columns=["section", "cell", "equipment", "unit", *run_ids])
