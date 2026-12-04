"""View of one finished run (headline cards, installed capacity and supply mix, then more KPIs,
dispatch, costs, flows, storage, slack and downloads), shared by «Resultados del escenario» and
«Resultados de variabilidad»."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cells_view
import pandas as pd
import streamlit as st
from results_dashboard import overview_html
from ui_state import fmt, is_dark, load_overview, load_run, status_label

from milp_energy import api, viz
from milp_energy.viz import CARRIER_LABELS, TYPE_LABELS

GRID_TYPES = {"grid_import", "grid_export"}


def week_start(container: Any, days: int, *, key: str) -> int:
    """Day (1-based) where the 7-day window starts; no slider if the horizon is one week."""
    if days <= 7:
        return 1
    return int(container.slider("Primer día de la semana mostrada", 1, days - 6, 1, key=key))


def block_names(scenario: Path) -> dict[str, str]:
    """Names the current design gives to its components and buses; the ones it has no name
    for are left out (``api.run_names`` completes them from each run)."""
    try:
        diagram = api.load_diagram(scenario)
    except (api.MilpEnergyError, OSError, ValueError):
        return {}
    names = {b.id: viz.block_label(diagram, b.id) for b in diagram.blocks}
    # an id or a generic «Bus de <vector>» says less than what the run itself knows
    return {i: n for i, n in names.items() if n != i and not n.startswith("Bus de ")}


def flow_name(flow: object, names: dict[str, str]) -> object:
    """``"pv->bus_el"`` -> «Fotovoltaica → Bus de electricidad» (None stays None)."""
    if not isinstance(flow, str):
        return flow
    return " → ".join(names.get(part, part) for part in flow.split("->"))


def _named(table: pd.DataFrame, names: dict[str, str], types: dict[str, str]) -> pd.DataFrame:
    """Result table with «Componente» (name) and «Tipo» instead of ``component_id``."""
    out = table.copy()
    ids = out.pop("component_id")
    out.insert(0, "Tipo", ids.map(lambda i: TYPE_LABELS.get(types.get(i, ""), "")))
    out.insert(0, "Componente", ids.map(lambda i: names.get(i, i)))
    return out


def render_run(  # noqa: PLR0912, PLR0915
    project: Path, run_id: str, *, key: str = "run", names: dict[str, str] | None = None
) -> None:
    """Everything about ``run_id``; widget keys are prefixed with ``key``. ``names`` maps
    component and bus ids to the names of the current design (see :func:`block_names`)."""
    run = load_run(str(project), run_id)
    names = api.run_names(run, names or {})
    status = str(run.manifest.get("status", ""))
    message = run.manifest.get("message") or ""

    if status == "succeeded":
        gap = run.manifest.get("gap")
        st.caption(
            ":green[:material/check_circle: Solución correcta] · gap "
            f"{fmt(gap, percent=True) if gap is not None else '0 %'}"
        )
    elif status == "succeeded_with_slack":
        st.warning(f"Solución NO física: usa holgura. {message}", icon=":material/warning:")
    elif status == "succeeded_suboptimal":
        st.warning(f"Solución válida pero subóptima. {message}", icon=":material/hourglass_bottom:")
    else:
        st.error(f"{status_label(status)}: {message}", icon=":material/error:")

    if not run.has_results:
        st.caption("Esta ejecución no tiene resultados que mostrar. Revisa el manifiesto:")
        st.json(run.manifest, expanded=False)
        return

    kpis = run.kpis or {}
    cost = kpis.get("K-COST", {})
    dark = is_dark()
    weight = float(kpis.get("annual_weight") or 1.0)
    by_type = cost.get("by_type_EUR", {})
    capital = (float(by_type.get("capex", 0.0)) + float(by_type.get("fom", 0.0))) / weight
    operation = sum(float(by_type.get(k, 0.0)) for k in ("var", "co2", "startup")) / weight
    overview, is_reference, co2_change = load_overview(str(project), run_id)
    st.html(overview_html(overview, is_reference=is_reference, co2_change=co2_change, dark=dark))

    st.subheader("Soluciones por edificio")
    run_cells = api.run_cells(run)
    if any(cell.equipment for cell in run_cells):
        st.caption(
            "Equipos instalados en cada tipo de edificio: lo que ya existía, lo nuevo y el total, "
            "con la media por edificio. Los equipos comunes y externos solo muestran el total."
        )
        cells_view.render_sections(
            api.cell_sections(run_cells),
            key=f"{key}-cells",
            table_of=cells_view.result_table,
            empty="Sin equipos instalados.",
        )
    else:
        st.caption("Esta ejecución no tiene equipos que asignar a un tipo de edificio.")

    st.subheader("Más indicadores")
    demand = kpis.get("demand_by_bus_MWh") or {}
    with st.container(horizontal=True):
        st.metric(
            "Inversión inicial (EUR)",
            fmt(kpis.get("K-INV")),
            help="Capacidad nueva × CAPEX (+ costes fijos), sin anualizar.",
            border=True,
            width=230,
        )
        st.metric("Capital + O&M fijo (EUR/a)", fmt(capital), border=True, width=230)
        st.metric("Operación + CO₂ (EUR/a)", fmt(operation), border=True, width=230)
        st.metric("LCOE (EUR/MWh)", fmt(kpis.get("K-LCOE"), digits=1), border=True, width=230)
        st.metric("LCOH (EUR/MWh)", fmt(kpis.get("K-LCOH"), digits=1), border=True, width=230)
        st.metric(
            "Consumo abastecido (MWh/a)",
            fmt(sum(float(v) for v in demand.values()) / weight),
            help="Suma de todas las demandas (todos los vectores).",
            border=True,
            width=230,
        )
        st.metric(
            "Vertido renovable (MWh/a)",
            fmt(float((kpis.get("K-CURT") or {}).get("total_MWh", 0.0)) / weight, digits=1),
            border=True,
            width=230,
        )

    st.subheader("Detalle")
    tables = run.tables
    tab_dispatch, tab_costs, tab_flows, tab_caps, tab_storage, tab_slack, tab_export = st.tabs(
        ["Despacho", "Costes", "Flujos", "Capacidades", "Almacenamiento", "Holguras", "Exportar"]
    )

    flows = tables["flows"]
    hours = int(flows["t"].max()) + 1
    days = max(1, hours // 24)

    with tab_flows:
        st.plotly_chart(
            viz.sankey_figure(
                flows,
                buses=run.buses,
                storages=[c for c, t in run.component_types.items() if t == "storage"],
                dt_h=float(kpis.get("horizon_hours") or hours) / hours,
                annual_weight=float(kpis.get("annual_weight") or 1.0),
                names=names,
                dark=dark,
            ),
            width="stretch",
        )
        st.caption(
            "Energía anual (MWh/a) de cada flujo; el color indica el vector energético. Los "
            "almacenamientos aparecen como «carga» y «descarga», y la diferencia son sus pérdidas."
        )

    with tab_caps:
        caps = tables["capacities"]
        real = caps[~caps["component_id"].map(run.component_types).isin(GRID_TYPES)]
        shown = real.assign(
            component_id=real["component_id"].map(lambda i: names.get(i, i)),
            flow_id=real["flow_id"].map(lambda f: flow_name(f, names)),
        )
        st.plotly_chart(viz.capacities_figure(shown, unit="MW", dark=dark), width="stretch")
        if (real["unit"] == "MWh").any():
            st.plotly_chart(viz.capacities_figure(shown, unit="MWh", dark=dark), width="stretch")
        st.dataframe(
            _named(caps.drop(columns=["flow_id"], errors="ignore"), names, run.component_types),
            hide_index=True,
            width="stretch",
            column_config={
                "unit": st.column_config.TextColumn("Unidad"),
                "existing": st.column_config.NumberColumn("Existente", format="%.3f"),
                "new": st.column_config.NumberColumn("Nueva", format="%.3f"),
                "total": st.column_config.NumberColumn("Total", format="%.3f"),
                "installed": st.column_config.CheckboxColumn("Instalada"),
            },
        )
        st.caption("Los límites de importación y exportación de red figuran solo en la tabla.")

    with tab_costs:
        costs = tables["costs"]
        st.plotly_chart(
            viz.costs_figure(
                costs.assign(component_id=costs["component_id"].map(lambda i: names.get(i, i))),
                dark=dark,
            ),
            width="stretch",
        )
        by_type = cost.get("by_type_EUR", {})
        st.caption(
            "EUR en el horizonte optimizado; la exportación aparece como coste negativo. "
            + " · ".join(
                f"{viz.COST_TYPES_ES.get(k, k)}: {fmt(v, 'EUR')}" for k, v in by_type.items() if v
            )
        )
        named_costs = _named(costs, names, run.component_types)
        named_costs["cost_type"] = named_costs["cost_type"].map(
            lambda c: viz.COST_TYPES_ES.get(c, c)
        )
        st.dataframe(
            named_costs,
            hide_index=True,
            width="stretch",
            column_config={
                "cost_type": st.column_config.TextColumn("Concepto"),
                "value_EUR": st.column_config.NumberColumn("Importe (EUR)", format="%.0f"),
            },
        )

    with tab_dispatch:
        bus_ids = list(run.buses) or sorted(set(flows["target"]) & set(flows["source"]))
        col_bus, col_day = st.columns([1, 3])
        bus = col_bus.selectbox(
            "Bus",
            bus_ids,
            format_func=lambda b: (
                f"{names.get(b, b)} ({CARRIER_LABELS.get(run.buses.get(b, ''), '')})"
            ).replace(" ()", ""),
            key=f"{key}-bus",
        )
        day = week_start(col_day, days, key=f"{key}-dispatch_day")
        start = (day - 1) * 24
        st.plotly_chart(
            viz.dispatch_figure(
                flows,
                bus,
                start=start,
                hours=min(168, hours),
                order=list(run.component_types),
                names=names,
                dark=dark,
            ),
            width="stretch",
        )

    with tab_storage:
        storage = tables["storage"]
        if storage.empty:
            st.caption("No hay almacenamientos en este escenario.")
        else:
            day_s = week_start(st, days, key=f"{key}-storage_day")
            st.plotly_chart(
                viz.storage_figure(
                    storage,
                    start=(day_s - 1) * 24,
                    hours=min(168, hours),
                    names=names,
                    dark=dark,
                ),
                width="stretch",
            )

    with tab_slack:
        slack = api.slack_by_hour(run)
        if slack.empty:
            st.success("La solución no usa holgura: el balance se cumple con suministro real.")
        else:
            energy = slack.groupby(["bus", "kind"])["value_MW"].sum().reset_index()
            st.warning(
                "Hay horas con déficit o exceso no físico. Indican qué bus y qué horas hacen "
                "infactible el escenario."
            )
            st.plotly_chart(viz.slack_figure(slack, names=names, dark=dark), width="stretch")
            energy["bus"] = energy["bus"].map(lambda b: names.get(b, b))
            energy["kind"] = energy["kind"].map({"shortage": "déficit", "excess": "exceso"})
            st.dataframe(
                energy.rename(columns={"bus": "Bus", "kind": "Tipo", "value_MW": "energía (MWh)"}),
                hide_index=True,
            )

    with tab_export:
        for name, label, mime in (
            (
                "results.xlsx",
                "Resultados (Excel)",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            ("manifest.json", "Manifiesto (JSON)", "application/json"),
            ("kpis.json", "KPIs (JSON)", "application/json"),
            ("model.lp", "Modelo (.lp)", "text/plain"),
            ("solver.log", "Log del solver", "text/plain"),
        ):
            path = run.file(name)
            if path is not None:
                st.download_button(
                    label,
                    path.read_bytes(),
                    file_name=f"{run_id}_{name}",
                    mime=mime,
                    key=f"{key}-dl-{name}",
                )
        st.json(run.manifest, expanded=False)
