"""View of the energy-flow diagram for the editor component (Escenario > Diagrama). Pure function.

Same visual language as ``topology_dot``: buses filled with the colour of their carrier,
connections coloured by the bus they touch.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

from milp_energy import defaults
from milp_energy.scenarios.cells import COMMON, SECTOR_LABELS, Cell, CellLink, sections
from milp_energy.scenarios.diagram import (
    COLUMN_LABELS,
    COLUMNS,
    EXPECTED_CARRIER,
    LOAD_TYPES,
    PORTS,
    STORAGE_TYPE,
    SUPPLY_TYPES,
    Block,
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


def _words(*texts: object) -> str:
    """Lower-case ASCII words of ids and names, for keyword matching."""
    joined = " ".join(str(t) for t in texts if t)
    ascii_text = unicodedata.normalize("NFKD", joined).encode("ascii", "ignore").decode()
    return ascii_text.replace("_", " ").replace("-", " ").lower()


#: Component types drawn with one logo whatever their name (any boiler, biomass included, is a
#: converter: design/iconos/README.md).
_TYPE_ICONS = {
    "boiler": "boiler",
    "grid_import": "grid",
    "grid_export": "export",
    "heat_pump": "heat_pump",
    "electric_heater": "resistance",
    "chiller": "chiller",
    "chp": "chp",
}


#: Transport demands, and the words that make one heavy (lorries, coaches, machinery).
_TRANSPORT = (
    r"transport|vehic|movilidad|coche|turismo|\bmotos?\b|furgonet|recarga"
    r"|camion|autobus|tractor|truck"
)
_HEAVY = r"pesad|heavy|camion|autobus|\bbuses\b|tractor|truck|mercanc"


#: Use of a demand by its name, in order; without a match, the vector decides.
_USES = (
    (r"\bacs\b|agua caliente|\bdhw\b", "dhw"),
    (r"calefacc", "heating"),
    (r"industri|proceso|fabrica", "industry"),
)
_CARRIER_USES = {"heat_lt": "heating", "natural_gas": "natural_gas"}


def _demand_icon(words: str, carrier: str) -> str:
    use = next((icon for pattern, icon in _USES if re.search(pattern, words)), None)
    if carrier == "cold" or (not carrier and re.search(r"frio|cold|refriger", words)):
        icon = "cooling"
    elif re.search(_TRANSPORT, words):
        icon = "transport_heavy" if re.search(_HEAVY, words) else "transport_light"
    elif use is not None:
        icon = use
    elif not carrier and re.search(r"calor|heat", words):
        icon = "heating"
    else:
        icon = _CARRIER_USES.get(carrier, "electricity_demand")
    return icon


#: Fuel of a commodity by its name or technology, in order: a fuel wins over the bus vector.
#: Fuels without a logo of their own (hydrogen, coal) are a generic ``supply``.
_FUELS = (
    (r"biog|biometan", "biogas"),
    (r"biomas|pellet|astilla|\blena\b|wood", "biomass"),
    (r"\bglp\b|\blpg\b|propan|butan", "lpg"),
    (r"gasolina|gasoline|petrol\b", "gasoline"),
    (r"gasoleo|gasoil|diesel|fuel ?oil|\bhvo\b", "diesel"),
    (r"hidrogen|hydrogen|\bh2\b|carbon\b|\bcoal\b", "supply"),
)


def _commodity_icon(words: str, carrier: str) -> str:
    for pattern, icon in _FUELS:
        if re.search(pattern, words):
            return icon
    if carrier == "natural_gas" or re.search(r"\bgas\b", words):
        return "natural_gas"
    return "supply"


def _renewable_icon(technology: str, words: str) -> str:
    """Wind (small or large) or PV (rooftop or ground); the technology wins over the name."""
    if re.search(r"wind|eolic", words):
        return "wind_small" if re.search(r"small|mini|pequen|micro", words) else "wind"
    for text in (technology, words):
        if re.search(r"roof|cubierta|tejado", text):
            return "pv_rooftop"
        if re.search(r"ground|suelo|huerta|parque solar|utility", text):
            return "pv_ground"
    return "pv_rooftop"


def icon_key(kind: str, data: dict[str, Any], carrier: str = "", name: str = "") -> str:
    """Logo of a component (file name in ``app/assets/icons``); empty for buses.

    ``carrier`` is the vector of the bus the component is connected to (if any) and ``name`` the
    name it is shown with; both only pick among the logos of one component type.
    """
    words = _words(data.get("id"), name, data.get("description"), data.get("technology"))
    if kind == "commodity":
        icon = _commodity_icon(words, carrier)
    elif kind == "demand":
        icon = _demand_icon(words, carrier)
    elif kind == "renewable":
        icon = _renewable_icon(_words(data.get("technology")), words)
    elif kind == STORAGE_TYPE:
        tank = not carrier and re.search(r"tank|water|termic|deposito", words) is not None
        if carrier == "cold" or (tank and re.search(r"cold|frio", words)):
            icon = "thermal_tank_cold"
        else:
            icon = "thermal_tank" if carrier == "heat_lt" or tank else "battery"
    else:
        icon = "" if kind == "bus" else _TYPE_ICONS.get(kind, "supply")
    return icon


def _ports(block: Block, buses: dict[str, str]) -> list[dict[str, str]]:
    """Connection points of a block: side (``in``, ``out`` or ``both``) and vector."""
    if block.is_bus:
        carrier = str(block.data.get("carrier", ""))
        return [{"side": side, "carrier": carrier} for side in ("in", "out")]
    ports = []
    for port in PORTS.get(block.kind, ()):
        carrier = EXPECTED_CARRIER.get((block.kind, port)) or buses.get(
            str(block.data.get(port)), ""
        )
        if block.kind == STORAGE_TYPE:
            side = "both"
        elif block.kind in LOAD_TYPES or (port == "input" and block.kind not in SUPPLY_TYPES):
            side = "in"
        else:
            side = "out"
        ports.append({"side": side, "carrier": carrier})
    return ports


def diagram_view(
    diagram: Diagram,
    report: DiagramReport | None = None,
    *,
    selected: str | None = None,
    dark: bool = False,
    exclude_kinds: frozenset[str] = frozenset(),
    scope: str | None = None,
    owners: Mapping[str, str] | None = None,
    allowed_presets: frozenset[str] | None = None,
    cell_names: Mapping[str, str] | None = None,
    subtype_names: Mapping[tuple[str, str], str] | None = None,
) -> dict[str, Any]:
    """JSON-serialisable ``view`` for ``app/components/flow_editor.py``.

    With ``scope`` (a cell key) only the blocks that ``owners`` assigns to it are drawn, and
    every edge crossing the boundary ends in a ``kind="port"`` block, one per outside cell and
    vector (``port:<outside cell>:<carrier>``, labelled «→ <cell name> · <vector>» with the
    names of ``cell_names``, falling back to the key); edges that become equal are drawn once
    and two opposite ones become one ``bidirectional`` edge. The view then carries ``level`` =
    ``"cell:<scope>"`` (the top level of :func:`cells_view` is ``"top"``).
    ``allowed_presets`` limits the library to those presets. Without ``scope`` nothing changes.
    At the cell level a component tagged with a building subtype found in ``subtype_names``
    (keyed by (entity id, subtype id)) carries ``subtype`` = ``{"id", "name"}`` and ends its
    subtitle with «· <subtype name>» (the same kind of block; only its label changes).

    Vector groups are flagged (``group``, ``members``); demands generated from the consumptions
    (``diagram.managed``) show their name and are ``locked`` (edited in Consumos), like the
    existing equipment of the building subtypes (``diagram.managed_equipment``). Palette
    presets of ``exclude_kinds`` are left out. Every block carries its logo (``icon``, see
    :func:`icon_key`) and its connection points (``ports``); ``carriers`` gives the colour and
    name of each vector.
    """
    carrier_color = _carrier_colors(dark)
    buses = diagram.buses()
    owner = owners or {}
    inside = {
        b.id for b in diagram.blocks if scope is not None and owner.get(b.id, COMMON) == scope
    }
    bus_color = {b: carrier_color.get(c, _MUTED) for b, c in buses.items()}
    problems = report.blocks if report is not None else {}
    blocks: list[dict[str, Any]] = []
    for column in COLUMNS:
        for b in diagram.column(column):
            if scope is not None and b.id not in inside:
                continue
            members = group_members(diagram, b.id) if b.is_bus else []
            label = block_label(diagram, b.id)
            if b.is_bus:
                carrier = str(b.data.get("carrier", ""))
                subtitle = CARRIER_LABELS.get(carrier, carrier)
                if members:
                    subtitle += " · " + ", ".join(diagram.labels.get(m, m) for m in members)
            else:
                connected = [str(b.data.get(p)) for p in PORTS.get(b.kind, ())]
                carrier = next((buses[c] for c in connected if c in buses), "")
                subtitle = TYPE_LABELS.get(b.kind, b.kind)
                if b.data.get("technology"):
                    subtitle += f" · {b.data['technology']}"
            subtype = None if scope is None else _subtype_of(b, subtype_names)
            if subtype is not None:
                subtitle += f" · {subtype['name']}"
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
                    "carrier": carrier if b.is_bus else "",
                    "icon": icon_key(b.kind, b.data, carrier, label),
                    "ports": _ports(b, buses),
                    "group": bool(members),
                    "members": members,
                    "locked": diagram.is_managed(b.id),
                    **({} if subtype is None else {"subtype": subtype}),
                }
            )
    edges: list[dict[str, Any]] = []
    for e in diagram.edges():
        edge: dict[str, Any] = {
            "source": e.source,
            "target": e.target,
            "bidirectional": e.bidirectional,
            "color": bus_color.get(e.source if e.source in buses else e.target, _MUTED),
            "carrier": buses.get(e.source) or buses.get(e.target, ""),
        }
        if scope is not None and not _cut_to_scope(edge, inside, owner, blocks, cell_names):
            continue
        if scope is not None and _merged(edge, edges):
            continue
        edges.append(edge)
    library = [
        {
            "preset": key,
            "label": str(spec["label"]),
            "group": str(spec["group"]),
            "column": column_of(_preset_kind(spec)),
            "carrier": str(spec["bus"].get("carrier", "")) if "bus" in spec else "",
            "icon": (
                ""
                if "bus" in spec
                else icon_key(
                    _preset_kind(spec),
                    {"id": spec["id"], **spec["component"]},
                    name=str(spec["label"]),
                )
            ),
        }
        for key, spec in defaults.BLOCK_PRESETS.items()
        if _preset_kind(spec) not in exclude_kinds
        and (allowed_presets is None or key in allowed_presets)
    ]
    view: dict[str, Any] = {
        "columns": [{"id": c, "label": COLUMN_LABELS[c]} for c in COLUMNS],
        "blocks": blocks,
        "edges": edges,
        "library": library,
        "carriers": {
            c: {"color": carrier_color[c], "label": CARRIER_LABELS.get(c, c)} for c in CARRIER_ORDER
        },
        "selected": selected if selected is not None and diagram.has(selected) else None,
        "dark": dark,
    }
    if scope is not None:
        # prefixed, so an entity whose id is "top" never reads as the top level
        view["level"] = f"cell:{scope}"
    return view


def _subtype_of(block: Block, names: Mapping[tuple[str, str], str] | None) -> dict[str, str] | None:
    """``{"id", "name"}`` of the building subtype a component is tagged with, if known."""
    tag = block.data.get("subtype")
    if block.is_bus or not tag:
        return None
    name = (names or {}).get((str(block.data.get("entity")), str(tag)))
    return None if name is None else {"id": str(tag), "name": name}


def _carrier_colors(dark: bool) -> dict[str, str]:
    palette = CATEGORICAL_DARK if dark else CATEGORICAL
    return {c: palette[i] for i, c in enumerate(CARRIER_ORDER)}


def _cut_to_scope(
    edge: dict[str, Any],
    inside: set[str],
    owner: Mapping[str, str],
    blocks: list[dict[str, Any]],
    cell_names: Mapping[str, str] | None,
) -> bool:
    """Keep ``edge`` in a cell view: False if it is outside; one that leaves ends in a port."""
    source, target = str(edge["source"]), str(edge["target"])
    near, far = (source, target) if source in inside else (target, source)
    if near not in inside:
        return False
    if far not in inside:
        cell = owner.get(far, COMMON)
        port_id = f"port:{cell}:{edge['carrier']}"
        if not any(blk["id"] == port_id for blk in blocks):
            blocks.append(_port_block(port_id, _cell_name(cell, cell_names), edge))
        edge["source" if far == source else "target"] = port_id
    return True


def _merged(edge: dict[str, Any], edges: list[dict[str, Any]]) -> bool:
    """True if ``edge`` repeats one of ``edges`` (the opposite one becomes bidirectional)."""
    for other in edges:
        if (other["source"], other["target"]) == (edge["source"], edge["target"]):
            other["bidirectional"] = other["bidirectional"] or edge["bidirectional"]
            return True
        if (other["source"], other["target"]) == (edge["target"], edge["source"]):
            other["bidirectional"] = True
            return True
    return False


def _cell_name(key: str, cell_names: Mapping[str, str] | None) -> str:
    """Name a cell is shown with: ``cell_names``, the common cell's label, or the key."""
    if cell_names and key in cell_names:
        return cell_names[key]
    return SECTOR_LABELS[COMMON] if key == COMMON else key


def _port_block(port_id: str, cell_name: str, edge: Mapping[str, Any]) -> dict[str, Any]:
    """Edge block standing for the outside cell ``cell_name`` on the vector of ``edge``."""
    carrier = str(edge["carrier"])
    return {
        "id": port_id,
        "column": "bus",
        "label": f"→ {cell_name} · {CARRIER_LABELS.get(carrier, carrier)}",
        "subtitle": "Otra celda · " + cell_name,
        "color": edge["color"],
        "ok": True,
        "problems": [],
        "kind": "port",
        "carrier": carrier,
        "icon": "",
        "ports": [{"side": side, "carrier": carrier} for side in ("in", "out")],
        "group": False,
        "members": [],
        "locked": True,
    }


def cells_view(
    cells: Sequence[Cell],
    links: Sequence[CellLink],
    owners: Mapping[str, str],
    report: DiagramReport | None = None,
    *,
    labels: Mapping[str, str] | None = None,
    dark: bool = False,
) -> dict[str, Any]:
    """Top-level ``view``: one block per cell, one column per section, links between cells.

    Each cell block carries ``status_text`` («completa» or «N problemas», also at the end of
    its subtitle); each link is ``undirected`` (a shared bus, drawn without arrowheads). Each
    problem is prefixed with the display name of its block (``labels``, e.g. from
    :func:`block_label`), or shown alone when there is none: ids stay out of sight.
    """
    names = labels or {}
    carrier_color = _carrier_colors(dark)
    by_cell: dict[str, list[str]] = {}
    if report is not None:
        for block_id, found in report.blocks.items():
            by_cell.setdefault(owners.get(block_id, COMMON), []).extend(
                f"{names[block_id]}: {p}" if names.get(block_id) else p for p in found
            )
    groups = sections(cells)
    blocks: list[dict[str, Any]] = []
    for key, _label, group in groups:
        for cell in group:
            subtitle = f"{len(cell.equipment)} equipos"
            if cell.units is not None:
                noun = "edificio" if cell.units == 1 else "edificios"
                subtitle = f"{cell.units} {noun} · {subtitle}"
            found = by_cell.get(cell.key, [])
            status = _status_text(len(found))
            blocks.append(
                {
                    "id": f"cell:{cell.key}",
                    "column": key,
                    "label": cell.name,
                    "subtitle": f"{subtitle} · {status}",
                    "status_text": status,
                    "color": None,
                    "ok": not found,
                    "problems": found,
                    "kind": "cell",
                    "carrier": "",
                    "icon": "",
                    "ports": [],
                    "group": False,
                    "members": [],
                    "locked": False,
                }
            )
    edges = [
        {
            "source": f"cell:{link.source}",
            "target": f"cell:{link.target}",
            # a shared bus, not an energy flow: the editor draws it without arrowheads
            "bidirectional": True,
            "undirected": True,
            "color": carrier_color.get(link.carrier, _MUTED),
            "carrier": link.carrier,
        }
        for link in links
    ]
    return {
        "columns": [{"id": key, "label": label} for key, label, _ in groups],
        "blocks": blocks,
        "edges": edges,
        "library": [],
        "carriers": {
            c: {"color": carrier_color[c], "label": CARRIER_LABELS.get(c, c)} for c in CARRIER_ORDER
        },
        "selected": None,
        "dark": dark,
        "level": "top",
    }


def _status_text(problems: int) -> str:
    """«completa» or «N problema(s)»: the state of a cell in its card."""
    if not problems:
        return "completa"
    return f"{problems} problema" + ("" if problems == 1 else "s")
