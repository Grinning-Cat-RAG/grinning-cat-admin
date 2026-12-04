"""The Plugins list must use the system endpoints when agent == system.

CAT has no per-agent plugin object for the ``system`` scope, so calling the
per-agent endpoint with ``system`` returns a 500.  The list has to branch on
the selected agent.
"""

from __future__ import annotations

from types import SimpleNamespace

import streamlit as st

from app.routes import plugins

ME = {"username": "admin", "agents": []}


class _Ctx:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class _RecordingEndpoint:
    def __init__(self):
        self.calls = []

    def get_available_plugins(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return SimpleNamespace(installed=[], registry=[])


class _Client:
    def __init__(self):
        self.plugins = _RecordingEndpoint()
        self.admins = _RecordingEndpoint()
        self.custom = SimpleNamespace(get_custom=lambda *args, **kwargs: [])


def _stub_layout(monkeypatch, errors):
    monkeypatch.setattr(st, "header", lambda *a, **k: None)
    monkeypatch.setattr(st, "text_input", lambda *a, **k: "")
    monkeypatch.setattr(st, "error", lambda *a, **k: errors.append(a))
    for name in (
        "info",
        "subheader",
        "markdown",
        "divider",
        "json",
        "write",
        "warning",
        "toast",
    ):
        monkeypatch.setattr(st, name, lambda *a, **k: None)
    monkeypatch.setattr(st, "expander", lambda *a, **k: _Ctx())
    monkeypatch.setattr(
        st,
        "columns",
        lambda spec: [
            _Ctx()
            for _ in range(len(spec) if isinstance(spec, (list, tuple)) else spec)
        ],
    )
    monkeypatch.setattr(st, "button", lambda *a, **k: False)
    monkeypatch.setattr(st, "rerun", lambda: None)


def _run_list(monkeypatch, session_state, agent_id):
    errors = []
    client = _Client()
    _stub_layout(monkeypatch, errors)
    monkeypatch.setattr(plugins, "has_access", lambda *a, **k: True)
    monkeypatch.setattr(plugins, "GrinningCatClient", lambda *_a, **_k: client)
    session_state["agent_id"] = agent_id

    plugins._list_plugins(ME)

    return client, errors


def test_list_plugins_uses_the_system_endpoint_when_agent_is_system(
    monkeypatch, session_state
):
    client, errors = _run_list(monkeypatch, session_state, "system")

    assert client.admins.calls
    assert client.plugins.calls == []
    assert errors == []


def test_list_plugins_uses_the_per_agent_endpoint_for_a_real_agent(
    monkeypatch, session_state
):
    client, errors = _run_list(monkeypatch, session_state, "agent-x")

    assert client.plugins.calls
    assert client.admins.calls == []
    assert errors == []
