"""Local file-based result sink."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TextIO

from routa.io.canonical import canonical_json_text
from routa.io.contracts.audit import AuditRecordDTO
from routa.io.contracts.plan import SchedulePlanDTO
from routa.io.contracts.results import StepResultDTO
from routa.sim.scenario import validate_run_id

_OWNED_FILES = ("trace.jsonl", "plan.json", "audit.json")


class LocalFileSink:
    """Context-managed sink writing canonical trace, plan, and audit files.

    Writes under ``<out_dir>/<run_id>/``. The sink is single-run and not
    thread-safe.

    Parameters
    ----------
    out_dir : Path
        Root output directory.
    run_id : str
        Filesystem-safe run identifier used as the run subdirectory.
    """

    def __init__(self, out_dir: Path, run_id: str) -> None:
        self.out_dir = Path(out_dir)
        self.run_id = validate_run_id(run_id)
        self.run_dir = self.out_dir / self.run_id
        self.trace_path = self.run_dir / "trace.jsonl"
        self.plan_path = self.run_dir / "plan.json"
        self.audit_path = self.run_dir / "audit.json"
        self._trace_file: TextIO | None = None

    def __enter__(self) -> "LocalFileSink":
        """Prepare run directory and open trace output."""
        if self._trace_file is not None:
            raise RuntimeError("LocalFileSink is already open")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        for name in _OWNED_FILES:
            (self.run_dir / name).unlink(missing_ok=True)
        self._trace_file = self.trace_path.open(
            "w", encoding="utf-8", newline="\n"
        )
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        """Close the trace file when leaving the context."""
        self.close()

    def close(self) -> None:
        """Close the trace file; safe to call more than once."""
        if self._trace_file is not None:
            self._trace_file.close()
            self._trace_file = None

    def _require_open(self) -> TextIO:
        """Return the open trace handle or raise if the sink is closed."""
        if self._trace_file is None:
            raise RuntimeError("LocalFileSink is not open")
        return self._trace_file

    def on_step(
        self, step: int, epoch_time: float, result: StepResultDTO
    ) -> None:
        """Append one canonical JSON trace line for a step result.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        epoch_time : float
            Epoch timestamp in seconds.
        result : StepResultDTO
            Public step result to record.
        """
        trace_file = self._require_open()
        line = canonical_json_text(
            {"epoch_time": epoch_time, "result": result, "step": step}
        )
        trace_file.write(line + "\n")
        trace_file.flush()

    def on_plan(self, step: int, plan: SchedulePlanDTO) -> None:
        """Atomically replace the latest plan file.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        plan : SchedulePlanDTO
            Latest schedule plan.
        """
        self._require_open()
        self._atomic_write(self.plan_path, plan)

    def on_audit(self, step: int, audit: AuditRecordDTO) -> None:
        """Atomically replace the latest audit file.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        audit : AuditRecordDTO
            Latest audit record.
        """
        self._require_open()
        self._atomic_write(self.audit_path, audit)

    @staticmethod
    def _atomic_write(path: Path, value: object) -> None:
        """Write canonical JSON bytes atomically to a target path."""
        data = canonical_json_text(value).encode("utf-8")
        fd, temp_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
            os.replace(temp_name, path)
        except BaseException:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
