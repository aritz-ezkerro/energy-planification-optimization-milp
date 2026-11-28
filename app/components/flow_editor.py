"""Interactive flow editor (Streamlit ``st.components.v2`` custom component).

The component draws a three-column diagram (technologies, buses, loads) and
emits one ``action`` trigger per user gesture. It holds no model state: the
caller applies each action to its own model and passes the new ``view`` on the
next rerun.

``view`` keys (JSON-serialisable)::

    columns:  [{"id": str, "label": str}]               # left to right
    blocks:   [{"id", "column", "label", "subtitle", "color" (str | None),
                "ok": bool, "problems": [str], "kind": str, "carrier": str,
                "group": bool, "members": [str], "locked": bool}]  # order = order in column
    edges:    [{"source", "target", "bidirectional": bool, "color": str}]
    library:  [{"preset", "label", "group", "column"}]  # palette buttons
    selected: str | None
    dark:     bool

Blocks in the column with id ``"bus"`` are drawn as filled pills.

Actions (every one carries a random ``"nonce"`` so replays can be ignored)::

    {"op": "add", "preset": str, "column": str, "index": int}
    {"op": "select", "id": str | None}
    {"op": "move", "id": str, "index": int}
    {"op": "connect", "source": str, "target": str}
    {"op": "delete_block", "id": str}
    {"op": "delete_edge", "source": str, "target": str}
    {"op": "merge", "source": str, "target": str}   # a bus dropped on a bus of its vector
    {"op": "split", "id": str}                      # right click on a vector group

``locked`` blocks (demands generated from Consumos) have no delete button.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

COMPONENT_NAME = "milp_energy_flow_editor"
_ACTION = "action"


def _asset(name: str) -> str:
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


# Registered once at import time; Streamlit re-registers it on the active
# runtime when the component is mounted (see ``st.components.v2.component``).
_mount = st.components.v2.component(
    COMPONENT_NAME,
    js=_asset("flow_editor.js"),
    css=_asset("flow_editor.css"),
    isolate_styles=True,
)


def _noop() -> None:
    """Callback required by Streamlit to register the ``action`` trigger."""


def flow_editor(view: dict[str, Any], *, key: str, height: int = 560) -> dict[str, Any] | None:
    """Mount the editor; return the action the user just did (trigger value) or None.

    ``view`` must be JSON-serialisable (keys in the module docstring).
    ``height`` is the total height in pixels (palette
    plus canvas); the canvas scrolls vertically when the blocks do not fit.
    """
    result = _mount(
        key=key,
        data={**view, "height": int(height)},
        width="stretch",
        height="content",
        on_action_change=_noop,
    )
    action = result.get(_ACTION)
    return action if isinstance(action, dict) else None
