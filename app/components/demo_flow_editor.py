"""Manual check page for the flow editor (not in the app navigation).

Run with ``uv run streamlit run app/components/demo_flow_editor.py``. Actions are
applied to a copy of the view kept in ``st.session_state`` with simple demo
logic (no validation beyond basic consistency).
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from components.flow_editor import flow_editor

VIEW_KEY = "demo_flow_view"
LAST_ACTION_KEY = "demo_flow_last_action"
NONCE_KEY = "demo_flow_last_nonce"

ELEC = "#2a78d6"
HEAT = "#eda100"
GAS = "#7a7a7a"

LIBRARY: list[dict[str, Any]] = [
    {"preset": "pv", "label": "FV", "group": "Generación local", "column": "tech"},
    {"preset": "chp", "label": "Cogeneración", "group": "Generación local", "column": "tech"},
    {"preset": "heatpump", "label": "Bomba de calor", "group": "Conversión", "column": "tech"},
    {"preset": "boiler", "label": "Caldera", "group": "Conversión", "column": "tech"},
    {"preset": "battery", "label": "Batería", "group": "Almacenamiento", "column": "tech"},
    {"preset": "grid", "label": "Red eléctrica", "group": "Mercado", "column": "tech"},
    {"preset": "bus_elec", "label": "Bus eléctrico", "group": "Buses", "column": "bus"},
    {"preset": "bus_heat", "label": "Bus térmico", "group": "Buses", "column": "bus"},
    {"preset": "load_elec", "label": "Demanda eléctrica", "group": "Consumos", "column": "load"},
    {"preset": "load_heat", "label": "Demanda térmica", "group": "Consumos", "column": "load"},
]


def _block(
    block_id: str, column: str, subtitle: str, color: str | None, *, ok: bool = True
) -> dict[str, Any]:
    return {
        "id": block_id,
        "column": column,
        "label": block_id,
        "subtitle": subtitle,
        "color": color,
        "ok": ok,
        "problems": [] if ok else ["Falta la serie de perfil", "Capacidad máxima no definida"],
        "kind": column,
    }


def _initial_view() -> dict[str, Any]:
    return {
        "columns": [
            {"id": "tech", "label": "Tecnología"},
            {"id": "bus", "label": "Bus"},
            {"id": "load", "label": "Consumos"},
        ],
        "blocks": [
            _block("pv_individual", "tech", "Renovable · pv_rooftop", ELEC),
            _block("heatpump", "tech", "Conversión · hp_air_water", HEAT),
            _block("battery", "tech", "Almacenamiento · li_ion", ELEC),
            _block("gas_boiler", "tech", "Conversión · boiler_gas", HEAT, ok=False),
            _block("bus_elec_res", "bus", "Electricidad", ELEC),
            _block("bus_heat", "bus", "Calor", HEAT),
            _block("bus_gas", "bus", "Gas natural", GAS),
            _block("bus_elec_grid", "bus", "Electricidad (red)", ELEC),
            _block("demand_elec", "load", "Demanda · perfil residencial", ELEC),
            _block("demand_heat", "load", "Demanda · calefacción", HEAT),
            _block("demand_dhw", "load", "Demanda · ACS", HEAT),
            _block("export_elec", "load", "Exportación", ELEC),
        ],
        "edges": [
            {
                "source": "pv_individual",
                "target": "bus_elec_res",
                "bidirectional": False,
                "color": ELEC,
            },
            {"source": "bus_elec_res", "target": "heatpump", "bidirectional": False, "color": ELEC},
            {"source": "heatpump", "target": "bus_heat", "bidirectional": False, "color": HEAT},
            {"source": "battery", "target": "bus_elec_res", "bidirectional": True, "color": ELEC},
            {"source": "bus_gas", "target": "gas_boiler", "bidirectional": False, "color": GAS},
            {"source": "gas_boiler", "target": "bus_heat", "bidirectional": False, "color": HEAT},
            {
                "source": "bus_elec_res",
                "target": "demand_elec",
                "bidirectional": False,
                "color": ELEC,
            },
            {"source": "bus_heat", "target": "demand_heat", "bidirectional": False, "color": HEAT},
            {"source": "bus_heat", "target": "demand_dhw", "bidirectional": False, "color": HEAT},
            {
                "source": "bus_elec_res",
                "target": "export_elec",
                "bidirectional": False,
                "color": ELEC,
            },
        ],
        "library": LIBRARY,
        "selected": None,
        "dark": False,
    }


def _column_blocks(view: dict[str, Any], column: str) -> list[dict[str, Any]]:
    return [b for b in view["blocks"] if b["column"] == column]


def _insert_in_column(view: dict[str, Any], block: dict[str, Any], index: int) -> None:
    others = [b for b in view["blocks"] if b["id"] != block["id"]]
    same = [b for b in others if b["column"] == block["column"]]
    index = max(0, min(index, len(same)))
    if index < len(same):
        pos = others.index(same[index])
    elif same:
        pos = others.index(same[-1]) + 1
    else:
        pos = len(others)
    others.insert(pos, block)
    view["blocks"] = others


def _bus_color(view: dict[str, Any], block_id: str) -> str:
    for b in view["blocks"]:
        if b["id"] == block_id and b["column"] == "bus" and b["color"]:
            return str(b["color"])
    return "#898781"


def _apply(view: dict[str, Any], action: dict[str, Any]) -> None:
    op = action.get("op")
    ids = {b["id"] for b in view["blocks"]}
    if op == "add":
        preset = next(p for p in LIBRARY if p["preset"] == action["preset"])
        n = 1
        while f"{preset['preset']}_{n}" in ids:
            n += 1
        new_id = f"{preset['preset']}_{n}"
        color = ELEC if "elec" in preset["preset"] or preset["preset"] == "pv" else None
        block = _block(new_id, preset["column"], f"{preset['group']} · {preset['label']}", color)
        _insert_in_column(view, block, int(action.get("index", 0)))
        view["selected"] = new_id
    elif op == "select":
        view["selected"] = action.get("id")
    elif op == "move":
        block = next((b for b in view["blocks"] if b["id"] == action["id"]), None)
        if block is not None:
            _insert_in_column(view, block, int(action["index"]))
    elif op == "connect":
        src, tgt = action["source"], action["target"]
        if src in ids and tgt in ids:
            exists = any(e["source"] == src and e["target"] == tgt for e in view["edges"])
            if not exists:
                bus = tgt if src not in {b["id"] for b in _column_blocks(view, "bus")} else src
                view["edges"].append(
                    {
                        "source": src,
                        "target": tgt,
                        "bidirectional": False,
                        "color": _bus_color(view, bus),
                    }
                )
    elif op == "delete_block":
        bid = action["id"]
        view["blocks"] = [b for b in view["blocks"] if b["id"] != bid]
        view["edges"] = [e for e in view["edges"] if bid not in (e["source"], e["target"])]
        if view["selected"] == bid:
            view["selected"] = None
    elif op == "delete_edge":
        view["edges"] = [
            e
            for e in view["edges"]
            if not (e["source"] == action["source"] and e["target"] == action["target"])
        ]


st.set_page_config(page_title="Demo editor de flujos", layout="wide")
st.title("Demo del editor de flujos")

if VIEW_KEY not in st.session_state:
    st.session_state[VIEW_KEY] = _initial_view()

left, right = st.columns([3, 1])
with right:
    dark = st.toggle("Modo oscuro", value=st.context.theme.type == "dark")
    height = st.slider("Altura (px)", 300, 900, 560, step=20)
    if st.button("Restablecer"):
        st.session_state[VIEW_KEY] = _initial_view()
        st.session_state.pop(LAST_ACTION_KEY, None)

view = copy.deepcopy(st.session_state[VIEW_KEY])
view["dark"] = dark

with left:
    action = flow_editor(view, key="demo_flow_editor", height=height)

if action is not None and action.get("nonce") != st.session_state.get(NONCE_KEY):
    st.session_state[NONCE_KEY] = action.get("nonce")
    st.session_state[LAST_ACTION_KEY] = action
    _apply(st.session_state[VIEW_KEY], action)
    st.rerun()

with right:
    st.caption("Última acción")
    st.json(st.session_state.get(LAST_ACTION_KEY, {}))
