"""Interactive system canvas (Streamlit ``st.components.v2`` custom component).

The component draws the diagram on a free canvas: one card per component (logo
and name) and per bus (shape of its vector), curved links from port to port,
free dragging, pan and zoom. It emits one ``action`` trigger per gesture that
changes the model and holds no model state: the caller applies each action and
passes the new ``view`` on the next rerun.

Where each card sits is purely visual and is not part of the project files: the
browser keeps it (``localStorage``) under ``storage_key``, so moving a card does
not rerun the app and the layout survives a reload.

``view`` keys (JSON-serialisable)::

    columns:  [{"id": str, "label": str}]
    blocks:   [{"id", "column", "label", "subtitle", "color" (str | None),
                "ok": bool, "problems": [str], "kind": str, "carrier": str,
                "icon": str, "ports": [{"side": "in" | "out" | "both", "carrier": str}],
                "group": bool, "members": [str], "locked": bool}]
    edges:    [{"source", "target", "bidirectional": bool, "color": str, "carrier": str,
                "undirected": bool (optional: a shared bus between cells, no arrowheads)}]
    library:  [{"preset", "label", "group", "column", "carrier", "icon"}]  # palette
    carriers: {carrier: {"color": str, "label": str}}
    selected: str | None
    dark:     bool
    level:    str   # optional: "top" (the cells) or "cell:<key>"; absent in the flat diagram

The wrapper adds ``icons`` (data URIs of ``app/assets/icons``), ``storage_key``
and ``height``.

Two block kinds only navigate between levels (``viz.cells_view`` and
``viz.diagram_view(scope=...)``); they are never connected, merged or deleted by hand,
nor are the links that touch them:

- ``kind: "cell"`` (top level, id ``cell:<key>``): wide card with name, subtitle and a
  status line of its own: a ✓ or ! icon (``ok``) followed by ``status_text`` («completa»
  or «N problemas», also at the end of the subtitle); ``problems`` go in its tooltip. It
  can be moved; a click without dragging emits ``enter``. At the top level each sector
  (``columns``) is drawn as a dashed box around the cards of its column, titled with its
  ``label``; the box ignores the pointer and grows to fit its cards when one is dragged.
- ``kind: "port"`` (cell level, id ``port:<cell>:<carrier>``): pill on the border, coloured
  by its vector, one per other cell and vector («→ <cell name> · <vector>»). A click emits
  ``enter``.

The palette is hidden when ``library`` is empty. Positions are kept per level, under
``<storage_key>/<level>`` (``<storage_key>`` alone without ``level``, as before); a cell
level without its own starts from the positions of the flat diagram.

Actions (every one carries a random ``"nonce"`` so replays can be ignored)::

    {"op": "add", "preset": str, "column": str, "index": int}
    {"op": "select", "id": str | None}
    {"op": "connect", "source": str, "target": str}   # in the direction of the energy
    {"op": "delete_block", "id": str}
    {"op": "delete_edge", "source": str, "target": str}
    {"op": "merge", "source": str, "target": str}   # a bus dropped on a bus of its vector
    {"op": "split", "id": str}                      # right click on a vector group
    {"op": "enter", "id": str}                      # click on a "cell" or "port" block
    {"op": "back"}                                  # Esc on the canvas inside a cell level

``locked`` blocks (demands generated from Consumos) have no delete button.
"""

from __future__ import annotations

import base64
from functools import cache
from pathlib import Path
from typing import Any

import streamlit as st

COMPONENT_NAME = "milp_energy_flow_editor"
_ACTION = "action"
ICONS_DIR = Path(__file__).resolve().parents[1] / "assets" / "icons"


def _asset(name: str) -> str:
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


@cache
def icon_uri(name: str) -> str | None:
    """Data URI of the logo ``name`` (a component cannot read the app's files).

    The logos are the SVGs approved in ``design/iconos`` (rules in its README).
    """
    path = ICONS_DIR / f"{name}.svg"
    if not path.is_file():
        return None
    return f"data:image/svg+xml;base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def component_data(view: dict[str, Any], *, storage_key: str, height: int) -> dict[str, Any]:
    """``view`` plus what the frontend needs: the logos it uses, where to keep positions."""
    names = {str(i.get("icon") or "") for i in [*view.get("blocks", []), *view.get("library", [])]}
    icons = {name: uri for name in sorted(names - {""}) if (uri := icon_uri(name))}
    return {**view, "icons": icons, "storage_key": storage_key, "height": int(height)}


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


def flow_editor(
    view: dict[str, Any], *, key: str, storage_key: str | None = None, height: int = 720
) -> dict[str, Any] | None:
    """Mount the editor; return the action the user just did (trigger value) or None.

    ``view`` must be JSON-serialisable (keys in the module docstring). ``storage_key``
    (default ``key``) is ``<project>/<scenario>``: the positions of the cards are kept per
    scenario, and a scenario without its own starts from the last ones of its project.
    ``height`` is the total height in pixels (palette plus canvas).
    """
    result = _mount(
        key=key,
        data=component_data(view, storage_key=storage_key or key, height=height),
        width="stretch",
        height="content",
        on_action_change=_noop,
    )
    action = result.get(_ACTION)
    return action if isinstance(action, dict) else None
