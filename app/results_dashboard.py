"""Top of the results screen: header, five headline cards, «Capacidad instalada» and «Mix de
suministro». Pure presentation of ``api.RunOverview`` as one HTML block (``st.html``).

Text and borders derive from the current text colour, so they follow the light and dark themes;
only the data colours change with ``dark``. Container queries stack cards and panels on narrow
screens.
"""

from __future__ import annotations

from html import escape

from branding import TURQUOISE
from ui_state import fmt

from milp_energy import api
from milp_energy.viz import CARRIER_LABELS

#: Source family -> (light, dark) colour. Steps of the reference categorical palette in an
#: order checked with the dataviz validator (adjacent pairs of the stacked bar).
SOURCE_COLORS: dict[str, tuple[str, str]] = {
    "solar": ("#eda100", "#c98500"),
    "biogas": ("#1baf7a", "#199e70"),
    "wind": ("#2a78d6", "#3987e5"),
    "biofuel": ("#e87ba4", "#d55181"),
    "biomass": ("#008300", "#0ca30c"),
    "other_renewable": ("#52514e", "#c3c2b7"),
    "oil": ("#e34948", "#e66767"),
    "grid": ("#6250d6", "#9085e9"),
    "natural_gas": ("#eb6834", "#d95926"),
    "other_fuel": ("#a5a39c", "#6f6e69"),
}

_CSS = f"""
<style>
.mr {{ container-type: inline-size; }}
.mr-muted {{ color: color-mix(in srgb, currentColor 68%, transparent); }}
.mr-eyebrow {{ font-size: .72rem; font-weight: 600; letter-spacing: .14em;
  text-transform: uppercase; }}
.mr-head {{ display: flex; flex-wrap: wrap; align-items: flex-end; gap: .5rem 1.5rem;
  justify-content: space-between; }}
.mr-head h1 {{ font-size: clamp(1.5rem, 4cqi, 2.3rem); line-height: 1.2; margin: .2rem 0 0;
  padding: 0; }}
.mr-context {{ font-size: .85rem; }}
.mr-cards {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: .75rem; }}
.mr-box {{ border: 1px solid light-dark(#D5DEE5, #2C3F4F); background: light-dark(#fff, #16242F);
  box-shadow: 0 1px 2px rgb(22 50 71 / 7%), 0 4px 14px rgb(22 50 71 / 7%);
  border-radius: .75rem; padding: 1rem 1.1rem; min-width: 0; }}
.mr-cards > :first-child {{ border-top: 4px solid {TURQUOISE};
  background: light-dark(#F0F8F6, #14302F); }}
.mr-value {{ font-size: clamp(1.7rem, 3.4cqi, 2.4rem); font-weight: 700; line-height: 1.15;
  margin: .5rem 0 .35rem; white-space: nowrap; }}
.mr-value small {{ font-size: .9rem; font-weight: 500; margin-left: .3rem; }}
.mr-note {{ font-size: .8rem; line-height: 1.35; }}
.mr-panels {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .75rem;
  margin-top: .75rem; }}
.mr-panels .mr-box {{ padding: 1.25rem 1.35rem; }}
.mr-panels h2 {{ font-size: 1.05rem; margin: 0 0 .25rem; padding: 0; }}
.mr-sub {{ font-size: .78rem; margin-top: 1rem; }}
.mr-row {{ margin-top: .85rem; }}
.mr-line {{ display: flex; justify-content: space-between; align-items: baseline;
  gap: .2rem 1rem; flex-wrap: wrap; font-size: .9rem; }}
.mr-num {{ font-variant-numeric: tabular-nums; white-space: nowrap; margin-left: auto; }}
.mr-new {{ font-size: .8rem; margin-left: .5rem; }}
.mr-track {{ display: flex; gap: 2px; height: .55rem; margin-top: .3rem; }}
.mr-track i {{ display: block; min-width: 2px; border-radius: 2px; }}
.mr-existing {{ background: light-dark(#D8E3EA, #25394A);
  box-shadow: inset 0 0 0 1.5px light-dark(#54708A, #8FA7BA); }}
.mr-added {{ background: light-dark(#0E7C66, #48C9B0); }}
.mr-legend {{ display: flex; gap: 1rem; font-size: .8rem; flex-wrap: wrap; }}
.mr-swatch {{ display: inline-block; width: .7rem; height: .7rem; border-radius: 2px;
  margin-right: .4rem; flex: none; }}
.mr-stack {{ display: flex; gap: 2px; height: 1.6rem; margin: 1rem 0 .5rem;
  border-radius: 4px; overflow: hidden; }}
.mr-stack i {{ display: block; flex-basis: 0; min-width: 2px; }}
.mr-source {{ display: grid; grid-template-columns: auto minmax(0, 1fr) auto 3.8rem;
  gap: .6rem; align-items: baseline; padding: .5rem 0; font-size: .9rem;
  border-bottom: 1px solid color-mix(in srgb, currentColor 10%, transparent); }}
.mr-source .mr-swatch {{ margin: 0; }}
.mr-source b, .mr-source span.mr-num {{ text-align: right; }}
.mr-foot {{ font-size: .75rem; margin-top: .9rem; line-height: 1.4; }}
.mr-scroll {{ overflow-x: auto; }}
.mr-compare {{ width: 100%; border-collapse: separate; border-spacing: 0; }}
.mr-compare th, .mr-compare td {{ padding: .8rem 1rem; text-align: right; vertical-align: top;
  border: 0; border-bottom: 1px solid color-mix(in srgb, currentColor 12%, transparent); }}
.mr-compare th:first-child {{ text-align: left; min-width: 9rem; }}
.mr-compare thead th {{ font-size: .85rem; min-width: 8rem; }}
.mr-compare .mr-big {{ font-size: 1.45rem; font-weight: 700; white-space: nowrap; }}
.mr-compare .mr-big small {{ font-size: .8rem; font-weight: 500; margin-left: .25rem; }}
@container (max-width: 52rem) {{
  .mr-cards {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  .mr-cards > :first-child {{ grid-column: span 2; }}
}}
@container (max-width: 48rem) {{ .mr-panels {{ grid-template-columns: minmax(0, 1fr); }} }}
@container (max-width: 34rem) {{
  .mr-cards {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
}}
@container (max-width: 22rem) {{
  .mr-cards {{ grid-template-columns: minmax(0, 1fr); }}
  .mr-cards > :first-child {{ grid-column: auto; }}
}}
</style>
"""


def number(value: float) -> str:
    """Three significant figures or so, Spanish style, whatever the magnitude."""
    size = abs(value)
    digits = 0 if size >= 100 else 1 if size >= 10 else 2 if size >= 0.1 or size == 0 else 3
    return fmt(value, digits=digits)


def _money(value: float | None) -> tuple[str, str]:
    if value is None:
        return "—", ""
    if abs(value) >= 1e6:
        return fmt(value / 1e6, digits=1), "M€/a"
    if abs(value) >= 1e4:
        return fmt(value / 1e3, digits=1), "k€/a"
    return fmt(value), "€/a"


def _tonnes(value: float | None) -> tuple[str, str]:
    if value is None:
        return "—", ""
    if abs(value) >= 1e6:
        return fmt(value / 1e6, digits=2), "Mt/a"
    if abs(value) >= 1e4:
        return fmt(value / 1e3, digits=1), "kt/a"
    return number(value), "t/a"


def _share(value: float | None) -> tuple[str, str]:
    return ("—", "") if value is None else (fmt(100 * value, digits=1), "%")


def header_html(eyebrow: str, title: str, context: str = "") -> str:
    return (
        f'{_CSS}<div class="mr"><div class="mr-head"><div>'
        f'<div class="mr-eyebrow mr-muted">{escape(eyebrow)}</div>'
        f"<h1>{escape(title)}</h1></div>"
        f'<div class="mr-context mr-muted">{escape(context)}</div></div></div>'
    )


def _card(label: str, value: tuple[str, str], note: str) -> str:
    unit = f"<small class='mr-muted'>{value[1]}</small>" if value[1] else ""
    return (
        f'<div class="mr-box"><div class="mr-eyebrow mr-muted">{label}</div>'
        f'<div class="mr-value">{value[0]}{unit}</div>'
        f'<div class="mr-note mr-muted">{escape(note)}</div></div>'
    )


def _co2_note(overview: api.RunOverview, is_reference: bool, change: float | None) -> str:
    parts = []
    if overview.co2_cap_t is not None:
        parts.append("tope " + " ".join(_tonnes(overview.co2_cap_t)))
    if change is not None:
        sign = "+" if change > 0 else "−" if change < 0 else ""
        parts.append(f"{sign}{fmt(abs(change), percent=True)} frente al escenario actual")
    elif is_reference:
        parts.append("escenario actual (referencia)")
    else:
        parts.append("sin ejecución válida del escenario actual con la que comparar")
    return " · ".join(parts)


def _grid_note(overview: api.RunOverview) -> str:
    share = fmt(overview.grid_renewable_share, percent=True)
    return f"{share} renovable ({overview.grid_renewable_source})"


def _renewable_note(overview: api.RunOverview) -> str:
    if overview.renewable_share is None:
        return "no aplica: no hay suministro de energía"
    note = "de toda la energía suministrada"
    if any(s.key == "grid" for s in overview.sources):
        note += f" · red: {_grid_note(overview)}"
    return note


def _cards(overview: api.RunOverview, is_reference: bool, change: float | None) -> str:
    mean = overview.mean_cost_eur_per_mwh
    cards = [
        _card(
            "Coste anual del sistema",
            _money(overview.cost_eur_per_a),
            "sin demanda servida"
            if mean is None
            else f"{fmt(mean, digits=1)} €/MWh de media por MWh servido",
        ),
        _card(
            "Autoconsumo",
            _share(overview.self_consumption),
            "no aplica: no hay generación eléctrica local"
            if overview.self_consumption is None
            else "de la electricidad generada localmente",
        ),
        _card(
            "Autosuficiencia",
            _share(overview.self_sufficiency),
            "no aplica: no hay consumo eléctrico"
            if overview.self_sufficiency is None
            else "solo eléctrica: consumo no comprado a la red",
        ),
        _card(
            "Parte renovable",
            _share(overview.renewable_share),
            _renewable_note(overview),
        ),
        _card(
            "Emisiones CO₂",
            _tonnes(overview.co2_t_per_a),
            _co2_note(overview, is_reference, change),
        ),
    ]
    return f'<div class="mr-cards">{"".join(cards)}</div>'


def _capacity_rows(rows: tuple[api.CapacityRow, ...], unit: str) -> str:
    largest = max(row.total for row in rows)
    out = []
    for row in rows:
        vector = CARRIER_LABELS.get(row.carrier, row.carrier)
        detail = f"{vector} · {number(row.power)} MW" if row.power is not None else vector
        new = f'<span class="mr-new mr-muted">+{number(row.new)} nuevo</span>' if row.new else ""
        bars = "".join(
            f'<i class="{css}" style="width:{100 * value / largest:.2f}%" '
            f'title="{name}: {number(value)} {unit}"></i>'
            for css, name, value in (
                ("mr-existing", "Existente", row.existing),
                ("mr-added", "Nueva", row.new),
            )
            if value > 1e-3
        )
        out.append(
            f'<div class="mr-row"><div class="mr-line"><span>{escape(row.label)} '
            f'<span class="mr-muted">· {escape(detail)}</span></span>'
            f'<span class="mr-num"><b>{number(row.total)} {unit}</b>{new}</span></div>'
            f'<div class="mr-track">{bars}</div></div>'
        )
    return "".join(out)


def _capacity_panel(overview: api.RunOverview) -> str:
    body = [
        "<h2>Capacidad instalada</h2>",
        '<div class="mr-legend mr-muted">'
        '<span><i class="mr-swatch mr-existing"></i>Existente</span>'
        '<span><i class="mr-swatch mr-added"></i>Nueva</span></div>',
    ]
    if overview.generators:
        body.append('<div class="mr-eyebrow mr-muted mr-sub">Generación y conversión · MW</div>')
        body.append(_capacity_rows(overview.generators, "MW"))
    if overview.storages:
        body.append(
            '<div class="mr-eyebrow mr-muted mr-sub">Almacenamiento · MWh (escala propia)</div>'
        )
        body.append(_capacity_rows(overview.storages, "MWh"))
    if not overview.generators and not overview.storages:
        body.append('<p class="mr-muted">No hay instalaciones de generación ni almacenamiento.</p>')
    links = [
        f"{name} hasta {number(value)} MW"
        for name, value in (
            ("compra", overview.grid_import_mw),
            ("venta", overview.grid_export_mw),
        )
        if value is not None
    ]
    if links:
        body.append(f'<div class="mr-foot mr-muted">Conexión a la red: {" · ".join(links)}.</div>')
    return f'<div class="mr-box">{"".join(body)}</div>'


def _mix_panel(overview: api.RunOverview, dark: bool) -> str:
    body = ["<h2>Mix de suministro</h2>"]
    if not overview.sources:
        body.append('<p class="mr-muted">No hay suministro de energía.</p>')
        return f'<div class="mr-box">{"".join(body)}</div>'
    total = sum(s.energy_mwh for s in overview.sources)
    body.append(
        f'<div class="mr-note mr-muted">Todos los vectores · {number(total / 1000)} GWh/a</div>'
    )
    colors = {s.key: SOURCE_COLORS[s.key][int(dark)] for s in overview.sources}
    segments = "".join(
        f'<i style="flex-grow:{s.share:.5f};background:{colors[s.key]}" '
        f'title="{escape(s.label)}: {fmt(s.share, percent=True)}"></i>'
        for s in overview.sources
    )
    body.append(f'<div class="mr-stack">{segments}</div>')
    for source in overview.sources:
        if source.key == "grid":
            kind = _grid_note(overview)
        else:
            kind = "renovable" if source.renewable_fraction else "no renovable"
        detail = ", ".join(d for d in source.details if d != source.label)
        body.append(
            f'<div class="mr-source">'
            f'<i class="mr-swatch" style="background:{colors[source.key]}"></i>'
            f"<span>{escape(source.label)}"
            f'<br><span class="mr-note mr-muted">{kind}'
            f"{' · ' + escape(detail) if detail else ''}</span></span>"
            f'<span class="mr-num mr-muted">{number(source.energy_mwh / 1000)} GWh</span>'
            f"<b>{fmt(source.share, percent=True)}</b></div>"
        )
    body.append(
        '<div class="mr-foot mr-muted">Energía primaria suministrada en un año, antes de '
        "conversiones. Incluye lo que después se exporta; no incluye vertidos ni el calor "
        "ambiental de las bombas de calor.</div>"
    )
    return f'<div class="mr-box">{"".join(body)}</div>'


def overview_html(
    overview: api.RunOverview, *, is_reference: bool, co2_change: float | None, dark: bool
) -> str:
    return (
        f'{_CSS}<div class="mr">{_cards(overview, is_reference, co2_change)}'
        f'<div class="mr-panels">{_capacity_panel(overview)}'
        f"{_mix_panel(overview, dark)}</div></div>"
    )


def _big(value: tuple[str, str], note: str = "") -> str:
    unit = f"<small class='mr-muted'>{value[1]}</small>" if value[1] else ""
    extra = f'<div class="mr-note mr-muted">{escape(note)}</div>' if note else ""
    return f'<td><div class="mr-big">{value[0]}{unit}</div>{extra}</td>'


def comparison_html(overviews: dict[str, api.RunOverview], reference: str) -> str:
    """The five headline indicators of several runs side by side (runs as columns); the change
    in cost and emissions is relative to the run labelled ``reference``."""
    base = overviews.get(reference)

    def change(label: str, value: float | None, base_value: float | None) -> str:
        if label == reference:
            return "referencia"
        if value is None or base_value is None or abs(base_value) <= 1e-9:
            return ""
        delta = value / base_value - 1.0
        sign = "+" if delta > 0 else "−" if delta < 0 else ""
        return f"{sign}{fmt(abs(delta), percent=True)}"

    rows: list[tuple[str, list[str]]] = [
        (
            "Coste anual del sistema",
            [
                _big(
                    _money(o.cost_eur_per_a),
                    change(k, o.cost_eur_per_a, base.cost_eur_per_a if base else None),
                )
                for k, o in overviews.items()
            ],
        ),
        ("Autoconsumo", [_big(_share(o.self_consumption)) for o in overviews.values()]),
        (
            "Autosuficiencia eléctrica",
            [_big(_share(o.self_sufficiency)) for o in overviews.values()],
        ),
        ("Parte renovable", [_big(_share(o.renewable_share)) for o in overviews.values()]),
        (
            "Emisiones CO₂",
            [
                _big(
                    _tonnes(o.co2_t_per_a),
                    change(k, o.co2_t_per_a, base.co2_t_per_a if base else None),
                )
                for k, o in overviews.items()
            ],
        ),
    ]
    head = "".join(f"<th>{escape(label)}</th>" for label in overviews)
    body = "".join(
        f'<tr><th class="mr-eyebrow mr-muted">{name}</th>{"".join(cells)}</tr>'
        for name, cells in rows
    )
    return (
        f'{_CSS}<div class="mr"><div class="mr-box mr-scroll"><table class="mr-compare">'
        f"<thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table></div></div>"
    )
