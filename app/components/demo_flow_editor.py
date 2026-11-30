"""Manual check page for the system canvas (not in the app navigation).

Run with ``uv run streamlit run app/components/demo_flow_editor.py``. Actions are applied to
the diagram of a template scenario kept in ``st.session_state``; nothing is written.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from components.flow_editor import flow_editor
from milp_energy import api, viz

DIAGRAM_KEY = "demo_flow_diagram"
SELECTED_KEY = "demo_flow_selected"
LAST_ACTION_KEY = "demo_flow_last_action"
NONCE_KEY = "demo_flow_last_nonce"


def _initial_diagram() -> api.Diagram:
    with tempfile.TemporaryDirectory() as folder:
        files = api.create_project(Path(folder) / "demo", template="community")
        scenario = next(f for f in files if f.parent.name == "scenarios")
        return api.dg.from_scenario(api.load_scenario_raw(scenario))


def _apply(diagram: api.Diagram, action: dict[str, Any]) -> api.Diagram:
    op = action.get("op")
    if op == "select":
        st.session_state[SELECTED_KEY] = action.get("id")
    elif op == "add":
        diagram, added = api.dg.add_block(diagram, str(action["preset"]))
        st.session_state[SELECTED_KEY] = added
    elif op == "connect":
        return api.dg.connect(diagram, action["source"], action["target"])
    elif op == "delete_block":
        return api.dg.delete_block(diagram, action["id"])
    elif op == "delete_edge":
        return api.dg.disconnect(diagram, action["source"], action["target"])
    elif op == "merge":
        return api.dg.merge_buses(diagram, action["source"], action["target"])[0]
    elif op == "split":
        return api.dg.split_group(diagram, action["id"])
    return diagram


st.set_page_config(page_title="Demo del lienzo", layout="wide")
st.title("Demo del lienzo del sistema")

if DIAGRAM_KEY not in st.session_state:
    st.session_state[DIAGRAM_KEY] = _initial_diagram()

left, right = st.columns([3, 1])
with right:
    dark = st.toggle("Modo oscuro", value=st.context.theme.type == "dark")
    height = st.slider("Altura (px)", 300, 900, 720, step=20)
    if st.button("Restablecer"):
        st.session_state[DIAGRAM_KEY] = _initial_diagram()
        st.session_state.pop(LAST_ACTION_KEY, None)

diagram: api.Diagram = st.session_state[DIAGRAM_KEY]
view = viz.diagram_view(
    diagram, api.dg.validate(diagram), selected=st.session_state.get(SELECTED_KEY), dark=dark
)

with left:
    action = flow_editor(view, key="demo_flow_editor", storage_key="demo/flow", height=height)

if action is not None and action.get("nonce") != st.session_state.get(NONCE_KEY):
    st.session_state[NONCE_KEY] = action.get("nonce")
    st.session_state[LAST_ACTION_KEY] = action
    try:
        st.session_state[DIAGRAM_KEY] = _apply(diagram, action)
    except api.DiagramError as exc:
        st.error(str(exc))
    else:
        st.rerun()

with right:
    st.caption("Última acción")
    st.json(st.session_state.get(LAST_ACTION_KEY, {}))
