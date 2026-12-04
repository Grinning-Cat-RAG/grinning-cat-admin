"""The ADMIN without any plugin UI: no directory configured, or no installed plugin shipping a ``ui.json``.

The app must work as before the plugin UI existed: no plugin page, no error, and no call to CAT for plugin discovery.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app import main
from app.plugins_ui import discovery
from app.plugins_ui import registry as plugin_registry
from app.plugins_ui.registry import PluginPageRegistry

ME = {
    "username": "admin",
    "id": "user-1",
    "agents": [
        {"agent_name": "system", "user": {"id": "user-1", "permissions": {"SYSTEM": ["READ"]}}},
        {"agent_name": "agent_a", "user": {"id": "user-1", "permissions": {"PLUGIN": ["READ"]}}},
    ],
}


def _cat_must_not_be_called():
    pytest.fail("no plugin UI directory is configured: CAT must not be asked for the plugins")


@pytest.mark.parametrize("agent_id", ["system", "agent_a"])
def test_no_directory_configured_means_no_plugin_page_and_no_cat_call(monkeypatch, agent_id) -> None:
    monkeypatch.delenv(plugin_registry.PLUGIN_UI_DIRS_ENV, raising=False)
    monkeypatch.setattr(discovery, "_default_client", _cat_must_not_be_called)
    plugin_registry.reset_registry()

    assert plugin_registry.entries(agent_id) == []


def test_installed_plugins_without_ui_json_give_no_plugin_page(tmp_path: Path, fake_client) -> None:
    (tmp_path / "cat_batch").mkdir()  # an installed, active plugin with no UI
    (tmp_path / "cat_batch" / "plugin.json").write_text("{}", encoding="utf-8")

    registry = PluginPageRegistry(dirs=[tmp_path], client_factory=lambda: fake_client)

    assert registry.entries("system") == []
    assert registry.entries("cat_batch") == []


def test_the_sidebar_has_no_plugin_group_without_plugin_ui(monkeypatch, session_state) -> None:
    monkeypatch.delenv(plugin_registry.PLUGIN_UI_DIRS_ENV, raising=False)
    monkeypatch.setattr(discovery, "_default_client", _cat_must_not_be_called)
    plugin_registry.reset_registry()
    session_state.update({"agent_id": "system"})

    assert main._plugin_ui_menu_group(ME) == {}
