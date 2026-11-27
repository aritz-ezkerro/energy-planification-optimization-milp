"""Scenario topology as Graphviz DOT (rendered by ``st.graphviz_chart``). Pure function.

Buses are filled ellipses coloured by energy carrier (fixed order, entity colour); components
are boxes; arrows follow the direction of energy (supply -> bus -> consumer).
"""

from __future__ import annotations

from typing import Any

from milp_energy.viz.figures import CATEGORICAL, CATEGORICAL_DARK

#: Carrier order fixes the colour of each carrier (blue, orange, aqua, yellow).
CARRIER_ORDER = ("electricity", "heat_lt", "cold", "natural_gas")
_DARK_TEXT_FILLS = {"#eda100", "#c98500"}  # yellow: dark label inside the fill
_INK = {False: "#0b0b0b", True: "#f0efec"}
_MUTED = "#898781"

_SUPPLY = {"grid_import", "commodity", "renewable"}
_CONSUME = {"grid_export", "demand"}


def _quote(text: str) -> str:
    """DOT string literal; line breaks become DOT's centred line-break escape."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return '"' + escaped + '"'


def topology_dot(scenario: dict[str, Any], *, dark: bool = False) -> str:
    """DOT graph of a raw scenario dict (as in the YAML); tolerant of incomplete scenarios."""
    palette = CATEGORICAL_DARK if dark else CATEGORICAL
    carrier_color = {c: palette[i] for i, c in enumerate(CARRIER_ORDER)}
    ink = _INK[dark]
    lines = [
        "digraph scenario {",
        '  graph [rankdir=LR, bgcolor="transparent", nodesep=0.3, ranksep=0.8];',
        f'  node [fontname="Segoe UI", fontsize=11, color="{_MUTED}", fontcolor="{ink}"];',
        f'  edge [color="{_MUTED}", arrowsize=0.7];',
    ]
    bus_color: dict[str, str] = {}
    for bus in scenario.get("buses", []) or []:
        bus_id = str(bus.get("id", "?"))
        color = carrier_color.get(str(bus.get("carrier")), _MUTED)
        bus_color[bus_id] = color
        text = "#0b0b0b" if color in _DARK_TEXT_FILLS else "#ffffff"
        label = f"{bus_id}\n({bus.get('carrier', '?')})"
        lines.append(
            f"  {_quote('bus:' + bus_id)} [label={_quote(label)}, shape=ellipse, style=filled, "
            f'fillcolor="{color}", color="{color}", fontcolor="{text}"];'
        )

    def edge(src: str, dst: str, bus: str, extra: str = "") -> None:
        color = bus_color.get(bus, _MUTED)
        lines.append(f'  {_quote(src)} -> {_quote(dst)} [color="{color}"{extra}];')

    for comp in scenario.get("components", []) or []:
        comp_id, kind = str(comp.get("id", "?")), str(comp.get("type", "?"))
        node = "comp:" + comp_id
        lines.append(f"  {_quote(node)} [label={_quote(f'{comp_id}\n{kind}')}, shape=box];")
        if kind in _SUPPLY and comp.get("bus"):
            edge(node, "bus:" + str(comp["bus"]), str(comp["bus"]))
        elif kind in _CONSUME and comp.get("bus"):
            edge("bus:" + str(comp["bus"]), node, str(comp["bus"]))
        elif kind == "storage" and comp.get("bus"):
            edge("bus:" + str(comp["bus"]), node, str(comp["bus"]), ", dir=both")
        else:
            if comp.get("input"):
                edge("bus:" + str(comp["input"]), node, str(comp["input"]))
            for key in ("output", "output_el", "output_heat"):
                if comp.get(key):
                    edge(node, "bus:" + str(comp[key]), str(comp[key]))
    lines.append("}")
    return "\n".join(lines)
