"""Tests for the agent metadata JSON editor and its agent-only key catalog.

The seed keys ``description``/``domain``/``public`` describe agent metadata and
belong to this editor only: the user metadata catalog in ``app.routes.users``
is live-only and must never inherit them.
"""

import contextlib
import json
from types import SimpleNamespace

import pytest
import streamlit as st

from app.routes import utilities

SEED = ["description", "domain", "public"]


class _FakeSpinner:
    def empty(self):
        return None


class _FakeUtils:
    def __init__(self):
        self.created = []
        self.updated = []
        self.created_result = SimpleNamespace(created=True)
        self.updated_result = SimpleNamespace(updated=True)

    def post_agent_create(self, agent_id, metadata):
        self.created.append({"agent_id": agent_id, "metadata": metadata})
        return self.created_result

    def put_agent(self, agent_id, metadata):
        self.updated.append({"agent_id": agent_id, "metadata": metadata})
        return self.updated_result


class _FakeClient:
    def __init__(self, utils):
        self.utils = utils


def _install_client(monkeypatch, utils):
    client = _FakeClient(utils)
    monkeypatch.setattr(utilities, "GrinningCatClient", lambda *_args, **_kwargs: client)
    return client


def _install_ui(monkeypatch, *, render_result="{}"):
    calls = []
    warnings = []
    toasts = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return render_result

    monkeypatch.setattr(utilities, "render_code_field", fake_render)
    monkeypatch.setattr(utilities, "run_toast", lambda: None)
    monkeypatch.setattr(utilities, "has_access", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(utilities, "build_client_configuration", lambda: {})
    monkeypatch.setattr(utilities, "build_me_data", lambda: None)
    monkeypatch.setattr(utilities, "show_overlay_spinner", lambda *_args, **_kwargs: _FakeSpinner())
    monkeypatch.setattr(
        utilities, "time", SimpleNamespace(time=lambda: 1000.0, sleep=lambda _seconds: None)
    )
    monkeypatch.setattr(st, "header", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(st, "form", lambda *_args, **_kwargs: contextlib.nullcontext())
    monkeypatch.setattr(st, "text_input", lambda *_args, **_kwargs: "new-agent")
    monkeypatch.setattr(st, "form_submit_button", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(st, "warning", lambda message, *_args, **_kwargs: warnings.append(message))
    monkeypatch.setattr(st, "error", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(st, "toast", lambda message, icon=None: toasts.append((message, icon)))
    return calls, warnings, toasts


# --- _agent_metadata_catalog --------------------------------------------------


def test_agent_metadata_catalog_adds_the_seed_to_the_live_keys_sorted_and_deduped():
    keys = utilities._agent_metadata_catalog(
        {"owner": "a", "description": "x", "domain": "d"}
    )

    assert keys == ["description", "domain", "owner", "public"]


def test_agent_metadata_catalog_is_the_seed_for_empty_metadata():
    assert utilities._agent_metadata_catalog({}) == SEED
    assert utilities._agent_metadata_catalog(None) == SEED


# --- _agent_metadata_completions ----------------------------------------------


def test_agent_metadata_completions_quotes_every_key():
    assert utilities._agent_metadata_completions(["description", "owner"]) == [
        {"caption": "description", "value": '"description": ', "meta": "metadata"},
        {"caption": "owner", "value": '"owner": ', "meta": "metadata"},
    ]


# --- call sites ---------------------------------------------------------------


def test_create_agent_renders_the_json_editor_with_the_agent_catalog(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    calls, _warnings, _toasts = _install_ui(monkeypatch)

    with pytest.raises(no_rerun):
        utilities._create_agent(None)

    assert len(calls) == 1
    language, value, kwargs = calls[0]
    assert language == "json"
    assert value == "{}"
    assert kwargs["key"] == "create_agent_metadata"
    assert kwargs["label"] == "Agent Metadata (JSON)"
    assert kwargs["help"] == "Known keys: description, domain, public"
    assert kwargs["schema"] == {
        "type": "object",
        "additionalProperties": True,
        "properties": {key: {} for key in SEED},
    }
    assert kwargs["completions"] == utilities._agent_metadata_completions(SEED)
    assert utils.created == [{"agent_id": "new-agent", "metadata": {}}]


def test_update_agent_renders_the_json_editor_with_seed_plus_live_keys(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    calls, _warnings, _toasts = _install_ui(monkeypatch)
    catalog = ["description", "domain", "owner", "public"]

    with pytest.raises(no_rerun):
        utilities._update_agent.__wrapped__("agent-1", {"owner": "alice"}, None)

    assert len(calls) == 1
    language, value, kwargs = calls[0]
    assert language == "json"
    assert value == json.dumps({"owner": "alice"}, indent=2)
    assert kwargs["key"] == "update_agent_metadata_agent-1"
    assert kwargs["label"] == "Agent Metadata"
    assert kwargs["help"] == "Known keys: " + ", ".join(catalog)
    assert kwargs["schema"] == {
        "type": "object",
        "additionalProperties": True,
        "properties": {key: {} for key in catalog},
    }
    assert kwargs["completions"] == utilities._agent_metadata_completions(catalog)
    assert utils.updated == [{"agent_id": "agent-1", "metadata": {}}]


def test_create_agent_submit_still_parses_the_metadata_with_json_loads(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    _install_ui(monkeypatch, render_result='{"owner": "alice"}')

    with pytest.raises(no_rerun):
        utilities._create_agent(None)

    assert utils.created == [{"agent_id": "new-agent", "metadata": {"owner": "alice"}}]


def test_update_agent_submit_still_parses_the_metadata_with_json_loads(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    _install_ui(monkeypatch, render_result='{"owner": "alice"}')

    with pytest.raises(no_rerun):
        utilities._update_agent.__wrapped__("agent-1", None, None)

    assert utils.updated == [{"agent_id": "agent-1", "metadata": {"owner": "alice"}}]


def test_create_agent_invalid_json_keeps_the_existing_warning(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    _calls, warnings, _toasts = _install_ui(monkeypatch, render_result="{not valid json")

    with pytest.raises(no_rerun):
        utilities._create_agent(None)

    assert warnings == ["Metadata must be a valid JSON string. Ignoring metadata."]
    assert utils.created == [{"agent_id": "new-agent", "metadata": None}]


def test_update_agent_invalid_json_keeps_the_existing_warning(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    _install_ui(monkeypatch, render_result="{not valid json")

    with pytest.raises(no_rerun):
        utilities._update_agent.__wrapped__("agent-1", {"owner": "alice"}, None)

    assert session_state["toast"] == {
        "message": "Metadata must be a valid JSON string. Ignoring metadata.",
        "icon": "⚠️",
    }
    assert utils.updated == []
