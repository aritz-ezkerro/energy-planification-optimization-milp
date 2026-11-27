"""Domain-specific exceptions. Messages must be actionable: component, field, expected value."""


class MilpEnergyError(Exception):
    """Base class for all errors raised by milp_energy."""


class ScenarioValidationError(MilpEnergyError):
    """The scenario or its time series violate the schema or physical ranges."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("Scenario validation failed:\n- " + "\n- ".join(problems))


class UnitError(MilpEnergyError):
    """A value has a missing, unknown or incompatible unit."""


class SolverNotAvailableError(MilpEnergyError):
    """The requested solver is not installed or not licensed."""


class InfeasibleModelError(MilpEnergyError):
    """The optimisation model is infeasible."""


class UnboundedModelError(MilpEnergyError):
    """The optimisation model is unbounded (e.g. export pays more than import costs)."""


class NoSolutionError(MilpEnergyError):
    """The solver stopped (time limit, error) without a feasible solution."""


class EnergyBalanceError(MilpEnergyError):
    """A post-solve physical check (V-*) failed; likely a compiler bug."""
