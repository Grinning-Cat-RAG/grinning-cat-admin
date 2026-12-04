"""Tests for the line-list text area field.

The widget edits a list of strings (one entry per line): the saved list is
joined with newlines for the text area, and the returned list is stripped,
blank lines dropped, and order preserved.
"""

import sys

from app.code_fields import render_lines_field


class FakeStreamlit:
    """Minimal stand-in for the streamlit surface the widget touches."""

    def __init__(self, text):
        self.text = text
        self.text_area_calls = []

    def text_area(self, label, value=None, height=None, key=None, help=None):
        self.text_area_calls.append(
            {"label": label, "value": value, "height": height, "key": key, "help": help}
        )
        return self.text


def install(monkeypatch, text):
    fake = FakeStreamlit(text)
    monkeypatch.setitem(sys.modules, "streamlit", fake)
    return fake


def test_splits_strips_drops_blank_lines_and_preserves_order(monkeypatch):
    install(monkeypatch, "  a  \n\n b \n")

    result = render_lines_field(["old"], key="patterns", label="patterns")

    assert result == ["a", "b"]


def test_whitespace_only_lines_are_dropped(monkeypatch):
    install(monkeypatch, "a\n   \n\t\nb")

    result = render_lines_field([], key="patterns", label="patterns")

    assert result == ["a", "b"]


def test_none_value_renders_empty_and_returns_empty_list(monkeypatch):
    fake = install(monkeypatch, "")

    result = render_lines_field(None, key="patterns", label="patterns")

    assert result == []
    assert fake.text_area_calls[0]["value"] == ""


def test_empty_list_renders_empty_and_returns_empty_list(monkeypatch):
    fake = install(monkeypatch, "")

    result = render_lines_field([], key="patterns", label="patterns")

    assert result == []
    assert fake.text_area_calls[0]["value"] == ""


def test_list_value_is_joined_with_newlines_for_the_text_area(monkeypatch):
    fake = install(monkeypatch, "a\nb")

    render_lines_field(["a", "b"], key="patterns", label="patterns", help="one per line")

    call = fake.text_area_calls[0]
    assert call["label"] == "patterns"
    assert call["value"] == "a\nb"
    assert call["height"] == 150
    assert call["key"] == "patterns"
    assert call["help"] == "one per line"


def test_tuple_value_is_joined_with_newlines(monkeypatch):
    fake = install(monkeypatch, "a\nb")

    render_lines_field(("a", "b"), key="patterns", label="patterns")

    assert fake.text_area_calls[0]["value"] == "a\nb"


def test_string_value_is_used_as_is(monkeypatch):
    fake = install(monkeypatch, "a\nb")

    result = render_lines_field("a\nb", key="patterns", label="patterns")

    assert fake.text_area_calls[0]["value"] == "a\nb"
    assert result == ["a", "b"]


def test_dict_value_falls_back_to_str(monkeypatch):
    fake = install(monkeypatch, "")

    render_lines_field({"a": 1}, key="patterns", label="patterns")

    assert fake.text_area_calls[0]["value"] == str({"a": 1})
