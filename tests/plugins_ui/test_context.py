"""Tests for ``app.plugins_ui.context``."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from app.plugins_ui.context import build_context
from app.plugins_ui.manifest import Permission
from app.plugins_ui.registry import AdminEntry


def _entry(plugin_root: Path) -> AdminEntry:
    return AdminEntry(
        page_key="plugin:cat_batch:batch-update",
        label="🧪 Batch agent update",
        icon="🧪",
        permission=Permission(resource="SYSTEM", permission="READ"),
        plugin_id="cat_batch",
        component_id="batch-update",
        module_path=plugin_root / "admin/pages/batch_update.py",
        plugin_dir=plugin_root,
    )


def test_build_context_fields(plugin_root: Path, fake_client) -> None:
    import app.code_fields
    import app.utils

    # the shape ``build_me_data`` builds from /auth/me: the user lives under each agent
    me = {
        "username": "admin", "id": "u-1", "exp": 0,
        "agents": [
            {"agent_name": "system", "user": {"id": "u-1", "permissions": {"SYSTEM": ["READ"]}}},
            {"agent_name": "agent_a", "user": {"id": "u-2", "permissions": {"PLUGIN": ["READ"]}}},
        ],
    }

    ctx = build_context(_entry(plugin_root), "system", me, client=fake_client)
    other = build_context(_entry(plugin_root), "agent_a", me, client=fake_client)
    unknown = build_context(_entry(plugin_root), "agent_b", me, client=fake_client)

    assert ctx.plugin_id == "cat_batch"
    assert ctx.component_id == "batch-update"
    assert ctx.plugin_dir == plugin_root
    assert ctx.client is fake_client
    assert ctx.agent_id == "system"
    assert ctx.me is me
    assert ctx.user == {"id": "u-1", "permissions": {"SYSTEM": ["READ"]}}
    assert other.user == {"id": "u-2", "permissions": {"PLUGIN": ["READ"]}}
    assert unknown.user is None
    assert callable(ctx.has_access)
    assert ctx.render_json_form is app.utils.render_json_form
    assert ctx.render_code_field is app.code_fields.render_code_field
    assert callable(ctx.log)
    ctx.log("hello")


def test_build_context_creates_client_from_configuration(
    plugin_root: Path, monkeypatch
) -> None:
    import app.utils
    from grinning_cat_python_sdk import Configuration, GrinningCatClient

    configuration = Configuration(
        host="localhost",
        port=1865,
        auth_key=None,
        secure_connection=False,
    )
    monkeypatch.setattr(
        app.utils, "build_client_configuration", lambda: configuration
    )

    ctx = build_context(_entry(plugin_root), "system", None)

    assert isinstance(ctx.client, GrinningCatClient)
    assert ctx.user is None


def test_context_is_frozen(plugin_root: Path, fake_client) -> None:
    ctx = build_context(_entry(plugin_root), "system", None, client=fake_client)

    with pytest.raises(FrozenInstanceError):
        ctx.agent_id = "other"


def test_render_code_field_is_frozen(plugin_root: Path, fake_client) -> None:
    ctx = build_context(_entry(plugin_root), "system", None, client=fake_client)

    with pytest.raises(FrozenInstanceError):
        ctx.render_code_field = None


def test_context_has_access_is_bound_to_the_logged_in_user(
    plugin_root: Path, fake_client, monkeypatch
) -> None:
    """A page calls ``ctx.has_access(resource, permission)``: the host helper
    takes the user positionally, so the context must bind it."""
    import app.utils

    seen = []

    def fake_has_access(resource, required_role, cookie_me, only_admin=False):
        seen.append((resource, required_role, cookie_me, only_admin))
        return True

    monkeypatch.setattr(app.utils, "has_access", fake_has_access)
    me = {"username": "admin", "id": "u-1", "agents": []}

    ctx = build_context(_entry(plugin_root), "system", me, client=fake_client)

    assert ctx.has_access("SYSTEM", "READ") is True
    assert seen == [("SYSTEM", "READ", me, False)]
