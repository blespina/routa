"""Architecture tests for transport/domain dependency direction."""

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "routa"
DOMAIN_PACKAGES = ("schemas", "solvers", "utils")


def test_no_domain_or_solver_module_imports_io_or_runner() -> None:
    """Domain packages must not import transport I/O, runner, or sim layers."""
    offenders = []
    for package in DOMAIN_PACKAGES:
        for path in (SRC / package).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if (
                "routa.io" in text
                or "from routa import io" in text
                or "routa.runner" in text
                or "from routa import runner" in text
                or "routa.sim" in text
                or "from routa import sim" in text
            ):
                offenders.append(str(path))
    assert offenders == []
