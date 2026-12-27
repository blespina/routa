"""Root pytest configuration for NiceGUI testing plugin availability."""

try:
    import nicegui  # noqa: F401

    pytest_plugins = ["nicegui.testing.user_plugin"]
except ImportError:
    pass
