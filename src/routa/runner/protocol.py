"""Result sink protocol for rolling-horizon runner callbacks."""

from typing import Protocol, runtime_checkable

from routa.io.contracts.audit import AuditRecordDTO
from routa.io.contracts.plan import SchedulePlanDTO
from routa.io.contracts.results import StepResultDTO


@runtime_checkable
class ResultSink(Protocol):
    """Callback surface receiving runner step, plan, and audit outputs."""

    def on_step(
        self, step: int, epoch_time: float, result: StepResultDTO
    ) -> None:
        """Receive one step result.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        epoch_time : float
            Epoch timestamp in seconds.
        result : StepResultDTO
            Public step result.
        """

    def on_plan(self, step: int, plan: SchedulePlanDTO) -> None:
        """Receive a produced schedule plan.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        plan : SchedulePlanDTO
            Public schedule plan.
        """

    def on_audit(self, step: int, audit: AuditRecordDTO) -> None:
        """Receive an audit record paired with a plan.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        audit : AuditRecordDTO
            Audit record for the step.
        """
