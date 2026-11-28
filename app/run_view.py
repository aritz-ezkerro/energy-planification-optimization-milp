"""View of one finished run (KPIs, flows, capacities, costs, dispatch, storage, slack and
downloads), shared by «Resultados del escenario» and «Resultados de variabilidad»."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st
from ui_state import fmt, is_dark, load_run, status_label

from milp_energy import api, viz

GRID_TYPES = {"grid_import", "grid_export"}


def week_start(container: Any, days: int, *, key: str) -> int:
    """Day (1-based) where the 7-day window starts; no slider if the horizon is one week."""
    if days <= 7:
        return 1
    return int(container.slider("Primer día de la semana mostrada", 1, days - 6, 1, key=key))


def render_run(project: Path, run_id: str, *, key: str = "run") -> None:  # noqa: PLR0915
    """Everything about ``run_id``; widget keys are prefixed with ``key``."""
    run = load_run(str(project), run_id)
    status = str(run.manifest.get("status", ""))
    message = run.manifest.get("message") or ""

    if status == "succeeded":
        gap = run.manifest.get("gap")
        st.success(
            f"Solución correcta · gap {fmt(gap, percent=True) if gap is not None else '0 %'}"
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
    cost, co2 = kpis.get("K-COST", {}), kpis.get("K-CO2", {})
    dark = is_dark()
    weight = float(kpis.get("annual_weight") or 1.0)
    by_type = cost.get("by_type_EUR", {})
    capital = (float(by_type.get("capex", 0.0)) + float(by_type.get("fom", 0.0))) / weight
    operation = sum(float(by_type.get(k, 0.0)) for k in ("var", "co2", "startup")) / weight
    top, middle, bottom = st.columns(4), st.columns(4), st.columns(4)
    top[0].metric("Coste total anualizado (EUR/a)", fmt(cost.get("annualised_EUR_per_a")))
    top[1].metric(
        "Inversión inicial (EUR)",
        fmt(kpis.get("K-INV")),
        help="Capacidad nueva × CAPEX (+ costes fijos), sin anualizar.",
    )
    top[2].metric("Capital + O&M fijo (EUR/a)", fmt(capital))
    top[3].metric("Operación + CO₂ (EUR/a)", fmt(operation))
    middle[0].metric("Emisiones (tCO₂/a)", fmt(co2.get("annualised_t_per_a"), digits=1))
    middle[1].metric("LCOE (EUR/MWh)", fmt(kpis.get("K-LCOE"), digits=1))
    middle[2].metric("LCOH (EUR/MWh)", fmt(kpis.get("K-LCOH"), digits=1))
    middle[3].metric("Autosuficiencia", fmt(kpis.get("K-SS"), percent=True))
    bottom[0].metric("Autoconsumo", fmt(kpis.get("K-SC"), percent=True))
    demand = kpis.get("demand_by_bus_MWh") or {}
    bottom[1].metric(
        "Consumo abastecido (MWh/a)",
        fmt(sum(float(v) for v in demand.values()) / weight),
        help="Suma de todas las demandas (todos los vectores).",
    )
    bottom[2].metric(
        "Vertido renovable (MWh/a)",
        fmt(float((kpis.get("K-CURT") or {}).get("total_MWh", 0.0)) / weight, digits=1),
    )

    tables = run.tables
    tabs = st.tabs(
        ["Flujos", "Capacidades", "Costes", "Despacho", "Almacenamiento", "Holguras", "Exportar"]
    )

    flows = tables["flows"]
    hours = int(flows["t"].max()) + 1
    days = max(1, hours // 24)

    with tabs[0]:
        st.plotly_chart(
            viz.sankey_figure(
                flows,
                buses=run.buses,
                storages=[c for c, t in run.component_types.items() if t == "storage"],
                dt_h=float(kpis.get("horizon_hours") or hours) / hours,
                annual_weight=float(kpis.get("annual_weight") or 1.0),
                dark=dark,
            ),
            width="stretch",
        )
        st.caption(
            "Energía anual (MWh/a) de cada flujo; el color indica el vector energético. Los "
            "almacenamientos aparecen como «carga» y «descarga», y la diferencia son sus pérdidas."
        )

    with tabs[1]:
        caps = tables["capacities"]
        real = caps[~caps["component_id"].map(run.component_types).isin(GRID_TYPES)]
        st.plotly_chart(viz.capacities_figure(real, unit="MW", dark=dark), width="stretch")
        if (real["unit"] == "MWh").any():
            st.plotly_chart(viz.capacities_figure(real, unit="MWh", dark=dark), width="stretch")
        st.dataframe(caps, hide_index=True, width="stretch")
        st.caption("Los límites de importación y exportación de red figuran solo en la tabla.")

    with tabs[2]:
        st.plotly_chart(viz.costs_figure(tables["costs"], dark=dark), width="stretch")
        by_type = cost.get("by_type_EUR", {})
        st.caption(
            "EUR en el horizonte optimizado; la exportación aparece como coste negativo. "
            + " · ".join(f"{k}: {fmt(v, 'EUR')}" for k, v in by_type.items() if v)
        )
        st.dataframe(tables["costs"], hide_index=True, width="stretch")

    with tabs[3]:
        bus_ids = list(run.buses) or sorted(set(flows["target"]) & set(flows["source"]))
        col_bus, col_day = st.columns([1, 3])
        bus = col_bus.selectbox(
            "Bus", bus_ids, format_func=lambda b: f"{b} ({run.buses.get(b, '')})", key=f"{key}-bus"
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
                dark=dark,
            ),
            width="stretch",
        )

    with tabs[4]:
        storage = tables["storage"]
        if storage.empty:
            st.caption("No hay almacenamientos en este escenario.")
        else:
            day_s = week_start(st, days, key=f"{key}-storage_day")
            st.plotly_chart(
                viz.storage_figure(
                    storage, start=(day_s - 1) * 24, hours=min(168, hours), dark=dark
                ),
                width="stretch",
            )

    with tabs[5]:
        slack = api.slack_by_hour(run)
        if slack.empty:
            st.success("La solución no usa holgura: el balance se cumple con suministro real.")
        else:
            energy = slack.groupby(["bus", "kind"])["value_MW"].sum().reset_index()
            st.warning(
                "Hay horas con déficit o exceso no físico. Indican qué bus y qué horas hacen "
                "infactible el escenario (UC-8)."
            )
            st.plotly_chart(viz.slack_figure(slack, dark=dark), width="stretch")
            st.dataframe(energy.rename(columns={"value_MW": "energía (MWh)"}), hide_index=True)

    with tabs[6]:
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
