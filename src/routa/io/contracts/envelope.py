"""Typed WebSocket message envelope contracts."""

from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import Field

from routa.io.contracts.audit import AuditRecordDTO
from routa.io.contracts.base import (
    ContractModel,
    ContractVersion,
    NonEmptyStr,
    NonNegativeInt,
)
from routa.io.contracts.errors import PublicErrorDTO
from routa.io.contracts.plan import SchedulePlanDTO
from routa.io.contracts.results import StepResultDTO
from routa.io.contracts.snapshot import SimulationPayloadDTO


class SimulationPayloadEnvelopeDTO(ContractModel):
    """Envelope payload variant carrying a simulation payload.

    Parameters
    ----------
    kind : Literal["simulation_payload"]
        Payload discriminator.
    payload : SimulationPayloadDTO
        Typed simulation payload.
    """

    kind: Literal["simulation_payload"]
    payload: SimulationPayloadDTO


class SchedulePlanEnvelopeDTO(ContractModel):
    """Envelope payload variant carrying a schedule plan.

    Parameters
    ----------
    kind : Literal["schedule_plan"]
        Payload discriminator.
    payload : SchedulePlanDTO
        Typed schedule plan payload.
    """

    kind: Literal["schedule_plan"]
    payload: SchedulePlanDTO


class StepResultEnvelopeDTO(ContractModel):
    """Envelope payload variant carrying a step result.

    Parameters
    ----------
    kind : Literal["step_result"]
        Payload discriminator.
    payload : StepResultDTO
        Typed step result payload.
    """

    kind: Literal["step_result"]
    payload: StepResultDTO


class AuditRecordEnvelopeDTO(ContractModel):
    """Envelope payload variant carrying an audit record.

    Parameters
    ----------
    kind : Literal["audit_record"]
        Payload discriminator.
    payload : AuditRecordDTO
        Typed audit record payload.
    """

    kind: Literal["audit_record"]
    payload: AuditRecordDTO


class PublicErrorEnvelopeDTO(ContractModel):
    """Envelope payload variant carrying a public error.

    Parameters
    ----------
    kind : Literal["public_error"]
        Payload discriminator.
    payload : PublicErrorDTO
        Typed public error payload.
    """

    kind: Literal["public_error"]
    payload: PublicErrorDTO


EnvelopePayloadDTO = Annotated[
    Union[
        SimulationPayloadEnvelopeDTO,
        SchedulePlanEnvelopeDTO,
        StepResultEnvelopeDTO,
        AuditRecordEnvelopeDTO,
        PublicErrorEnvelopeDTO,
    ],
    Field(discriminator="kind"),
]


class WsEnvelope(ContractModel):
    """Typed transport envelope for streamed messages.

    Parameters
    ----------
    contract_version : ContractVersion
        Envelope contract version.
    message_id : str
        Stable message identifier.
    correlation_id : str | None
        Correlation identifier, or explicit ``null`` for no correlation.
    sequence : int
        Non-negative sender sequence number.
    payload : EnvelopePayloadDTO
        Discriminated typed payload variant.
    """

    contract_version: ContractVersion
    message_id: NonEmptyStr
    correlation_id: Optional[NonEmptyStr]
    sequence: NonNegativeInt
    payload: EnvelopePayloadDTO
