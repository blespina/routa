"""NiceGUI main file used by the built-in testing user fixture."""

from nicegui import ui

from routa.ui.page import ui_page

ui.run(ui_page, reload=False)
