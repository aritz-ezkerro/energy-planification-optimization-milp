"""Shared look of the pages: one style sheet and the few visual blocks several views use.

Presentation only. Colours are written with ``light-dark`` so they follow the theme the browser
shows; the palette is the one of ``.streamlit/config.toml``. Selectors use the ``st-key-*``
classes of keyed containers where possible; the ``data-testid`` ones are Streamlit internals and
may need a look after an upgrade (the app stays usable without them).
"""

from __future__ import annotations

from html import escape
from pathlib import Path

import streamlit as st
from branding import TURQUOISE

ILLUSTRATIONS = Path(__file__).resolve().parent / "assets" / "illustrations"

_SURFACE = "light-dark(#FFFFFF, #16242F)"
_LINE = "light-dark(#D5DEE5, #2C3F4F)"
_SHADOW = "light-dark(rgb(22 50 71 / 7%), rgb(0 0 0 / 28%))"

_CSS = f"""
<style>
[data-testid="stMainBlockContainer"] {{ max-width: 68rem; }}
[data-testid="stMain"] h1 {{ letter-spacing: -0.015em; padding-bottom: .55rem;
  position: relative; }}
[data-testid="stMain"] [data-testid="stHeading"] h1::after {{ content: ""; position: absolute;
  left: 0; bottom: 0; width: 2.75rem; height: 4px; border-radius: 2px;
  background: {TURQUOISE}; }}
[data-testid="stMetric"], [class*="st-key-card-"], .st-key-scenario-active {{
  background: {_SURFACE}; box-shadow: 0 1px 2px {_SHADOW}, 0 4px 14px {_SHADOW};
  border-radius: 12px; }}
[class*="st-key-card-"] {{ transition: border-color .12s, box-shadow .12s; }}
[class*="st-key-card-"]:hover {{ border-color: {TURQUOISE}; }}
.st-key-scenario-active {{ border: 2px solid {TURQUOISE}; }}
[data-testid="stExpander"] details {{ border-radius: 12px; border-color: {_LINE}; }}
[data-testid="stMain"] button {{ transition: background-color .12s, border-color .12s; }}
.milp-brand {{ font-size: 1.15rem; font-weight: 700; letter-spacing: -0.01em;
  color: light-dark(#163247, #E8EEF2); padding-bottom: .6rem;
  border-bottom: 1px solid {_LINE}; }}
.milp-brand span {{ color: light-dark(#0E7C66, #48C9B0); }}
.milp-empty {{ text-align: center; }}
.milp-empty b {{ display: block; font-size: 1.1rem; }}
.milp-empty p {{ margin: .25rem auto 0; max-width: 30rem; opacity: .75; }}
@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; }} }}
</style>
"""


def apply() -> None:
    """The style sheet of the app; called once per run by the entry point."""
    st.html(_CSS)


def brand() -> None:
    """Name of the app at the top of the sidebar (the logo alone is a small symbol)."""
    st.html('<div class="milp-brand">MILP <span>Energy</span></div>')


def how_it_works(text: str) -> None:
    """The explanation of a step, one click away instead of ahead of the task."""
    with st.popover("Cómo funciona", icon=":material/help:", type="tertiary"):
        st.markdown(text)


def illustration(name: str, *, dark: bool, width: int = 160) -> None:
    """``<name>_light.svg`` or ``_dark.svg``; decorative, so nothing is shown if missing."""
    path = ILLUSTRATIONS / f"{name}_{'dark' if dark else 'light'}.svg"
    if path.is_file():
        st.image(str(path), width=width, alt="")


def empty_state(name: str, title: str, text: str, *, dark: bool) -> None:
    """A page or section with nothing yet: illustration, what is missing and what to do."""
    with st.container(horizontal_alignment="center", gap="small"):
        illustration(name, dark=dark)
        st.html(f'<div class="milp-empty"><b>{escape(title)}</b><p>{escape(text)}</p></div>')
