"""Enforces the dependency rules of docs/ARCHITECTURE.md §2 by parsing imports with ast."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "milp_energy"

# Third-party packages and the only subpackages allowed to import them.
RESTRICTED_THIRD_PARTY: dict[str, set[str]] = {
    "oemof": {"compiler"},
    "pyomo": {"compiler", "solve"},
    "highspy": {"solve"},
    "gurobipy": {"solve"},
    "streamlit": set(),  # never inside the package; only app/
    "plotly": {"viz"},
}

# Internal subpackages each subpackage must NOT import.
FORBIDDEN_INTERNAL: dict[str, set[str]] = {
    # domain may import only milp_energy.units and milp_energy.errors
    "domain": {
        "io",
        "catalog",
        "validation",
        "compiler",
        "solve",
        "results",
        "scenarios",
        "jobs",
        "viz",
        "api",
        "cli",
    },
    "units": {
        "domain",
        "io",
        "catalog",
        "validation",
        "compiler",
        "solve",
        "results",
        "scenarios",
        "jobs",
        "viz",
        "api",
        "cli",
    },
    "io": {"compiler", "solve", "results", "viz", "jobs", "api", "cli"},
    "catalog": {"compiler", "solve", "results", "viz", "jobs", "api", "cli"},
    "validation": {"compiler", "solve", "results", "viz", "jobs", "api", "cli"},
    "compiler": {"results", "viz", "jobs", "api", "cli"},
    "solve": {"viz", "jobs", "api", "cli"},
    "results": {"compiler", "viz", "jobs", "api", "cli"},
    "viz": {"compiler", "solve", "jobs", "api", "cli"},
    # jobs only spawns `python -m milp_energy.cli` and keeps runs.sqlite: no modelling imports
    "jobs": {
        "domain",
        "io",
        "catalog",
        "validation",
        "compiler",
        "solve",
        "results",
        "viz",
        "api",
        "cli",
    },
    "scenarios": {"compiler", "solve", "results", "viz", "jobs", "api", "cli"},
    # project files of the guided workflow (ADR 0008): no modelling or solving
    "workspace": {"compiler", "solve", "results", "viz", "api", "cli"},
}


def _python_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _subpackage(path: Path) -> str:
    rel = path.relative_to(SRC)
    return rel.parts[0] if len(rel.parts) > 1 else rel.stem


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
    return modules


def test_source_tree_exists() -> None:
    assert _python_files(), f"No Python files found under {SRC}"


@pytest.mark.parametrize("path", _python_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_import_rules(path: Path) -> None:
    sub = _subpackage(path)
    violations: list[str] = []
    for module in _imported_modules(path):
        top = module.split(".")[0]
        allowed = RESTRICTED_THIRD_PARTY.get(top)
        if allowed is not None and sub not in allowed:
            violations.append(f"'{module}' may only be imported from {sorted(allowed) or 'app/'}")
        if top == "milp_energy":
            parts = module.split(".")
            target = parts[1] if len(parts) > 1 else ""
            if target in FORBIDDEN_INTERNAL.get(sub, set()):
                violations.append(f"'{sub}' must not import '{module}'")
    assert not violations, "\n".join(violations)


APP = SRC.parents[1] / "app"


def _app_files() -> list[Path]:
    return sorted(APP.rglob("*.py"))


@pytest.mark.parametrize("path", _app_files(), ids=lambda p: str(p.relative_to(APP)))
def test_app_only_uses_api_and_viz(path: Path) -> None:
    """CLAUDE.md rule 2: the UI calls milp_energy.api (and viz for figures), nothing else."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    violations: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("milp_energy")
        ):
            names = {a.name for a in node.names}
            allowed = node.module in ("milp_energy.api", "milp_energy.viz") or (
                node.module == "milp_energy" and names <= {"api", "viz"}
            )
            if not allowed:
                violations.append(f"from {node.module} import {sorted(names)}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("milp_energy") and alias.name not in (
                    "milp_energy.api",
                    "milp_energy.viz",
                ):
                    violations.append(f"import {alias.name}")
                if alias.name.split(".")[0] in ("oemof", "pyomo", "highspy"):
                    violations.append(f"import {alias.name}")
    assert not violations, "\n".join(violations)


def test_api_imports_without_plotly() -> None:
    """plotly is only in the ``ui`` extra: the CLI and job processes import api without it."""
    code = (
        "import sys; sys.modules['plotly'] = None; import milp_energy.api; import milp_energy.cli"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False
    )
    assert proc.returncode == 0, proc.stderr
