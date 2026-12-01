"""Regression tests for the chat page.

The page used to read the logged-in user's id from ``st.session_state["user_id"]``,
a key nothing assigns anymore: it returned before rendering ``st.chat_input``,
so the chat input never appeared for a logged-in user.
"""
import asyncio

import streamlit as st

from app import utils
from app.routes import message


ME = {
    "username": "admin",
    "id": "user-1",
    "exp": 4102444800,
    "agents": [
        {"agent_name": "agent-a", "user": {"id": "user-1", "permissions": {"CHAT": ["READ", "WRITE"]}}},
        {"agent_name": "agent-b", "user": {"id": "user-2", "permissions": {"CHAT": ["READ"]}}},
    ],
}


class _Container:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class _FakeClient:
    def __init__(self, *_args, **_kwargs):
        pass


# --- resolving the logged-in user for an agent --------------------------------

def test_get_agent_user_id_returns_the_user_of_the_matching_agent():
    assert utils.get_agent_user_id(ME, "agent-a") == "user-1"
    assert utils.get_agent_user_id(ME, "agent-b") == "user-2"


def test_get_agent_user_id_returns_none_when_it_cannot_resolve():
    assert utils.get_agent_user_id(ME, "agent-z") is None
    assert utils.get_agent_user_id(None, "agent-a") is None
    assert utils.get_agent_user_id({}, "agent-a") is None


# --- chat page ----------------------------------------------------------------

def test_chat_renders_the_input_for_the_logged_in_user(session_state, monkeypatch):
    """A logged-in user with CHAT/WRITE must reach st.chat_input: the page must
    not early-return because session_state has no 'user_id'."""
    session_state["agent_id"] = "agent-a"

    chat_input_calls = []
    errors = []

    def fake_chat_input(*args, **kwargs):
        chat_input_calls.append(kwargs)
        return None

    monkeypatch.setattr(message, "run_toast", lambda: None)
    monkeypatch.setattr(message, "GrinningCatClient", _FakeClient)
    monkeypatch.setattr(message, "build_client_configuration", lambda: None)
    monkeypatch.setattr(st, "header", lambda *args, **kwargs: None)
    monkeypatch.setattr(st, "error", lambda *args, **kwargs: errors.append(args))
    monkeypatch.setattr(st, "write", lambda *args, **kwargs: None)
    monkeypatch.setattr(st, "chat_message", lambda *args, **kwargs: _Container())
    monkeypatch.setattr(st, "chat_input", fake_chat_input)

    asyncio.run(message.chat(ME))

    assert chat_input_calls, "chat_input must be rendered for the logged-in user"
    assert errors == []
