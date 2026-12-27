"""Headless helpers for editing the shared scenario document dict."""

from __future__ import annotations

import json
import math
from typing import Any, Tuple

from routa.io.contracts.snapshot import ParameterValue


def get_field(document: dict[str, Any], path: str) -> Any:
    """Return the value at a dotted ``path`` in the document.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    path : str
        Dotted path such as ``payload.nodes.0.x``.

    Returns
    -------
    Any
        Value stored at ``path``.

    Raises
    ------
    KeyError
        If any path segment is missing.
    """
    if not path:
        raise ValueError("path must not be empty")
    current: Any = document
    for segment in path.split("."):
        if isinstance(current, dict):
            if segment not in current:
                raise KeyError(f"missing key {segment!r} in path {path!r}")
            current = current[segment]
        elif isinstance(current, list):
            current = current[_list_index(segment, path)]
        else:
            raise KeyError(
                f"cannot descend into {type(current).__name__} at path {path!r}"
            )
    return current


def set_field(document: dict[str, Any], path: str, value: Any) -> None:
    """Set the value at a dotted ``path`` in the document.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    path : str
        Dotted path such as ``payload.nodes.0.x``.
    value : Any
        Replacement value.

    Raises
    ------
    KeyError
        If any intermediate path segment is missing.
    IndexError
        If a list index is out of range.
    """
    if not path:
        raise ValueError("path must not be empty")
    parts = path.split(".")
    parent: Any = document
    for segment in parts[:-1]:
        if isinstance(parent, dict):
            if segment not in parent:
                raise KeyError(f"missing key {segment!r} in path {path!r}")
            parent = parent[segment]
        elif isinstance(parent, list):
            parent = parent[_list_index(segment, path)]
        else:
            raise KeyError(
                f"cannot descend into {type(parent).__name__} at path {path!r}"
            )
    last = parts[-1]
    if isinstance(parent, dict):
        parent[last] = value
    elif isinstance(parent, list):
        index = _list_index(last, path)
        if index < 0 or index >= len(parent):
            raise IndexError(f"list index {index} out of range for path {path!r}")
        parent[index] = value
    else:
        raise KeyError(f"cannot set {last!r} in path {path!r}")


def add_record(document: dict[str, Any], list_path: str, record: dict[str, Any]) -> int:
    """Append one record to the list at ``list_path``.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    list_path : str
        Dotted path of the target list.
    record : dict[str, Any]
        Record mapping to append.

    Returns
    -------
    int
        Index of the appended record.

    Raises
    ------
    TypeError
        If the target is not a list.
    """
    container = _container_at(document, list_path)
    if not isinstance(container, list):
        raise TypeError(f"path {list_path!r} does not reference a list")
    container.append(record)
    return len(container) - 1


def remove_record(document: dict[str, Any], list_path: str, index: int) -> None:
    """Remove the record at ``index`` from the list at ``list_path``.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    list_path : str
        Dotted path of the target list.
    index : int
        Zero-based record index to remove.

    Raises
    ------
    TypeError
        If the target is not a list.
    IndexError
        If the index is out of range.
    """
    container = _container_at(document, list_path)
    if not isinstance(container, list):
        raise TypeError(f"path {list_path!r} does not reference a list")
    if index < 0 or index >= len(container):
        raise IndexError(f"list index {index} out of range for path {list_path!r}")
    del container[index]


def parse_epochs_text(text: str) -> Tuple[float, ...]:
    """Parse a comma-separated epoch text into a tuple of floats.

    Parameters
    ----------
    text : str
        Comma-separated epoch values.

    Returns
    -------
    tuple[float, ...]
        Parsed epoch values.

    Raises
    ------
    ValueError
        If the text is empty or contains a non-float token.
    """
    stripped = text.strip()
    if not stripped:
        raise ValueError("epochs text must not be empty")
    values: list[float] = []
    for part in stripped.split(","):
        token = part.strip()
        try:
            value = float(token)
        except ValueError as exc:
            raise ValueError(f"invalid epoch value: {token!r}") from exc
        if not math.isfinite(value):
            raise ValueError(f"epoch value must be finite: {token!r}")
        values.append(value)
    return tuple(values)


def parse_parameter_value_text(text: str) -> ParameterValue:
    """Parse a parameter value expression.

    JSON-typed expressions (``null``, booleans, numbers, strings, arrays)
    are parsed with :func:`json.loads`; any other text is treated as a
    plain string value.

    Parameters
    ----------
    text : str
        Raw parameter value text.

    Returns
    -------
    ParameterValue
        Parsed parameter value.

    Raises
    ------
    ValueError
        If the text is empty.
    """
    stripped = text.strip()
    if not stripped:
        raise ValueError("parameter value text must not be empty")
    try:
        return json.loads(stripped)
    except ValueError:
        return stripped


def form_to_json(document: dict[str, Any]) -> str:
    """Serialize a document mapping to indented JSON text.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.

    Returns
    -------
    str
        Indented JSON text.
    """
    return json.dumps(document, indent=2)


def json_to_form(text: str) -> dict[str, Any]:
    """Parse JSON editor text into a document mapping.

    Parameters
    ----------
    text : str
        JSON editor content.

    Returns
    -------
    dict[str, Any]
        Parsed document mapping.

    Raises
    ------
    ValueError
        If the text is not valid JSON or is not a JSON object.
    """
    document = json.loads(text)
    if not isinstance(document, dict):
        raise ValueError("JSON editor content must be a JSON object")
    return document


def _container_at(document: dict[str, Any], path: str) -> Any:
    """Walk to the container addressed by ``path``.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    path : str
        Dotted path of the target container.

    Returns
    -------
    Any
        Container value at ``path``.
    """
    current: Any = document
    for segment in path.split("."):
        if isinstance(current, dict):
            if segment not in current:
                raise KeyError(f"missing key {segment!r} in path {path!r}")
            current = current[segment]
        elif isinstance(current, list):
            current = current[_list_index(segment, path)]
        else:
            raise KeyError(
                f"cannot descend into {type(current).__name__} at path {path!r}"
            )
    return current


def _list_index(segment: str, path: str) -> int:
    """Convert a path segment to a list index.

    Parameters
    ----------
    segment : str
        Path segment; integer-like segments are accepted.
    path : str
        Full dotted path used in error messages.

    Returns
    -------
    int
        Parsed list index.

    Raises
    ------
    KeyError
        If the segment is not an integer.
    """
    try:
        return int(segment)
    except ValueError as exc:
        raise KeyError(f"segment {segment!r} is not a list index in path {path!r}") from exc


__all__ = [
    "add_record",
    "form_to_json",
    "get_field",
    "json_to_form",
    "parse_epochs_text",
    "parse_parameter_value_text",
    "remove_record",
    "set_field",
]
