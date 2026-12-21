"""Deterministic JSON Schema publication for transport contracts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

from pydantic.json_schema import models_json_schema

from routa.io.contracts import (
    AuditRecordDTO,
    PublicErrorDTO,
    SchedulePlanDTO,
    SimulationPayloadDTO,
    StepResultDTO,
    WsEnvelope,
)

DEFAULT_SCHEMA_PATH = Path("schemas/transport-v1.schema.json")

_ROOT_MODELS = (
    SimulationPayloadDTO,
    SchedulePlanDTO,
    StepResultDTO,
    AuditRecordDTO,
    PublicErrorDTO,
    WsEnvelope,
)


def build_contract_schema() -> dict[str, Any]:
    """Build the deterministic combined JSON Schema bundle.

    Returns
    -------
    dict[str, Any]
        JSON Schema Draft 2020-12 document with all contract definitions.
    """
    models: List[Tuple[Any, Any]] = [
        (model, "validation") for model in _ROOT_MODELS
    ]
    _, generated = models_json_schema(
        models,
        title="Routa transport contracts version 1",
        description=(
            "Published structural contracts for snapshot simulation payloads, "
            "schedule plans, step results, audit records, public errors, and "
            "typed WebSocket envelopes."
        ),
        ref_template="#/$defs/{model}",
    )
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://routa.local/schemas/transport-v1.schema.json",
        "title": "Routa transport contracts version 1",
        "description": (
            "Published structural contracts for snapshot simulation payloads, "
            "schedule plans, step results, audit records, public errors, and "
            "typed WebSocket envelopes."
        ),
        "$defs": generated["$defs"],
    }


def render_contract_schema() -> str:
    """Render the published schema as deterministic checked-in JSON text.

    Returns
    -------
    str
        Pretty-printed schema text ending in a newline.
    """
    return (
        json.dumps(
            build_contract_schema(),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    )


def write_contract_schema(path: Optional[Path] = None) -> Path:
    """Write the generated schema artifact to disk.

    Parameters
    ----------
    path : Path | None, optional
        Destination path; defaults to the repository artifact path.

    Returns
    -------
    Path
        Path that was written.
    """
    target = path or DEFAULT_SCHEMA_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_contract_schema(), encoding="utf-8")
    return target


def _build_parser() -> argparse.ArgumentParser:
    """Create the schema command-line parser.

    Returns
    -------
    argparse.ArgumentParser
        Configured parser.
    """
    parser = argparse.ArgumentParser(
        description="Generate or check the published contract JSON Schema."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_SCHEMA_PATH,
        help="Schema artifact path (default: schemas/transport-v1.schema.json).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero when the checked-in artifact is stale.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the schema generation or drift-check command.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Command-line arguments.

    Returns
    -------
    int
        Process exit code.
    """
    args = _build_parser().parse_args(argv)
    rendered = render_contract_schema()
    if args.check:
        if not args.output.exists():
            return 1
        return 0 if args.output.read_text(encoding="utf-8") == rendered else 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
