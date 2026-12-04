"""Tests for the JSON metadata code field, its live user key catalog and schema.

The user catalog is the live union of the keys already present on the agent's
users - never the agent metadata seed (``description``/``domain``/``public``)
- cached for 60 seconds so typing in the editor never triggers a request per
keystroke. The agent seed belongs to ``app/routes/utilities.py``.

The metadata *schema* is owned by the core: the ADMIN reads ``UserMetadata``
from ``/openapi.json`` (cached for 60 seconds) and degrades to an open object
schema when the spec cannot be read.
"""

import contextlib
import json
from types import SimpleNamespace

import pytest
import streamlit as st

from app.routes import users

AGENT_SEED = ["description", "domain", "public"]

USER_METADATA_SCHEMA = {
    "type": "object",
    "additionalProperties": True,
    "title": "UserMetadata",
}
OPENAPI_SPEC = {"components": {"schemas": {"UserMetadata": USER_METADATA_SCHEMA}}}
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


class _FakeUsersEndpoint:
    def __init__(self, users_list=None, user_data=None, error=None):
        self._users = users_list if users_list is not None else []
        self._user_data = user_data
        self._error = error
        self.get_users_calls = []
        self.posted = []
        self.updated = []

    def get_users(self, agent_id):
        self.get_users_calls.append(agent_id)
        if self._error:
            raise self._error
        return self._users

    def get_user(self, user_id, agent_id):
        return self._user_data

    def post_user(self, agent_id, username, password, permissions, metadata):
        self.posted.append(
            {
                "agent_id": agent_id,
                "username": username,
                "password": password,
                "permissions": permissions,
                "metadata": metadata,
            }
        )
        return SimpleNamespace(username=username)

    def put_user(self, **kwargs):
        self.updated.append(kwargs)
        return SimpleNamespace(username=kwargs["username"])


class _FakeAuth:
    def get_available_permissions(self):
        return {"CHAT": ["READ"]}


class _FakeClient:
    def __init__(self, endpoint, custom=None):
        self.users = endpoint
        self.auth = _FakeAuth()
        self.custom = custom or _FakeCustom(_FakeHttpSession(_FakeResponse(OPENAPI_SPEC)))


class _FakeColumn:
    def checkbox(self, *_args, **_kwargs):
        return True


class _FakeSpinner:
    def empty(self):
        return None


def _user(metadata):
    return SimpleNamespace(metadata=metadata)


def _client_with_spec(endpoint, spec):
    return _FakeClient(endpoint, _FakeCustom(_FakeHttpSession(_FakeResponse(spec))))


def _install_client(monkeypatch, endpoint):
    monkeypatch.setattr(users, "GrinningCatClient", lambda *_args, **_kwargs: _FakeClient(endpoint))


def _install_ui(monkeypatch, *, render_result="{}", text_input="alice"):
    calls = []
    toasts = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return render_result

    monkeypatch.setattr(users, "render_code_field", fake_render)
    monkeypatch.setattr(users, "run_toast", lambda: None)
    monkeypatch.setattr(users, "has_access", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(users, "build_client_configuration", lambda: {})
    monkeypatch.setattr(users, "show_overlay_spinner", lambda *_args, **_kwargs: _FakeSpinner())
    monkeypatch.setattr(users, "time", SimpleNamespace(time=lambda: 1000.0, sleep=lambda _seconds: None))
    monkeypatch.setattr(st, "header", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(st, "form", lambda *_args, **_kwargs: contextlib.nullcontext())
    monkeypatch.setattr(st, "text_input", lambda *_args, **_kwargs: text_input)
    monkeypatch.setattr(st, "columns", lambda count: [_FakeColumn() for _ in range(count)])
    monkeypatch.setattr(st, "write", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(st, "subheader", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(st, "divider", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(st, "error", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(st, "toast", lambda message, icon=None: toasts.append((message, icon)))
    monkeypatch.setattr(st, "form_submit_button", lambda *_args, **_kwargs: True)
    return calls, toasts


# --- _metadata_key_catalog ----------------------------------------------------


def test_metadata_key_catalog_returns_only_live_user_keys_sorted_and_deduped(session_state):
    endpoint = _FakeUsersEndpoint(
        [
            _user({"owner": "a", "description": "x"}),
            _user({"domain": "d", "owner": "b"}),
            _user(None),
            _user({}),
        ]
    )

    keys = users._metadata_key_catalog(_FakeClient(endpoint), "agent-1")

    assert keys == ["description", "domain", "owner"]
    assert endpoint.get_users_calls == ["agent-1"]


def test_metadata_key_catalog_does_not_include_the_agent_seed_keys(session_state):
    endpoint = _FakeUsersEndpoint([_user({"owner": "a"})])

    keys = users._metadata_key_catalog(_FakeClient(endpoint), "agent-1")

    assert keys == ["owner"]
    assert not set(AGENT_SEED) & set(keys)


def test_metadata_key_catalog_keeps_seed_lookalikes_that_are_live_user_keys(session_state):
    endpoint = _FakeUsersEndpoint([_user({"description": "x", "public": True})])

    keys = users._metadata_key_catalog(_FakeClient(endpoint), "agent-1")

    assert keys == ["description", "public"]


def test_metadata_key_catalog_caches_so_the_second_call_does_not_refetch(session_state, monkeypatch):
    endpoint = _FakeUsersEndpoint([_user({"owner": "a"})])
    client = _FakeClient(endpoint)
    now = [1000.0]
    monkeypatch.setattr(users, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None))

    first = users._metadata_key_catalog(client, "agent-1")
    now[0] += 59
    second = users._metadata_key_catalog(client, "agent-1")

    assert first == second == ["owner"]
    assert len(endpoint.get_users_calls) == 1
    assert session_state["metadata_keys::agent-1"]["keys"] == first


def test_metadata_key_catalog_refetches_after_the_60s_ttl(session_state, monkeypatch):
    endpoint = _FakeUsersEndpoint([_user({"owner": "a"})])
    client = _FakeClient(endpoint)
    now = [1000.0]
    monkeypatch.setattr(users, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None))

    users._metadata_key_catalog(client, "agent-1")
    now[0] += 61
    users._metadata_key_catalog(client, "agent-1")

    assert len(endpoint.get_users_calls) == 2


def test_metadata_key_catalog_returns_an_empty_list_on_api_failure(session_state, caplog):
    endpoint = _FakeUsersEndpoint(error=RuntimeError("boom"))

    with caplog.at_level("WARNING", logger="app.routes.users"):
        keys = users._metadata_key_catalog(_FakeClient(endpoint), "agent-1")

    assert keys == []
    assert any("metadata" in record.message.lower() for record in caplog.records)


def test_metadata_key_catalog_caches_the_empty_fallback_on_api_failure(session_state, monkeypatch):
    endpoint = _FakeUsersEndpoint(error=RuntimeError("boom"))
    client = _FakeClient(endpoint)
    now = [1000.0]
    monkeypatch.setattr(users, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None))

    first = users._metadata_key_catalog(client, "agent-1")
    now[0] += 59
    second = users._metadata_key_catalog(client, "agent-1")

    assert first == second == []
    assert len(endpoint.get_users_calls) == 1
    assert session_state["metadata_keys::agent-1"]["keys"] == []


# --- _metadata_schema ---------------------------------------------------------


def test_metadata_schema_extracts_user_metadata_from_the_openapi_spec(session_state):
    endpoint = _FakeUsersEndpoint([])
    client = _FakeClient(endpoint)

    schema = users._metadata_schema(client)

    assert schema == USER_METADATA_SCHEMA
    assert client.custom.get_http_session().get_calls == ["/openapi.json"]


def test_metadata_schema_caches_so_the_second_call_does_not_refetch(session_state, monkeypatch):
    endpoint = _FakeUsersEndpoint([])
    client = _FakeClient(endpoint)
    now = [1000.0]
    monkeypatch.setattr(users, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None))

    first = users._metadata_schema(client)
    now[0] += 59
    second = users._metadata_schema(client)

    assert first == second == USER_METADATA_SCHEMA
    assert len(client.custom.get_http_session().get_calls) == 1
    assert session_state["metadata_schema::user"]["schema"] == USER_METADATA_SCHEMA


def test_metadata_schema_refetches_after_the_60s_ttl(session_state, monkeypatch):
    endpoint = _FakeUsersEndpoint([])
    client = _FakeClient(endpoint)
    now = [1000.0]
    monkeypatch.setattr(users, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None))

    users._metadata_schema(client)
    now[0] += 61
    users._metadata_schema(client)

    assert len(client.custom.get_http_session().get_calls) == 2


@pytest.mark.parametrize(
    "spec",
    [
        {},
        {"components": {}},
        {"components": {"schemas": {}}},
        {"components": {"schemas": {"UserMetadata": "not-a-schema"}}},
    ],
)
def test_metadata_schema_falls_back_to_the_open_object_on_malformed_specs(
    session_state, caplog, spec
):
    client = _client_with_spec(_FakeUsersEndpoint([]), spec)

    with caplog.at_level("WARNING", logger="app.routes.users"):
        schema = users._metadata_schema(client)

    assert schema == OPEN_OBJECT_SCHEMA
    assert any("UserMetadata" in record.message for record in caplog.records)


def test_metadata_schema_falls_back_to_the_open_object_on_http_error(session_state, caplog):
    response = _FakeResponse(error=RuntimeError("500 Server Error"))
    client = _FakeClient(
        _FakeUsersEndpoint([]), _FakeCustom(_FakeHttpSession(response))
    )

    with caplog.at_level("WARNING", logger="app.routes.users"):
        schema = users._metadata_schema(client)

    assert schema == OPEN_OBJECT_SCHEMA
    assert any("UserMetadata" in record.message for record in caplog.records)


def test_metadata_schema_caches_the_fallback_on_failure(session_state, monkeypatch):
    response = _FakeResponse(error=RuntimeError("500 Server Error"))
    client = _FakeClient(
        _FakeUsersEndpoint([]), _FakeCustom(_FakeHttpSession(response))
    )
    now = [1000.0]
    monkeypatch.setattr(users, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _seconds: None))

    first = users._metadata_schema(client)
    now[0] += 59
    second = users._metadata_schema(client)

    assert first == second == OPEN_OBJECT_SCHEMA
    assert len(client.custom.get_http_session().get_calls) == 1


# --- _metadata_completions ----------------------------------------------------


def test_metadata_completions_quotes_every_key():
    assert users._metadata_completions(["description", "owner"]) == [
        {"caption": "description", "value": '"description": ', "meta": "metadata"},
        {"caption": "owner", "value": '"owner": ', "meta": "metadata"},
    ]


# --- call sites ---------------------------------------------------------------


def test_create_user_renders_the_json_code_field_with_catalog_completions(
    monkeypatch, session_state, no_rerun
):
    endpoint = _FakeUsersEndpoint([_user({"owner": "a"})])
    _install_client(monkeypatch, endpoint)
    calls, _toasts = _install_ui(monkeypatch)
    session_state["user_form_key"] = 3

    with pytest.raises(no_rerun):
        users._create_user("agent-1", {})

    assert len(calls) == 1
    language, value, kwargs = calls[0]
    assert language == "json"
    assert value == "{}"
    assert kwargs["key"] == "create_user_metadata_3"
    assert kwargs["label"] == "User Metadata (JSON)"
    assert kwargs["help"] == "Known keys: owner"
    assert kwargs["schema"] == USER_METADATA_SCHEMA
    assert kwargs["completions"] == users._metadata_completions(["owner"])
    assert endpoint.posted[0]["metadata"] == {}


def test_update_user_renders_the_json_code_field_with_catalog_completions(
    monkeypatch, session_state, no_rerun
):
    user_data = SimpleNamespace(
        username="alice",
        metadata={"owner": "a"},
        permissions={"CHAT": ["READ"]},
    )
    endpoint = _FakeUsersEndpoint([_user({"owner": "a"})], user_data=user_data)
    _install_client(monkeypatch, endpoint)
    calls, _toasts = _install_ui(monkeypatch)

    with pytest.raises(no_rerun):
        # The dialog decorator only opens the dialog; the body is the wrapped function.
        users._update_user.__wrapped__("agent-1", "user-1", {})

    assert len(calls) == 1
    language, value, kwargs = calls[0]
    assert language == "json"
    assert value == json.dumps({"owner": "a"}, indent=2)
    assert kwargs["key"] == "update_user_metadata_user-1"
    assert kwargs["label"] == "User Metadata (JSON)"
    assert kwargs["help"] == "Known keys: owner"
    assert kwargs["schema"] == USER_METADATA_SCHEMA
    assert kwargs["completions"] == users._metadata_completions(["owner"])
    assert endpoint.updated[0]["metadata"] == {}


def test_create_user_passes_the_api_schema_not_a_constructed_one(
    monkeypatch, session_state, no_rerun
):
    endpoint = _FakeUsersEndpoint([_user({"owner": "a"})])
    _install_client(monkeypatch, endpoint)
    calls, _toasts = _install_ui(monkeypatch)

    with pytest.raises(no_rerun):
        users._create_user("agent-1", {})

    schema = calls[0][2]["schema"]
    assert schema == USER_METADATA_SCHEMA
    assert "properties" not in schema
    assert calls[0][2]["help"] == "Known keys: owner"
    assert calls[0][2]["completions"] == users._metadata_completions(["owner"])


def test_update_user_passes_the_api_schema_not_a_constructed_one(
    monkeypatch, session_state, no_rerun
):
    user_data = SimpleNamespace(
        username="alice",
        metadata=None,
        permissions={"CHAT": ["READ"]},
    )
    endpoint = _FakeUsersEndpoint([_user({"owner": "a"})], user_data=user_data)
    _install_client(monkeypatch, endpoint)
    calls, _toasts = _install_ui(monkeypatch)

    with pytest.raises(no_rerun):
        users._update_user.__wrapped__("agent-1", "user-1", {})

    schema = calls[0][2]["schema"]
    assert schema == USER_METADATA_SCHEMA
    assert "properties" not in schema
    assert calls[0][2]["help"] == "Known keys: owner"
    assert calls[0][2]["completions"] == users._metadata_completions(["owner"])


def test_live_keys_still_feed_completions_and_help(
    monkeypatch, session_state, no_rerun
):
    endpoint = _FakeUsersEndpoint([_user({"owner": "a", "team": "b"})])
    _install_client(monkeypatch, endpoint)
    calls, _toasts = _install_ui(monkeypatch)

    with pytest.raises(no_rerun):
        users._create_user("agent-1", {})

    assert calls[0][2]["help"] == "Known keys: owner, team"
    assert calls[0][2]["completions"] == users._metadata_completions(["owner", "team"])
    assert calls[0][2]["schema"] == USER_METADATA_SCHEMA


def test_create_user_submit_still_parses_the_metadata_with_json_loads(
    monkeypatch, session_state, no_rerun
):
    endpoint = _FakeUsersEndpoint([])
    _install_client(monkeypatch, endpoint)
    _install_ui(monkeypatch, render_result='{"owner": "alice"}')

    with pytest.raises(no_rerun):
        users._create_user("agent-1", {})

    assert endpoint.posted[0]["metadata"] == {"owner": "alice"}


def test_create_user_invalid_json_keeps_the_existing_warning(
    monkeypatch, session_state, no_rerun
):
    endpoint = _FakeUsersEndpoint([_user({"owner": "a"})])
    _install_client(monkeypatch, endpoint)
    _calls, toasts = _install_ui(monkeypatch, render_result="{not valid json")

    with pytest.raises(no_rerun):
        users._create_user("agent-1", {})

    assert toasts[-1] == (
        "User alice created successfully! Metadata must be a valid JSON string. Ignoring metadata.",
        "⚠️",
    )
    assert endpoint.posted[0]["metadata"] == {}


def test_update_user_invalid_json_keeps_the_existing_warning(
    monkeypatch, session_state, no_rerun
):
    user_data = SimpleNamespace(
        username="alice",
        metadata={"owner": "a"},
        permissions={"CHAT": ["READ"]},
    )
    endpoint = _FakeUsersEndpoint([], user_data=user_data)
    _install_client(monkeypatch, endpoint)
    _install_ui(monkeypatch, render_result="{not valid json")

    with pytest.raises(no_rerun):
        users._update_user.__wrapped__("agent-1", "user-1", {})

    assert session_state["toast"] == {
        "message": "User alice updated successfully! Metadata must be a valid JSON string. Ignoring metadata.",
        "icon": "⚠️",
    }
    assert endpoint.updated[0]["metadata"] == {}
