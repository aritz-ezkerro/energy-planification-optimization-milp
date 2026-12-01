"""Energy supplied to the system by source, and the renewable share K-REN
(docs/MATH_FORMULATION.md §7).

Only *primary* supply counts: grid imports, fuel supplies (``commodity``) and local renewable
generation actually used (curtailed energy is not a flow). Converter outputs and storage
discharge are not counted again, and neither is the ambient heat of heat pumps. Grid imports
count as renewable in the fraction ``defaults.GRID_RENEWABLE_SHARE``.

A ``commodity`` has no renewable flag in the domain, so a fuel is classified by the words of
its name and id: what is not recognised as a bio-fuel counts as non-renewable.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

from milp_energy import defaults

#: Component types that supply primary energy to the system.
SOURCE_TYPES = frozenset({"grid_import", "commodity", "renewable"})


@dataclass(frozen=True)
class SourceFamily:
    key: str
    #: Spanish name shown to the user.
    label: str
    #: Fully renewable; the grid is only partly so (see :func:`renewable_fraction`).
    renewable: bool


#: Display order of the source families (fixed, so that a family keeps its place and colour).
SOURCE_FAMILIES: tuple[SourceFamily, ...] = (
    SourceFamily("solar", "Solar", True),
    SourceFamily("biogas", "Biogás", True),
    SourceFamily("wind", "Eólica", True),
    SourceFamily("biofuel", "Biocombustibles", True),
    SourceFamily("biomass", "Biomasa", True),
    SourceFamily("other_renewable", "Otras renovables", True),
    SourceFamily("oil", "Derivados del petróleo", False),
    SourceFamily("grid", "Compra a la red", False),
    SourceFamily("natural_gas", "Gas natural", False),
    SourceFamily("other_fuel", "Otros combustibles", False),
)
FAMILIES = {f.key: f for f in SOURCE_FAMILIES}

#: Fuel families by name, in order (bio-fuels first: «biodiésel» is not «diésel»).
_FUEL_PATTERNS: tuple[tuple[str, str], ...] = (
    ("biogas", r"\bbio ?gas\b|\bbiometano|\bbiomethane"),
    ("biofuel", r"\bhvo\b|\bbio ?(diesel|etanol|ethanol|combustible|fuel|propano|queroseno)"),
    ("biomass", r"\bbiomas|\blena\b|\bpellets?\b|\bastillas?\b|\bwood"),
    ("natural_gas", r"\bgas natural\b|\bnatural gas\b|\bgnc\b|\bgnl\b|\bred (de )?gas\b"),
    (
        "oil",
        r"\bgasoleo|\bgasolina|\bdiesel|\bglp\b|\blpg\b|\bfuel ?oil|\bpropano|\bbutano"
        r"|\bq(ue|e)roseno|\bkeroseno",
    ),
)
_RENEWABLE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("solar", r"\bpv\b|\bfv\b|solar|fotovolt"),
    ("wind", r"wind|eolic"),
)


def _words(*texts: str) -> str:
    joined = " ".join(t for t in texts if t)
    plain = unicodedata.normalize("NFKD", joined).encode("ascii", "ignore").decode()
    return plain.replace("_", " ").replace("-", " ").lower()


def source_family(component_type: str, *names: str) -> str | None:
    """Family key of a component, from its type and the words of its id, name and technology;
    ``None`` when it is not a primary source."""
    if component_type == "grid_import":
        return "grid"
    if component_type == "renewable":
        patterns, fallback = _RENEWABLE_PATTERNS, "other_renewable"
    elif component_type == "commodity":
        patterns, fallback = _FUEL_PATTERNS, "other_fuel"
    else:
        return None
    words = _words(*names)
    return next((key for key, pattern in patterns if re.search(pattern, words)), fallback)


def renewable_fraction(family: str) -> float:
    """Renewable fraction of the energy of a source family (0 to 1)."""
    if family == "grid":
        return defaults.GRID_RENEWABLE_SHARE
    return 1.0 if FAMILIES[family].renewable else 0.0


def renewable_share(energy_by_family: Mapping[str, float]) -> float:
    """K-REN: renewable primary energy over all primary energy supplied; NaN without supply."""
    total = sum(energy_by_family.values())
    if total <= 1e-9:
        return math.nan
    return sum(v * renewable_fraction(k) for k, v in energy_by_family.items()) / total
