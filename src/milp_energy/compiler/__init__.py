"""Domain -> oemof.solph EnergySystem/Model compiler.

The ONLY subpackage allowed to import oemof.
"""

from milp_energy.compiler.build import (
    SLACK_EXCESS_PREFIX,
    SLACK_SHORTAGE_PREFIX,
    compile_scenario,
    flow_id,
)
from milp_energy.compiler.preprocess import annual_weight, as_array, carnot_cop
from milp_energy.compiler.specs import (
    CompiledModel,
    ConversionSpec,
    FlowKind,
    FlowSpec,
    InvestmentSpec,
    StorageSpec,
)

__all__ = [
    "SLACK_EXCESS_PREFIX",
    "SLACK_SHORTAGE_PREFIX",
    "CompiledModel",
    "ConversionSpec",
    "FlowKind",
    "FlowSpec",
    "InvestmentSpec",
    "StorageSpec",
    "annual_weight",
    "as_array",
    "carnot_cop",
    "compile_scenario",
    "flow_id",
]
