"""NiceGUI HMI package for the routa engine.

The package re-exports the UI entry points lazily so that importing
``routa.ui`` does not require NiceGUI to be installed.
"""

from routa.ui.cli import add_ui_subparser, run_ui

__all__ = ["add_ui_subparser", "run_ui"]
