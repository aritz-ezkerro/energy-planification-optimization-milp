"""Inicio: symbol, name, version and a single «Empezar» button (no other options).

The name and the version are interface text (the version comes from ``api.app_version``, that
is, from pyproject.toml); only the symbol is an image, chosen for the theme by ``branding``.
"""

from __future__ import annotations

import streamlit as st
from branding import NAVY, TURQUOISE, WHITE, symbol
from ui_state import PAGE_FILES, is_dark

from milp_energy import api

dark = is_dark()
# Colours follow the theme the browser is actually showing (``light-dark`` reads the
# ``color-scheme`` Streamlit sets), so the text stays legible even if the theme is switched
# from the menu without a rerun; the symbol file is chosen on every run.
st.html(
    f"""
    <style>
      [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {{display: none;}}
      .milp-home {{text-align: center;}}
      .milp-home .milp-name {{
        color: light-dark({NAVY}, {WHITE}); font-size: 2.6rem; font-weight: 600;
        letter-spacing: 0.01em; line-height: 1.2; margin: 0; padding: 0;
      }}
      .milp-home .milp-version {{
        color: {TURQUOISE}; font-size: 0.95rem; font-weight: 600;
        letter-spacing: 0.08em; margin: 0.35rem 0 1.4rem 0;
      }}
      .milp-home .milp-lead {{
        opacity: 0.75; max-width: 34rem; margin: 0 auto; line-height: 1.55;
      }}
      .st-key-start button {{
        background-color: {TURQUOISE}; border-color: {TURQUOISE}; color: {WHITE};
      }}
      .st-key-start button:hover, .st-key-start button:focus-visible {{
        background-color: light-dark({NAVY}, {WHITE});
        border-color: light-dark({NAVY}, {WHITE});
        color: light-dark({WHITE}, {NAVY});
      }}
    </style>
    """
)
with st.container(horizontal_alignment="center", gap="small"):
    st.space("large")
    logo = symbol("dark" if dark else "light")
    if logo.is_file():
        st.image(str(logo), width=200, alt="Símbolo de MILP Energy")
    st.markdown(
        '<div class="milp-home">'
        '<p class="milp-name" role="heading" aria-level="1">MILP Energy</p>'
        f'<p class="milp-version">v.{api.app_version()}</p>'
        '<p class="milp-lead">Planificación y optimización de la descarbonización de '
        "edificios y distritos: define el proyecto y sus escenarios, recoge los consumos, "
        "diseña el sistema energético y compara las soluciones óptimas.</p>"
        "</div>",
        unsafe_allow_html=True,
    )
    st.space("small")
    if st.button("Empezar", key="start", icon=":material/arrow_forward:", width=240):
        st.switch_page(PAGE_FILES["proyectos"])
