"""Runtime context handed to a plugin ADMIN page's ``render(ctx)``.

The context is the only surface a plugin page needs: the CAT client, the
selected agent, the logged-in user, the host helpers and a logger. It is frozen
so a page cannot replace the injected dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Callable

from app.plugins_ui.registry import AdminEntry


@dataclass(frozen=True)
class PluginPageContext:
    """Everything a plugin page may use while rendering."""

    plugin_id: str
    component_id: str
    plugin_dir: Path
    client: Any
    agent_id: str
    me: dict | None
    user: dict | None  # the logged-in user's record for ``agent_id``, None when the user has none there
    has_access: Callable[..., bool]
    render_json_form: Callable[..., dict]
    render_code_field: Callable[..., str]
    log: Callable[..., None]


def _default_log(plugin_id: str) -> Callable[..., None]:
    def _log(message: str, *args: Any) -> None:
        print(f"[plugin-ui:{plugin_id}] {message}", *args)

    return _log


def build_context(
    entry: AdminEntry,
    agent_id: str,
    me: dict | None,
    client: Any | None = None,
    log: Callable[..., None] | None = None,
) -> PluginPageContext:
    """Build the context for ``entry``.

    The CAT client is created from the current session configuration unless one
    is supplied (tests pass a fake client).
    """
    from grinning_cat_python_sdk import GrinningCatClient

    from app.code_fields import render_code_field
    from app.utils import build_client_configuration, has_access, render_json_form

    if client is None:
        client = GrinningCatClient(build_client_configuration())

    cookie_me = me if isinstance(me, dict) else {}
    # the logged-in user's record (id, permissions) for the selected agent: /auth/me lists one per agent
    user = next(
        (agent.get("user") for agent in cookie_me.get("agents") or [] if agent.get("agent_name") == agent_id),
        None,
    )
    return PluginPageContext(
        plugin_id=entry.plugin_id,
        component_id=entry.component_id,
        plugin_dir=entry.plugin_dir,
        client=client,
        agent_id=agent_id,
        me=me,
        user=user,
        # The host helper takes the logged-in user positionally; bind it here so
        # a page can call ``ctx.has_access(resource, permission)``.
        has_access=partial(has_access, cookie_me=cookie_me),
        render_json_form=render_json_form,
        render_code_field=render_code_field,
        log=log or _default_log(entry.plugin_id),
    )
