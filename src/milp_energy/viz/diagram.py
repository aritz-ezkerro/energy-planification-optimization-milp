"""View of the energy-flow diagram for the editor component (Escenario > Diagrama). Pure function.

Same visual language as ``topology_dot``: buses filled with the colour of their carrier,
connections coloured by the bus they touch.
"""

from __future__ import annotations

import re
from typing import Any

from milp_energy import defaults
from milp_energy.scenarios.diagram import (
    COLUMN_LABELS,
    COLUMNS,
    Diagram,
    DiagramReport,
    column_of,
    group_members,
)
from milp_energy.viz.figures import CATEGORICAL, CATEGORICAL_DARK
from milp_energy.viz.topology import CARRIER_ORDER

_MUTED = "#898781"

#: Spanish label of each component type (UI text).
TYPE_LABELS = {
    "grid_import": "Importación de red",
    "grid_export": "Exportación a red",
    "commodity": "Suministro de combustible",
    "renewable": "Renovable",
    "heat_pump": "Bomba de calor",
    "boiler": "Caldera",
    "electric_heater": "Resistencia eléctrica",
    "chiller": "Enfriadora",
    "chp": "Cogeneración (CHP)",
    "storage": "Almacenamiento",
    "demand": "Demanda",
    "bus": "Bus",
}
CARRIER_LABELS = {
    "electricity": "electricidad",
    "heat_lt": "calor",
    "cold": "frío",
    "natural_gas": "gas natural",
}


def _preset_kind(spec: dict[str, Any]) -> str:
    return "bus" if "bus" in spec else str(spec["component"]["type"])


_SUFFIX = re.compile(r"_(\d+)$")


def block_label(diagram: Diagram, block_id: str) -> str:
    """Name a block is shown with (UI text), so that ids stay out of sight.

    A component shows its name (``description``); a generated bus its label («Servicios ·
    electricidad»); a vector group «Grupo calor (2)»; any other bus «Bus de <vector>» (with the
    number of its id, if any). The id is only the last resort.
    """
    if not diagram.has(block_id):
        return block_id
    block = diagram.block(block_id)
    if not block.is_bus:
        return str(block.data.get("description") or diagram.labels.get(block_id) or block_id)
    carrier = str(block.data.get("carrier", ""))
    vector = CARRIER_LABELS.get(carrier, carrier)
    members = group_members(diagram, block_id)
    if members:
        return f"Grupo {vector} ({len(members)})"
    if block_id in diagram.labels:
        return diagram.labels[block_id]
    match = _SUFFIX.search(block_id)
    return f"Bus de {vector}" + (f" {match.group(1)}" if match else "")


def diagram_view(
    diagram: Diagram,
    report: DiagramReport | None = None,
    *,
    selected: str | None = None,
    dark: bool = False,
    exclude_kinds: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """JSON-serialisable ``view`` for ``app/components/flow_editor.py``.

    Vector groups are flagged (``group``, ``members``); demands generated from the consumptions
    (``diagram.managed``) show their name and are ``locked`` (edited in Consumos). Palette
    presets of ``exclude_kinds`` are left out.
    """
    palette = CATEGORICAL_DARK if dark else CATEGORICAL
    carrier_color = {c: palette[i] for i, c in enumerate(CARRIER_ORDER)}
    buses = diagram.buses()
    bus_color = {b: carrier_color.get(c, _MUTED) for b, c in buses.items()}
    problems = report.blocks if report is not None else {}
    blocks: list[dict[str, Any]] = []
    for column in COLUMNS:
        for b in diagram.column(column):
            members = group_members(diagram, b.id) if b.is_bus else []
            label = block_label(diagram, b.id)
            if b.is_bus:
                carrier = str(b.data.get("carrier", ""))
                subtitle = CARRIER_LABELS.get(carrier, carrier)
                if members:
                    subtitle += " · " + ", ".join(diagram.labels.get(m, m) for m in members)
            else:
                carrier = ""
                subtitle = TYPE_LABELS.get(b.kind, b.kind)
                if b.data.get("technology"):
                    subtitle += f" · {b.data['technology']}"
            blocks.append(
                {
                    "id": b.id,
                    "column": column,
                    "label": label,
                    "subtitle": subtitle,
                    "color": bus_color.get(b.id) if b.is_bus else None,
                    "ok": not problems.get(b.id),
                    "problems": list(problems.get(b.id, [])),
                    "kind": b.kind,
                    "carrier": carrier,
                    "group": bool(members),
                    "members": members,
                    "locked": b.id in diagram.managed,
                }
            )
    edges = [
        {
            "source": e.source,
            "target": e.target,
            "bidirectional": e.bidirectional,
            "color": bus_color.get(e.source if e.source in buses else e.target, _MUTED),
        }
        for e in diagram.edges()
    ]
    library = [
        {
            "preset": key,
            "label": str(spec["label"]),
            "group": str(spec["group"]),
            "column": column_of(_preset_kind(spec)),
        }
        for key, spec in defaults.BLOCK_PRESETS.items()
        if _preset_kind(spec) not in exclude_kinds
    ]
    return {
        "columns": [{"id": c, "label": COLUMN_LABELS[c]} for c in COLUMNS],
        "blocks": blocks,
        "edges": edges,
        "library": library,
        "selected": selected if selected is not None and diagram.has(selected) else None,
        "dark": dark,
    }
