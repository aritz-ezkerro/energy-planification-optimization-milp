"""Visual identity of MILP Energy: brand colours and the logo file to use on each background.

The image files live in ``app/assets/branding/`` (see docs/ARCHITECTURE.md, «Identidad
visual»). They are used as they are: this module only resolves their paths, never edits them.
Pages ask for a symbol through :func:`symbol` instead of hard-coding a file name.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

BRANDING_DIR = Path(__file__).resolve().parent / "assets" / "branding"

#: Main symbol (navy and turquoise on a transparent background).
SYMBOL = BRANDING_DIR / "milp-energy-symbol.png"
#: White monochrome symbol (transparent background) for dark backgrounds.
SYMBOL_WHITE = BRANDING_DIR / "milp-energy-symbol-white.png"
#: Black monochrome symbol (on white, no transparency) for print and monochrome documents.
SYMBOL_BLACK = BRANDING_DIR / "milp-energy-symbol-black.png"
#: Background for the waiting screens (contains the symbol and the name).
BACKGROUND = BRANDING_DIR / "milp-energy-fondo.png"
#: Browser-tab icon: the main symbol scaled down to 128 x 128 px (same design).
FAVICON = BRANDING_DIR / "favicon.png"

NAVY = "#163247"
TURQUOISE = "#16A085"
WHITE = "#FFFFFF"

Background = Literal["light", "dark", "monochrome"]
_SYMBOLS: dict[Background, Path] = {
    "light": SYMBOL,
    "dark": SYMBOL_WHITE,
    "monochrome": SYMBOL_BLACK,
}


def symbol(background: Background = "light") -> Path:
    """Logo file for ``background``: colour on light, white on dark, black for monochrome.

    Falls back to the main symbol when the variant is missing.
    """
    path = _SYMBOLS[background]
    return path if path.is_file() else SYMBOL


def page_icon() -> str:
    """Favicon for ``st.set_page_config``; an emoji when the branding files are missing."""
    for path in (FAVICON, SYMBOL):
        if path.is_file():
            return str(path)
    return "⚡"
