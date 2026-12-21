"""Shared immutable DTO base configuration and transport scalar types."""

from __future__ import annotations

import json
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

ContractVersion = Literal["1"]
CURRENT_CONTRACT_VERSION: ContractVersion = "1"

NonEmptyStr = Annotated[str, Field(min_length=1)]
Sha256Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
NonNegativeFiniteFloat = Annotated[FiniteFloat, Field(ge=0.0)]
NonNegativeInt = Annotated[int, Field(ge=0)]
PositiveInt = Annotated[int, Field(ge=1)]


def to_primitive(value: Any) -> Any:
    """Convert contract values into deterministic JSON-compatible primitives.

    Parameters
    ----------
    value : Any
        A contract model, enum, container, or JSON scalar value.

    Returns
    -------
    Any
        Primitive/serializable representation preserving sequence order while
        canonicalizing mapping keys and set ordering.

    Raises
    ------
    TypeError
        If the value has no transport representation.
    """
    if hasattr(value, "canonical_dict") and callable(value.canonical_dict):
        return value.canonical_dict()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {
            str(key): to_primitive(value[key])
            for key in sorted(value, key=str)
        }
    if isinstance(value, (set, frozenset, AbstractSet)):
        items = [to_primitive(item) for item in value]
        items.sort(
            key=lambda item: json.dumps(
                item,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
        )
        return items
    if isinstance(value, (list, tuple)):
        return [to_primitive(item) for item in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise TypeError(f"unsupported contract value type: {type(value)!r}")


class ContractModel(BaseModel):
    """Immutable strict base model for all published transport DTOs."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        validate_default=True,
    )

    def canonical_dict(self) -> dict[str, Any]:
        """Return the field mapping in a deterministic primitive form.

        Returns
        -------
        dict[str, Any]
            Field names mapped to deterministic JSON-compatible primitives.
        """
        return {
            name: to_primitive(getattr(self, name))
            for name in type(self).model_fields
        }
