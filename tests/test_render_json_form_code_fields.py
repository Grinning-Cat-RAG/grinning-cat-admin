"""Tests for wiring the shared JSON/YAML code field into generated settings forms.

These cover the seam in ``app.utils``: the JSON branch of ``render_json_form``
and the ``format``-driven string branch, plus the descriptor plumbing that
carries the nested content schema from the factory/plugin settings.
"""

import json
from types import SimpleNamespace

from grinning_cat_python_sdk.models.api.nested.plugins import PropertySettingsOutput

from app import utils


def _fake_st(**overrides):
    """A minimal stand-in for the streamlit module used by render_json_form."""
    calls = {
        "text_input": [],
        "text_area": [],
        "selectbox": [],
        "checkbox": [],
        "number_input": [],
        "error": [],
    }

    def record(name, default):
        def _fn(*args, **kwargs):
            calls[name].append((args, kwargs))
            return default

        return _fn

    fake = SimpleNamespace(
        text_input=record("text_input", "text-input-value"),
        text_area=record("text_area", "text-area-value"),
        selectbox=record("selectbox", "selectbox-value"),
        checkbox=record("checkbox", False),
        number_input=record("number_input", 0),
        error=record("error", None),
    )
    for name, value in overrides.items():
        setattr(fake, name, value)
    return fake, calls


def test_dict_value_renders_json_editor_and_returns_parsed_dict(monkeypatch):
    calls = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return '{"owner": "new"}'

    monkeypatch.setattr(utils, "render_code_field", fake_render)
    schema = {"type": "object", "properties": {"owner": {"type": "string"}}}
    types = {"metadata": {"type": "object", "schema": schema}}

    result = utils.render_json_form({"metadata": {"owner": "old"}}, types)

    assert result == {"metadata": {"owner": "new"}}
    assert len(calls) == 1
    language, value, kwargs = calls[0]
    assert language == "json"
    assert value == json.dumps({"owner": "old"}, indent=2)
    assert kwargs["key"] == "metadata"
    assert kwargs["schema"] is schema
    assert kwargs["allow_extra"] is True


def test_invalid_json_from_renderer_returns_original_and_no_second_error(monkeypatch):
    fake_st, calls = _fake_st()
    monkeypatch.setattr(utils, "st", fake_st)
    monkeypatch.setattr(utils, "render_code_field", lambda *a, **k: "{not valid json")

    types = {"metadata": {"type": "object"}}
    result = utils.render_json_form({"metadata": {"owner": "x"}}, types)

    assert result == {"metadata": {"owner": "x"}}
    # The renderer already surfaced the readable message; no duplicate st.error.
    assert calls["error"] == []


def test_yaml_format_string_renders_yaml_editor_with_x_schema(monkeypatch):
    calls = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return "owner: new"

    monkeypatch.setattr(utils, "render_code_field", fake_render)
    x_schema = {"type": "object"}
    types = {"script": {"type": "string", "format": "yaml", "x-schema": x_schema}}

    result = utils.render_json_form({"script": "owner: old"}, types)

    assert result == {"script": "owner: new"}
    language, value, kwargs = calls[0]
    assert language == "yaml"
    assert value == "owner: old"
    assert kwargs["key"] == "script"
    assert kwargs["schema"] is x_schema


def test_json_format_string_renders_json_editor(monkeypatch):
    calls = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return '{"a": 1}'

    monkeypatch.setattr(utils, "render_code_field", fake_render)
    types = {"script": {"type": "string", "format": "json"}}

    result = utils.render_json_form({"script": "{}"}, types)

    assert result == {"script": '{"a": 1}'}
    assert calls[0][0] == "json"


def test_password_field_stays_masked_text_input(monkeypatch):
    calls = []
    monkeypatch.setattr(utils, "render_code_field", lambda *a, **k: calls.append(a) or "")
    fake_st, st_calls = _fake_st()
    monkeypatch.setattr(utils, "st", fake_st)

    types = {"token": {"type": "string", "format": "password"}}
    result = utils.render_json_form({"token": "old"}, types)

    assert calls == []
    assert st_calls["text_input"], "password field must use st.text_input"
    assert st_calls["text_input"][0][1]["type"] == "password"
    assert result == {"token": "text-input-value"}


def test_multiline_string_without_format_stays_text_area(monkeypatch):
    calls = []
    monkeypatch.setattr(utils, "render_code_field", lambda *a, **k: calls.append(a) or "")
    fake_st, st_calls = _fake_st()
    monkeypatch.setattr(utils, "st", fake_st)

    types = {"prompt": {"type": "string"}}
    result = utils.render_json_form({"prompt": "line1\nline2"}, types)

    assert calls == []
    assert st_calls["text_area"], "plain multiline string must stay st.text_area"
    assert result == {"prompt": "text-area-value"}


def test_email_format_is_ignored(monkeypatch):
    calls = []
    monkeypatch.setattr(utils, "render_code_field", lambda *a, **k: calls.append(a) or "")
    fake_st, st_calls = _fake_st()
    monkeypatch.setattr(utils, "st", fake_st)

    types = {"email": {"type": "string", "format": "email"}}
    result = utils.render_json_form({"email": "old@example.com"}, types)

    assert calls == []
    assert st_calls["text_input"], "email is not a code language, keep text_input"
    assert result == {"email": "text-input-value"}


def test_factory_object_property_carries_raw_schema():
    prop = {"type": "object", "properties": {"owner": {"type": "string"}}}
    factory = SimpleNamespace(value={}, scheme={"properties": {"metadata": prop}})

    _values, types = utils.get_factory_settings(factory, is_selected=True)

    assert types["metadata"]["schema"] is prop


def test_factory_string_property_carries_x_schema():
    x_schema = {"type": "object"}
    prop = {"type": "string", "format": "yaml", "x-schema": x_schema}
    factory = SimpleNamespace(value={}, scheme={"properties": {"script": prop}})

    _values, types = utils.get_factory_settings(factory, is_selected=True)

    assert types["script"]["x-schema"] is x_schema


def test_get_settings_reads_x_schema_from_extra():
    x_schema = {"type": "object"}
    prop = PropertySettingsOutput(
        default="", type="string", extra={"format": "yaml", "x-schema": x_schema}
    )
    scheme = SimpleNamespace(properties={"script": prop})
    settings = SimpleNamespace(value={}, scheme=scheme)

    _values, types = utils.get_settings(settings, is_selected=True)

    assert types["script"]["x-schema"] is x_schema


def test_json_field_passes_its_key_as_label(monkeypatch):
    calls = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return '{"owner": "new"}'

    monkeypatch.setattr(utils, "render_code_field", fake_render)
    types = {"metadata": {"type": "object"}}

    utils.render_json_form({"metadata": {"owner": "old"}}, types)

    assert calls[0][2]["label"] == "metadata"


def test_yaml_format_field_passes_its_key_as_label(monkeypatch):
    calls = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return "owner: new"

    monkeypatch.setattr(utils, "render_code_field", fake_render)
    types = {"script": {"type": "string", "format": "yaml"}}

    utils.render_json_form({"script": "owner: old"}, types)

    assert calls[0][2]["label"] == "script"


def test_factory_object_property_carries_x_widget_x_options_and_x_key_map():
    prop = {
        "type": "object",
        "x-widget": "multiselect",
        "x-options": ["en_core_web_lg", "it_core_news_lg"],
        "x-key-map": {"en_core_web_lg": "en", "it_core_news_lg": "it"},
    }
    factory = SimpleNamespace(value={}, scheme={"properties": {"models": prop}})

    _values, types = utils.get_factory_settings(factory, is_selected=True)

    assert types["models"]["x-widget"] == "multiselect"
    assert types["models"]["x-options"] == ["en_core_web_lg", "it_core_news_lg"]
    assert types["models"]["x-key-map"] == {"en_core_web_lg": "en", "it_core_news_lg": "it"}


def test_multiselect_widget_dispatches_to_the_generic_field(monkeypatch):
    calls = []

    def fake_multiselect(value, **kwargs):
        calls.append((value, kwargs))
        return {"en": "en_core_web_lg"}

    monkeypatch.setattr(utils, "render_multiselect_field", fake_multiselect)
    types = {
        "models": {
            "type": "object",
            "x-widget": "multiselect",
            "x-options": ["en_core_web_lg", "it_core_news_lg"],
            "x-key-map": {"en_core_web_lg": "en", "it_core_news_lg": "it"},
        }
    }

    result = utils.render_json_form({"models": {"en": "en_core_web_lg"}}, types)

    assert result == {"models": {"en": "en_core_web_lg"}}
    value, kwargs = calls[0]
    assert value == {"en": "en_core_web_lg"}
    assert kwargs["key"] == "models"
    assert kwargs["label"] == "models"
    assert kwargs["options"] == ["en_core_web_lg", "it_core_news_lg"]
    assert kwargs["key_map"] == {"en_core_web_lg": "en", "it_core_news_lg": "it"}


def test_lines_widget_dispatches_to_the_lines_field(monkeypatch):
    calls = []

    def fake_lines(value, **kwargs):
        calls.append((value, kwargs))
        return ["a", "b"]

    monkeypatch.setattr(utils, "render_lines_field", fake_lines)
    types = {"patterns": {"type": "array", "x-widget": "lines"}}

    result = utils.render_json_form({"patterns": ["old"]}, types)

    assert result == {"patterns": ["a", "b"]}
    value, kwargs = calls[0]
    assert value == ["old"]
    assert kwargs["key"] == "patterns"
    assert kwargs["label"] == "patterns"


def test_lines_widget_does_not_use_the_json_editor(monkeypatch):
    calls = []
    monkeypatch.setattr(utils, "render_code_field", lambda *a, **k: calls.append(a) or "[]")
    monkeypatch.setattr(utils, "render_lines_field", lambda value, **kwargs: ["a"])

    types = {"patterns": {"type": "array", "x-widget": "lines"}}
    utils.render_json_form({"patterns": []}, types)

    assert calls == [], "x-widget lines must not fall through to the JSON editor"


def test_json_field_prefers_x_schema_over_the_raw_property_schema(monkeypatch):
    calls = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return '{"max_connection_pool_size": 10}'

    monkeypatch.setattr(utils, "render_code_field", fake_render)
    raw_schema = {"type": "object", "additionalProperties": True}
    curated_schema = {
        "type": "object",
        "additionalProperties": True,
        "properties": {"max_connection_pool_size": {"type": "integer"}},
    }
    types = {"neo4j_kwargs": {"type": "object", "schema": raw_schema, "x-schema": curated_schema}}

    result = utils.render_json_form({"neo4j_kwargs": {}}, types)

    assert result == {"neo4j_kwargs": {"max_connection_pool_size": 10}}
    assert calls[0][2]["schema"] is curated_schema


def test_json_field_falls_back_to_the_raw_schema_without_x_schema(monkeypatch):
    calls = []

    def fake_render(language, value, **kwargs):
        calls.append((language, value, kwargs))
        return "{}"

    monkeypatch.setattr(utils, "render_code_field", fake_render)
    raw_schema = {"type": "object", "properties": {"owner": {"type": "string"}}}
    types = {"metadata": {"type": "object", "schema": raw_schema}}

    utils.render_json_form({"metadata": {}}, types)

    assert calls[0][2]["schema"] is raw_schema


def test_lines_widget_dispatches_for_a_dict_value_too(monkeypatch):
    calls = []

    def fake_lines(value, **kwargs):
        calls.append((value, kwargs))
        return ["a"]

    monkeypatch.setattr(utils, "render_lines_field", fake_lines)
    types = {"patterns": {"type": "object", "x-widget": "lines"}}

    result = utils.render_json_form({"patterns": {"old": 1}}, types)

    assert result == {"patterns": ["a"]}
    assert calls[0][0] == {"old": 1}
