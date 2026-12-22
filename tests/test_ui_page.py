"""Smoke tests for the NiceGUI HMI page."""

from __future__ import annotations

import pytest

pytest.importorskip("nicegui")

from nicegui.elements.button import Button  # noqa: E402
from nicegui.elements.codemirror.codemirror import CodeMirror  # noqa: E402
from nicegui.elements.echart.echart import EChart  # noqa: E402
from nicegui.elements.input import Input  # noqa: E402
from nicegui.elements.tabs import Tabs  # noqa: E402

from routa.ui.form_state import form_to_json  # noqa: E402
from routa.ui.sample_scenario import DEFAULT_SCENARIO_DICT  # noqa: E402


async def test_page_renders_form_editor_and_chart(user) -> None:
    """The page renders the form, JSON editor, and chart."""
    await user.open("/")
    assert len(user.find(Input).elements) >= 1
    assert len(user.find(CodeMirror).elements) >= 1
    assert len(user.find(EChart).elements) >= 1
    assert len(user.find(Tabs).elements) >= 1


async def test_page_json_editor_matches_document(user) -> None:
    """The JSON editor shows the serialized shared document."""
    await user.open("/")
    editor = list(user.find(CodeMirror).elements)[0]
    assert editor.value == form_to_json(DEFAULT_SCENARIO_DICT)


async def test_page_start_button_enabled_for_valid_document(user) -> None:
    """The Start button is enabled while the default document is valid."""
    await user.open("/")
    buttons = user.find(Button).elements
    start = next(button for button in buttons if button.props.get("label") == "Start")
    assert not start.disabled

