"""Phase 0 smoke test: a minimal oemof.solph model solved with HiGHS.

1 bus, 1 grid source at 100 EUR/MWh, 1 fixed demand of 1 MW over 24 h.
Expected: objective = 24 h * 1 MW * 100 EUR/MWh = 2400 EUR and the grid supplies 1 MW every hour.
"""

import pytest

solph = pytest.importorskip("oemof.solph")

HOURS = 24
PRICE = 100.0  # EUR/MWh
DEMAND = 1.0  # MW
# solph 0.6.x routes solver="highs" to Pyomo's appsi Highs interface (highspy) directly.
# "appsi_highs" goes through SolverFactory(solver_io=...), which that interface rejects.
HIGHS_SOLVER = "highs"


@pytest.mark.solver
def test_minimal_model_solves_with_highs() -> None:
    timeindex = solph.create_time_index(year=2025, number=HOURS)
    es = solph.EnergySystem(timeindex=timeindex, infer_last_interval=False)

    bel = solph.buses.Bus(label="el")
    grid = solph.components.Source(
        label="grid_import", outputs={bel: solph.flows.Flow(variable_costs=PRICE)}
    )
    demand = solph.components.Sink(
        label="demand_el",
        inputs={bel: solph.flows.Flow(nominal_capacity=DEMAND, fix=[1.0] * HOURS)},
    )
    es.add(bel, grid, demand)

    model = solph.Model(es)
    results = model.solve(solver=HIGHS_SOLVER)

    assert bool(results.solver["optimal"])
    assert results.solver["termination_condition"] == "optimal"
    assert results.solver["objective"] == pytest.approx(HOURS * DEMAND * PRICE, rel=1e-9)

    flows = results["flow"]
    grid_flow = flows[(grid, bel)]
    assert len(grid_flow) == HOURS
    assert grid_flow.to_numpy() == pytest.approx([DEMAND] * HOURS, rel=1e-9)
