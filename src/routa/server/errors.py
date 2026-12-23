"""Compatibility re-exports for session validation errors.

The authoritative session error contracts live in
:mod:`routa.io.contracts.session` so UI and server layers share one contract.
"""

from routa.io.contracts.session import (
    ServerErrorCode,
    ValidationErrorDTO,
    make_validation_error,
    server_error_message,
    to_public_error,
    validation_error_from_pydantic,
)

__all__ = [
    "ServerErrorCode",
    "ValidationErrorDTO",
    "make_validation_error",
    "server_error_message",
    "to_public_error",
    "validation_error_from_pydantic",
]
