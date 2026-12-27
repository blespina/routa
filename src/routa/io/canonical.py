"""Canonical JSON serialization and digest helpers for transport contracts."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from decimal import Decimal
from enum import Enum
from typing import Any


def _format_number(value: float) -> str:
    """Format a finite float using RFC 8785 (JCS) number rules.

    Parameters
    ----------
    value : float
        Finite numeric value.

    Returns
    -------
    str
        Compact canonical numeric representation.

    Raises
    ------
    ValueError
        If the value is non-finite.
    """
    if not math.isfinite(value):
        raise ValueError("canonical JSON cannot encode non-finite numbers")
    if value == 0.0:
        return "0"
    sign = "-" if value < 0 else ""
    decimal_value = Decimal(repr(abs(value)))
    digits = list(decimal_value.as_tuple().digits)
    exponent = int(decimal_value.as_tuple().exponent)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exponent += 1
    digits_text = "".join(str(digit) for digit in digits)
    count = len(digits_text)
    point = count + exponent
    if count <= point <= 21:
        body = digits_text + ("0" * (point - count))
    elif 0 < point <= 21:
        body = f"{digits_text[:point]}.{digits_text[point:]}"
    elif -6 < point <= 0:
        body = "0." + ("0" * (-point)) + digits_text
    else:
        scientific_exponent = point - 1
        exponent_text = f"{'+' if scientific_exponent >= 0 else '-'}{abs(scientific_exponent)}"
        if count == 1:
            body = f"{digits_text}e{exponent_text}"
        else:
            body = f"{digits_text[0]}.{digits_text[1:]}e{exponent_text}"
    return sign + body


def _encode_string(value: str) -> str:
    """Encode a JSON string deterministically.

    Parameters
    ----------
    value : str
        String value.

    Returns
    -------
    str
        JSON string literal.
    """
    return json.dumps(value, ensure_ascii=False)


def _normalize(value: Any) -> Any:
    """Normalize contract values into JSON-compatible primitives.

    Parameters
    ----------
    value : Any
        Contract model, enum, mapping, set, sequence, or scalar.

    Returns
    -------
    Any
        Primitive JSON-compatible representation.

    Raises
    ------
    TypeError
        If the value cannot be represented canonically.
    """
    if hasattr(value, "canonical_dict") and callable(value.canonical_dict):
        return _normalize(value.canonical_dict())
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for key in value:
            if not isinstance(key, str):
                raise TypeError("canonical JSON object keys must be strings")
            normalized[key] = _normalize(value[key])
        return normalized
    if isinstance(value, (set, frozenset, AbstractSet)):
        items = [_normalize(item) for item in value]
        items.sort(key=lambda item: _serialize(item))
        return items
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise TypeError(f"unsupported canonical JSON value type: {type(value)!r}")


def _serialize(value: Any) -> str:
    """Serialize a normalized primitive value into canonical JSON text.

    Parameters
    ----------
    value : Any
        Normalized JSON-compatible primitive.

    Returns
    -------
    str
        Canonical JSON text.
    """
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _format_number(value)
    if isinstance(value, str):
        return _encode_string(value)
    if isinstance(value, list):
        return "[" + ",".join(_serialize(item) for item in value) + "]"
    if isinstance(value, dict):
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        members = [
            _encode_string(key) + ":" + _serialize(value[key]) for key in keys
        ]
        return "{" + ",".join(members) + "}"
    raise TypeError(f"unsupported canonical JSON value type: {type(value)!r}")


def canonical_json_text(value: Any) -> str:
    """Return deterministic RFC 8785-style canonical JSON text.

    Parameters
    ----------
    value : Any
        A contract DTO, mapping, sequence, set, or JSON scalar.

    Returns
    -------
    str
        Canonical JSON without insignificant whitespace, with lexicographically
        sorted object keys and deterministic set order.
    """
    return _serialize(_normalize(value))


def canonical_json_bytes(value: Any) -> bytes:
    """Return deterministic canonical JSON encoded as UTF-8 bytes.

    Parameters
    ----------
    value : Any
        A contract DTO, mapping, sequence, set, or JSON scalar.

    Returns
    -------
    bytes
        UTF-8 encoded canonical JSON.
    """
    return canonical_json_text(value).encode("utf-8")


def canonical_digest(value: Any) -> str:
    """Return a SHA-256 identifier over canonical JSON bytes.

    Parameters
    ----------
    value : Any
        A contract DTO, mapping, sequence, set, or JSON scalar.

    Returns
    -------
    str
        Identifier of the form ``sha256:<hex digest>``.
    """
    digest = hashlib.sha256(canonical_json_bytes(value)).hexdigest()
    return f"sha256:{digest}"
