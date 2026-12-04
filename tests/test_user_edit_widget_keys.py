"""The update-user dialog widgets must be scoped to the current user.

The bug: the permissions checkboxes used a fixed ``key=f"{resource}_{permission}"``
so opening the dialog for a second user reused the first user's widget state and
showed the wrong flags. The username/password inputs and the form key were fixed
too. Every widget is now keyed by ``user_id``.
"""

import contextlib
from types import SimpleNamespace

import pytest
import streamlit as st

from app.routes import users

AVAILABLE = {"USERS": ["READ", "WRITE"], "CHAT": ["READ"]}


class _FakeUsersEndpoint:
    def __init__(self, user_data=None, error=None):
        self._user_data = user_data
        self._error = error
        self.updated = []
        self.get_user_calls = []

    def get_users(self, agent_id):
        return []

    def get_user(self, user_id, agent_id):
        self.get_user_calls.append((user_id, agent_id))
        if self._error:
            raise self._error
        return self._user_data

    def put_user(self, **kwargs):
        self.updated.append(kwargs)
        return SimpleNamespace(username=kwargs["username"])


class _FakeAuth:
    def __init__(self, available):
        self._available = available

    def get_available_permissions(self):
        return self._available


class _FakeClient:
    def __init__(self, endpoint, available):
        self.users = endpoint
        self.auth = _FakeAuth(available)


class _FakeSpinner:
    def empty(self):
        return None


class _FakeColumn:
    def __init__(self, capture):
        self._capture = capture

    def checkbox(self, label, value=False, key=None, **kwargs):
        self._capture.checkbox_calls.append({"label": label, "value": value, "key": key, **kwargs})
        return self._capture.checkbox_value(value, key)


class _Capture:
    """Minimal fake ``st`` for ``_update_user`` recording every widget key.

    ``checkbox_value`` models Streamlit's real widget state: an existing key
    keeps its value, a new key takes ``value=`` as its default. That is exactly
    the mechanism that leaked one user's flags into another user's dialog.
    """

    def __init__(self, *, state, toggle=lambda _key: False):
        self.state = state
        self.toggle = toggle
        self.checkbox_calls = []
        self.text_input_calls = []
        self.form_calls = []
        self.errors = []

    def form(self, key, **kwargs):
        self.form_calls.append((key, kwargs))
        return contextlib.nullcontext()

    def text_input(self, label, **kwargs):
        self.text_input_calls.append((label, kwargs))
        return kwargs.get("value", "")

    def make_columns(self, count):
        return [_FakeColumn(self) for _ in range(count)]

    def checkbox_value(self, default, key):
        if key not in self.state:
            self.state[key] = True if self.toggle(key) else default
        return self.state[key]


def _run_update_dialog(
    monkeypatch,
    no_rerun,
    *,
    user_id="user-2",
    user_data=None,
    endpoint_error=None,
    state=None,
    toggle=lambda _key: False,
):
    if user_data is None:
        user_data = SimpleNamespace(username="bob", metadata=None, permissions={})
    endpoint = _FakeUsersEndpoint(user_data, error=endpoint_error)
    capture = _Capture(state=state if state is not None else {}, toggle=toggle)

    monkeypatch.setattr(users, "GrinningCatClient", lambda *_a, **_k: _FakeClient(endpoint, AVAILABLE))
    monkeypatch.setattr(users, "render_code_field", lambda *_a, **_k: "{}")
    monkeypatch.setattr(users, "run_toast", lambda: None)
    monkeypatch.setattr(users, "has_access", lambda *_a, **_k: True)
    monkeypatch.setattr(users, "build_client_configuration", lambda: {})
    monkeypatch.setattr(users, "show_overlay_spinner", lambda *_a, **_k: _FakeSpinner())
    monkeypatch.setattr(users, "time", SimpleNamespace(time=lambda: 1000.0, sleep=lambda _s: None))
    monkeypatch.setattr(st, "header", lambda *_a, **_k: None)
    monkeypatch.setattr(st, "form", capture.form)
    monkeypatch.setattr(st, "text_input", capture.text_input)
    monkeypatch.setattr(st, "columns", capture.make_columns)
    monkeypatch.setattr(st, "write", lambda *_a, **_k: None)
    monkeypatch.setattr(st, "subheader", lambda *_a, **_k: None)
    monkeypatch.setattr(st, "divider", lambda *_a, **_k: None)
    monkeypatch.setattr(st, "error", lambda message: capture.errors.append(message))
    monkeypatch.setattr(st, "toast", lambda *_a, **_k: None)
    monkeypatch.setattr(st, "form_submit_button", lambda *_a, **_k: True)

    with pytest.raises(no_rerun):
        users._update_user.__wrapped__("agent-1", user_id, {})
    return endpoint, capture


# --- helper -------------------------------------------------------------------


def test_permission_widget_key_includes_the_user_id():
    assert users._permission_widget_key("user-2", "USERS", "READ") == "user-2_USERS_READ"


# --- widget keys --------------------------------------------------------------


def test_update_dialog_scopes_every_permission_checkbox_to_the_user(monkeypatch, session_state, no_rerun):
    _endpoint, capture = _run_update_dialog(monkeypatch, no_rerun)

    keys = [call["key"] for call in capture.checkbox_calls]
    assert keys == ["user-2_USERS_READ", "user-2_USERS_WRITE", "user-2_CHAT_READ"]
    old_keys = {f"{resource}_{perm}" for resource, perms in AVAILABLE.items() for perm in perms}
    assert not old_keys & set(keys)


def test_update_dialog_scopes_username_password_and_form_to_the_user(monkeypatch, session_state, no_rerun):
    _endpoint, capture = _run_update_dialog(monkeypatch, no_rerun)

    assert capture.form_calls[0][0] == "update_user_form_user-2"
    labels = [label for label, _kwargs in capture.text_input_calls]
    assert labels == ["Username", "Password (leave blank to keep current)"]
    assert [kwargs["key"] for _label, kwargs in capture.text_input_calls] == [
        "update_username_user-2",
        "update_password_user-2",
    ]


def test_two_users_get_disjoint_widget_keys(monkeypatch, session_state, no_rerun):
    state = {}
    _endpoint_a, capture_a = _run_update_dialog(
        monkeypatch, no_rerun, user_id="user-a", state=state
    )
    _endpoint_b, capture_b = _run_update_dialog(
        monkeypatch, no_rerun, user_id="user-b", state=state
    )

    keys_a = {call["key"] for call in capture_a.checkbox_calls}
    keys_b = {call["key"] for call in capture_b.checkbox_calls}
    assert keys_a == {"user-a_USERS_READ", "user-a_USERS_WRITE", "user-a_CHAT_READ"}
    assert keys_b == {"user-b_USERS_READ", "user-b_USERS_WRITE", "user-b_CHAT_READ"}
    assert not keys_a & keys_b


# --- the reported bug: stale widget state across users ------------------------


def test_user_b_does_not_inherit_user_as_toggled_permissions(monkeypatch, session_state, no_rerun):
    state = {}

    _endpoint_a, _capture_a = _run_update_dialog(
        monkeypatch,
        no_rerun,
        user_id="user-a",
        user_data=SimpleNamespace(username="alice", metadata=None, permissions={}),
        state=state,
        toggle=lambda key: key.endswith("USERS_READ"),
    )
    endpoint_b, _capture_b = _run_update_dialog(
        monkeypatch,
        no_rerun,
        user_id="user-b",
        user_data=SimpleNamespace(username="bob", metadata=None, permissions={}),
        state=state,
    )

    # B stored no permissions and toggled nothing: A's READ must not leak in.
    assert endpoint_b.updated[0]["permissions"] is None


# --- submitted payload still comes from the current user's selections ----------


def test_update_submit_uses_the_current_users_selections(monkeypatch, session_state, no_rerun):
    state = {}

    endpoint_a, capture_a = _run_update_dialog(
        monkeypatch,
        no_rerun,
        user_id="user-a",
        user_data=SimpleNamespace(username="alice", metadata=None, permissions={}),
        state=state,
        toggle=lambda key: key.endswith("CHAT_READ"),
    )
    assert endpoint_a.updated[0]["permissions"] == {"CHAT": ["READ"]}

    endpoint_b, capture_b = _run_update_dialog(
        monkeypatch,
        no_rerun,
        user_id="user-b",
        user_data=SimpleNamespace(username="bob", metadata=None, permissions={"USERS": ["WRITE"]}),
        state=state,
        toggle=lambda key: key.endswith("USERS_READ"),
    )

    # B keeps its stored WRITE and adds the READ it toggled; nothing from A.
    assert set(endpoint_b.updated[0]["permissions"]["USERS"]) == {"WRITE", "READ"}
    assert set(endpoint_b.updated[0]["permissions"]) == {"USERS"}
    read_keys = {call["key"] for call in capture_b.checkbox_calls if call["label"] == "READ"}
    assert read_keys == {"user-b_USERS_READ", "user-b_CHAT_READ"}
    assert capture_a.form_calls[0][0] != capture_b.form_calls[0][0]


# --- adversarial: empty permissions / missing user ----------------------------


def test_update_with_no_permissions_selected_submits_none(monkeypatch, session_state, no_rerun):
    endpoint, _capture = _run_update_dialog(
        monkeypatch,
        no_rerun,
        user_data=SimpleNamespace(username="bob", metadata=None, permissions={}),
    )

    assert endpoint.updated[0]["permissions"] is None


def test_update_missing_user_shows_an_error_without_rendering_widgets(monkeypatch, session_state):
    monkeypatch.setattr(users, "GrinningCatClient", lambda *_a, **_k: _FakeClient(_FakeUsersEndpoint(error=RuntimeError("404")), AVAILABLE))
    monkeypatch.setattr(users, "has_access", lambda *_a, **_k: True)
    monkeypatch.setattr(users, "build_client_configuration", lambda: {})
    monkeypatch.setattr(users, "run_toast", lambda: None)
    monkeypatch.setattr(st, "header", lambda *_a, **_k: None)
    errors = []
    monkeypatch.setattr(st, "error", lambda message: errors.append(message))

    form_calls = []
    monkeypatch.setattr(st, "form", lambda *args, **kwargs: form_calls.append((args, kwargs)))

    users._update_user.__wrapped__("agent-1", "missing-user", {})

    assert errors == ["User with ID `missing-user` not found"]
    assert form_calls == []
