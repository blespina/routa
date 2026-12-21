"""Architecture tests for transport/domain dependency direction."""

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "routa"


def test_no_domain_or_solver_module_imports_io() -> None:
    """Domain and solver modules must not import the transport I/O layer."""
    offenders = []
    for path in SRC.rglob("*.py"):
        if "io" in path.relative_to(SRC).parts:
            continue
        text = path.read_text(encoding="utf-8")
        if "routa.io" in text or "from routa import io" in text:
            offenders.append(str(path))
    assert offenders == []
