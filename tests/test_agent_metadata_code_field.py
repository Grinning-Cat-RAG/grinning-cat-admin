"""Tests for the agent metadata JSON editor, its live key catalog and schema.

The known agent metadata keys are owned by the core: the ADMIN reads
``AgentMetadata`` from ``/openapi.json`` (cached for 60 seconds) and degrades
to an open object schema when the spec cannot be read. The catalog only feeds
the completions/help with the keys already present on the agent; there is no
ADMIN-side seed.
"""

import contextlib
import json
from types import SimpleNamespace

import pytest
import streamlit as st

from app.routes import utilities

AGENT_METADATA_SCHEMA = {
    "type": "object",
    "additionalProperties": True,
    "title": "AgentMetadata",
    "properties": {
        "description": {"type": "string"},
        "domain": {"type": "string"},
        "public": {"type": "boolean"},
    },
}
OPENAPI_SPEC = {"components": {"schemas": {"AgentMetadata": AGENT_METADATA_SCHEMA}}}
OPEN_OBJECT_SCHEMA = {"type": "object", "additionalProperties": True}


class _FakeResponse:
    def __init__(self, payload=None, error=None):
        self._payload = payload
        self._error = error

    def raise_for_status(self):
        if self._error is not None:
            raise self._error

    def json(self):
        return self._payload


class _FakeHttpSession:
    def __init__(self, response):
        self._response = response
        self.get_calls = []

    def get(self, url):
        self.get_calls.append(url)
        return self._response


class _FakeCustom:
    def __init__(self, session):
        self._session = session

    def get_http_session(self):
        return self._session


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
    def __init__(self, utils, custom=None):
        self.utils = utils
        self.custom = custom or _FakeCustom(_FakeHttpSession(_FakeResponse(OPENAPI_SPEC)))


def _client_with_spec(utils, spec):
    return _FakeClient(utils, _FakeCustom(_FakeHttpSession(_FakeResponse(spec))))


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


def test_agent_metadata_catalog_returns_only_live_keys_sorted_and_deduped():
    keys = utilities._agent_metadata_catalog(
        {"owner": "a", "description": "x", "domain": "d"}
    )

    assert keys == ["description", "domain", "owner"]


def test_agent_metadata_catalog_is_empty_for_empty_metadata():
    assert utilities._agent_metadata_catalog({}) == []
    assert utilities._agent_metadata_catalog(None) == []


def test_no_agent_metadata_seed_keys_remain():
    assert not hasattr(utilities, "_AGENT_METADATA_SEED_KEYS")


# --- _agent_metadata_schema ---------------------------------------------------


def test_agent_metadata_schema_extracts_agent_metadata_from_the_openapi_spec(session_state):
    utils = _FakeUtils()
    client = _FakeClient(utils)

    schema = utilities._agent_metadata_schema(client)

    assert schema == AGENT_METADATA_SCHEMA
    assert client.custom.get_http_session().get_calls == ["/openapi.json"]


def test_agent_metadata_schema_caches_so_the_second_call_does_not_refetch(
    session_state, monkeypatch
):
    utils = _FakeUtils()
    client = _FakeClient(utils)
    now = [1000.0]
    monkeypatch.setattr(
        utilities, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None)
    )

    first = utilities._agent_metadata_schema(client)
    now[0] += 59
    second = utilities._agent_metadata_schema(client)

    assert first == second == AGENT_METADATA_SCHEMA
    assert len(client.custom.get_http_session().get_calls) == 1
    assert session_state["metadata_schema::agent"]["schema"] == AGENT_METADATA_SCHEMA


def test_agent_metadata_schema_refetches_after_the_60s_ttl(session_state, monkeypatch):
    utils = _FakeUtils()
    client = _FakeClient(utils)
    now = [1000.0]
    monkeypatch.setattr(
        utilities, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None)
    )

    utilities._agent_metadata_schema(client)
    now[0] += 61
    utilities._agent_metadata_schema(client)

    assert len(client.custom.get_http_session().get_calls) == 2


@pytest.mark.parametrize(
    "spec",
    [
        {},
        {"components": {}},
        {"components": {"schemas": {}}},
        {"components": {"schemas": {"AgentMetadata": "not-a-schema"}}},
    ],
)
def test_agent_metadata_schema_falls_back_to_the_open_object_on_malformed_specs(
    session_state, caplog, spec
):
    client = _client_with_spec(_FakeUtils(), spec)

    with caplog.at_level("WARNING", logger="app.routes.utilities"):
        schema = utilities._agent_metadata_schema(client)

    assert schema == OPEN_OBJECT_SCHEMA
    assert any("AgentMetadata" in record.message for record in caplog.records)


def test_agent_metadata_schema_falls_back_to_the_open_object_on_http_error(
    session_state, caplog
):
    response = _FakeResponse(error=RuntimeError("500 Server Error"))
    client = _FakeClient(_FakeUtils(), _FakeCustom(_FakeHttpSession(response)))

    with caplog.at_level("WARNING", logger="app.routes.utilities"):
        schema = utilities._agent_metadata_schema(client)

    assert schema == OPEN_OBJECT_SCHEMA
    assert any("AgentMetadata" in record.message for record in caplog.records)


def test_agent_metadata_schema_caches_the_fallback_on_failure(session_state, monkeypatch):
    response = _FakeResponse(error=RuntimeError("500 Server Error"))
    client = _FakeClient(_FakeUtils(), _FakeCustom(_FakeHttpSession(response)))
    now = [1000.0]
    monkeypatch.setattr(
        utilities, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None)
    )

    first = utilities._agent_metadata_schema(client)
    now[0] += 59
    second = utilities._agent_metadata_schema(client)

    assert first == second == OPEN_OBJECT_SCHEMA
    assert len(client.custom.get_http_session().get_calls) == 1


# --- _agent_metadata_completions ----------------------------------------------


def test_agent_metadata_completions_quotes_every_key():
    assert utilities._agent_metadata_completions(["description", "owner"]) == [
        {"caption": "description", "value": '"description": ', "meta": "metadata"},
        {"caption": "owner", "value": '"owner": ', "meta": "metadata"},
    ]


# --- call sites ---------------------------------------------------------------


def test_create_agent_renders_the_json_editor_with_the_api_schema(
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
    assert kwargs["help"] == "Known keys: "
    assert kwargs["schema"] == AGENT_METADATA_SCHEMA
    assert "properties" not in kwargs["schema"] or kwargs["schema"] == AGENT_METADATA_SCHEMA
    assert kwargs["completions"] == utilities._agent_metadata_completions([])
    assert utils.created == [{"agent_id": "new-agent", "metadata": {}}]


def test_update_agent_renders_the_json_editor_with_live_keys_and_api_schema(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    calls, _warnings, _toasts = _install_ui(monkeypatch)

    with pytest.raises(no_rerun):
        utilities._update_agent.__wrapped__("agent-1", {"owner": "alice"}, None)

    assert len(calls) == 1
    language, value, kwargs = calls[0]
    assert language == "json"
    assert value == json.dumps({"owner": "alice"}, indent=2)
    assert kwargs["key"] == "update_agent_metadata_agent-1"
    assert kwargs["label"] == "Agent Metadata"
    assert kwargs["help"] == "Known keys: owner"
    assert kwargs["schema"] == AGENT_METADATA_SCHEMA
    assert kwargs["completions"] == utilities._agent_metadata_completions(["owner"])
    assert utils.updated == [{"agent_id": "agent-1", "metadata": {}}]


def test_create_agent_passes_the_api_schema_not_a_constructed_one(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    calls, _warnings, _toasts = _install_ui(monkeypatch)

    with pytest.raises(no_rerun):
        utilities._create_agent(None)

    schema = calls[0][2]["schema"]
    assert schema == AGENT_METADATA_SCHEMA
    assert schema["properties"] == AGENT_METADATA_SCHEMA["properties"]
    assert calls[0][2]["help"] == "Known keys: "


def test_update_agent_passes_the_api_schema_not_a_constructed_one(
    monkeypatch, session_state, no_rerun
):
    utils = _FakeUtils()
    _install_client(monkeypatch, utils)
    calls, _warnings, _toasts = _install_ui(monkeypatch)

    with pytest.raises(no_rerun):
        utilities._update_agent.__wrapped__("agent-1", {"owner": "alice"}, None)

    schema = calls[0][2]["schema"]
    assert schema == AGENT_METADATA_SCHEMA
    assert "owner" not in schema["properties"]
    assert calls[0][2]["help"] == "Known keys: owner"
    assert calls[0][2]["completions"] == utilities._agent_metadata_completions(["owner"])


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
