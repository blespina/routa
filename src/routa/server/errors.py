"""Server-local validation error codes, payloads, and safe public mapping."""

from __future__ import annotations

from enum import Enum
from typing import Dict, Optional

from pydantic import ValidationError

from routa.io.contracts.base import ContractModel, NonEmptyStr
from routa.io.contracts.errors import (
    ErrorCode,
    PublicErrorDTO,
    error_category_for_code,
)
from routa.io.mapping.errors import public_error


class ServerErrorCode(str, Enum):
    """Authoritative server-local validation error codes."""

    MALFORMED_JSON = "malformed_json"
    SCHEMA_VIOLATION = "schema_violation"
    INTERNAL_ERROR = "internal_error"
    UNSUPPORTED_SCHEMA_VERSION = "unsupported_schema_version"
    HANDSHAKE_REQUIRED = "handshake_required"
    UNEXPECTED_HANDSHAKE = "unexpected_handshake"
    UNSUPPORTED_COMMAND = "unsupported_command"
    UNSUPPORTED_EVENT = "unsupported_event"
    SIMULATION_ALREADY_RUNNING = "simulation_already_running"
    SIMULATION_NOT_RUNNING = "simulation_not_running"
    SIMULATION_ID_MISMATCH = "simulation_id_mismatch"


_PUBLISHED_CODES: Dict[ServerErrorCode, ErrorCode] = {
    ServerErrorCode.MALFORMED_JSON: ErrorCode.MALFORMED_JSON,
    ServerErrorCode.SCHEMA_VIOLATION: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.INTERNAL_ERROR: ErrorCode.INTERNAL_ERROR,
    ServerErrorCode.UNSUPPORTED_SCHEMA_VERSION: (
        ErrorCode.UNSUPPORTED_CONTRACT_VERSION
    ),
    ServerErrorCode.HANDSHAKE_REQUIRED: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.UNEXPECTED_HANDSHAKE: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.UNSUPPORTED_COMMAND: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.UNSUPPORTED_EVENT: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.SIMULATION_ALREADY_RUNNING: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.SIMULATION_NOT_RUNNING: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.SIMULATION_ID_MISMATCH: ErrorCode.SCHEMA_VIOLATION,
}

_SERVER_MESSAGES: Dict[ServerErrorCode, str] = {
    ServerErrorCode.MALFORMED_JSON: "The message is not valid JSON.",
    ServerErrorCode.SCHEMA_VIOLATION: (
        "The message failed structural validation."
    ),
    ServerErrorCode.INTERNAL_ERROR: "An internal error occurred.",
    ServerErrorCode.UNSUPPORTED_SCHEMA_VERSION: "Unsupported schema version.",
    ServerErrorCode.HANDSHAKE_REQUIRED: (
        "A schema handshake is required before other commands."
    ),
    ServerErrorCode.UNEXPECTED_HANDSHAKE: (
        "A schema handshake was already completed."
    ),
    ServerErrorCode.UNSUPPORTED_COMMAND: "The command kind is not supported.",
    ServerErrorCode.UNSUPPORTED_EVENT: "Event application is not supported.",
    ServerErrorCode.SIMULATION_ALREADY_RUNNING: (
        "A simulation is already running."
    ),
    ServerErrorCode.SIMULATION_NOT_RUNNING: "No simulation is running.",
    ServerErrorCode.SIMULATION_ID_MISMATCH: (
        "Simulation identifier does not match the active simulation."
    ),
}


def server_error_message(code: ServerErrorCode) -> str:
    """Return the static server-local message for an error code.

    Parameters
    ----------
    code : ServerErrorCode
        Authoritative server-local error code.

    Returns
    -------
    str
        Static human-readable message without input or exception details.
    """
    return _SERVER_MESSAGES[code]


class ValidationErrorDTO(ContractModel):
    """Server-local validation failure payload.

    Parameters
    ----------
    code : ServerErrorCode
        Authoritative server-local error code.
    message : str
        Static human-readable message derived from ``code``.
    path : str | None
        Dotted structural error path, or explicit ``null`` when unavailable.
    """

    code: ServerErrorCode
    message: NonEmptyStr
    path: Optional[str] = None

    def to_public_error(self) -> PublicErrorDTO:
        """Translate this local error into the published public error DTO.

        Returns
        -------
        PublicErrorDTO
            Published error payload with stable category, code, and message.
        """
        published = _PUBLISHED_CODES[self.code]
        dto = public_error(published)
        expected_category = error_category_for_code(published)
        if dto.category is not expected_category:
            raise RuntimeError("public error category mismatch")
        return dto


def make_validation_error(
    code: ServerErrorCode,
    *,
    path: Optional[str] = None,
) -> ValidationErrorDTO:
    """Build a server-local validation error with a static message.

    Parameters
    ----------
    code : ServerErrorCode
        Authoritative server-local error code.
    path : str | None, optional
        Dotted structural error path, by default ``None``.

    Returns
    -------
    ValidationErrorDTO
        Validation error payload without exception or input excerpts.
    """
    return ValidationErrorDTO(
        code=code,
        message=server_error_message(code),
        path=path,
    )


def validation_error_from_pydantic(
    exc: ValidationError,
    *,
    code: ServerErrorCode = ServerErrorCode.SCHEMA_VIOLATION,
) -> ValidationErrorDTO:
    """Translate a Pydantic validation failure into a safe local error.

    Parameters
    ----------
    exc : ValidationError
        Pydantic validation failure to translate.
    code : ServerErrorCode, optional
        Local error code to report, by default ``schema_violation``.

    Returns
    -------
    ValidationErrorDTO
        Validation error carrying only the static message and first error
        path joined with dots.
    """
    details = exc.errors()
    if not details:
        return make_validation_error(code)
    location = details[0].get("loc") or ()
    path = ".".join(str(part) for part in location) if location else None
    return make_validation_error(code, path=path)


def to_public_error(error: ValidationErrorDTO) -> PublicErrorDTO:
    """Translate a server-local validation error to a public error.

    Parameters
    ----------
    error : ValidationErrorDTO
        Server-local validation error payload.

    Returns
    -------
    PublicErrorDTO
        Published public error payload.
    """
    return error.to_public_error()


__all__ = [
    "ServerErrorCode",
    "ValidationErrorDTO",
    "make_validation_error",
    "server_error_message",
    "to_public_error",
    "validation_error_from_pydantic",
]
