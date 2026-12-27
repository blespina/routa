"""JSON editor view for the HMI."""

from __future__ import annotations

from typing import Any

from nicegui import ui

LineTooltips = dict[int, str]


def build_json_editor(
    text: str,
    line_tooltips: LineTooltips | None = None,
    on_change: Any = None,
) -> ui.codemirror:
    """Build the JSON CodeMirror editor bound to ``text``.

    Parameters
    ----------
    text : str
        Initial JSON editor content.
    line_tooltips : dict[int, str] | None, optional
        Mapping of one-based line numbers to tooltip messages.
    on_change : Callable[[Any], None] | None, optional
        Callback invoked with the new editor text.

    Returns
    -------
    ui.codemirror
        Configured JSON editor element.
    """
    return ui.codemirror(
        value=text,
        language="json",
        line_tooltips=line_tooltips or {},
        on_change=on_change,
    )


def update_json_editor_text(editor: ui.codemirror, text: str) -> None:
    """Replace the editor content.

    Parameters
    ----------
    editor : ui.codemirror
        Editor element to update.
    text : str
        New editor content.
    """
    editor.value = text


__all__ = ["build_json_editor", "update_json_editor_text"]
