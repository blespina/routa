"""Architecture tests for layer import boundaries and solver encapsulation."""

import ast
from pathlib import Path
from typing import List, Tuple

SRC = Path(__file__).resolve().parents[1] / "src" / "routa"


def _imported_modules(path: Path) -> Tuple[str, ...]:
    """Return all absolute and relative imported module names in a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.append(node.module)
            if node.module == "routa":
                modules.extend(f"routa.{alias.name}" for alias in node.names)
    return tuple(modules)


def _modules_under(package: str) -> List[Path]:
    """Return Python files under a package directory."""
    root = SRC / package
    if not root.exists():
        return []
    return sorted(root.rglob("*.py"))


def test_io_package_does_not_import_orchestration_or_ui_layers() -> None:
    """``routa.io`` is a pure contract and mapping boundary."""
    forbidden_prefixes = (
        "routa.solvers",
        "routa.runner",
        "routa.server",
        "routa.ui",
    )
    offenders = []
    for path in _modules_under("io"):
        for module in _imported_modules(path):
            if module == "routa" or module.startswith(forbidden_prefixes):
                offenders.append((str(path), module))
    assert offenders == []


def test_ui_package_imports_only_contracts_and_ui_modules() -> None:
    """UI modules depend on published contracts and UI code only."""
    offenders = []
    for path in _modules_under("ui"):
        for module in _imported_modules(path):
            if module == "routa" or (
                module.startswith("routa.")
                and not module.startswith("routa.io.contracts")
                and not module.startswith("routa.ui")
            ):
                offenders.append((str(path), module))
    assert offenders == []


def test_benchmark_does_not_import_solver_libraries_directly() -> None:
    """Benchmark code talks to solver-owned helpers, not Pyomo/HiGHS."""
    forbidden_prefixes = ("pyomo", "highspy")
    offenders = []
    for path in _modules_under("benchmark"):
        for module in _imported_modules(path):
            if module.startswith(forbidden_prefixes):
                offenders.append((str(path), module))
    assert offenders == []


def test_solver_private_model_access_is_confined_to_adapter() -> None:
    """Only the solver-owned Pyomo/HiGHS adapter touches private handles."""
    offenders = []
    for path in _modules_under("solvers"):
        text = path.read_text(encoding="utf-8")
        if "_solver_model" in text and path.name != "highs_adapter.py":
            offenders.append(str(path))
    assert offenders == []
