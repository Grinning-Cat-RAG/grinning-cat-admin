"""Tests for the shared JSON/YAML code-field helpers."""

import sys
import types

import pytest

from app.code_fields import (
    CODE_LANGUAGES,
    SNIPPETS,
    STATIC_COMPLETIONS,
    language_for_format,
    render_code_field,
    render_syntax_help,
)

ALIASES = {
    "json": "json",
    "application/json": "json",
    "text/json": "json",
    "yaml": "yaml",
    "yml": "yaml",
    "application/yaml": "yaml",
    "text/yaml": "yaml",
    "application/x-yaml": "yaml",
}


@pytest.mark.parametrize(("alias", "language"), sorted(ALIASES.items()))
def test_every_alias_maps_to_its_language(alias: str, language: str):
    assert language_for_format(alias) == language


def test_code_languages_registry_matches_the_aliases():
    assert CODE_LANGUAGES == ALIASES


def test_language_lookup_normalizes_case_and_whitespace():
    assert language_for_format("JSON") == "json"
    assert language_for_format(" YAML ") == "yaml"
    assert language_for_format("\tApplication/JSON\n") == "json"


@pytest.mark.parametrize(
    "value",
    ["javascript", "js", "password", "api-key", "secret", "bearer", None, "", "   ", "json5", "application/jsonp"],
)
def test_non_language_values_return_none(value: str | None):
    assert language_for_format(value) is None


def test_snippets_have_exactly_json_and_yaml():
    assert set(SNIPPETS) == {"json", "yaml"}
    for language, items in SNIPPETS.items():
        assert items, f"{language} snippets must not be empty"
        for item in items:
            assert set(item) == {"name", "code"}
            assert isinstance(item["name"], str) and item["name"]
            assert isinstance(item["code"], str) and item["code"]


def test_static_completions_have_exactly_json_and_yaml():
    assert set(STATIC_COMPLETIONS) == {"json", "yaml"}
    for language, items in STATIC_COMPLETIONS.items():
        assert items, f"{language} completions must not be empty"
        for item in items:
            assert set(item) == {"caption", "value", "meta", "score"}
            assert isinstance(item["caption"], str) and item["caption"]
            assert isinstance(item["value"], str)
            assert isinstance(item["meta"], str)
            assert isinstance(item["score"], int)


def test_static_completions_cover_the_expected_literals():
    assert {item["caption"] for item in STATIC_COMPLETIONS["json"]} == {"true", "false", "null"}
    assert {item["caption"] for item in STATIC_COMPLETIONS["yaml"]} == {"true", "false", "null", "~"}


# --- YAML parsing, document keys and line-accurate validation -----------------

from app.code_fields import document_keys, validate_yaml, yaml_document  # noqa: E402


def test_yaml_document_keeps_timestamps_as_strings():
    data, _nodes = yaml_document("created_at: 2026-01-01T00:00:00Z\n")
    assert data["created_at"] == "2026-01-01T00:00:00Z"


def test_yaml_document_types_only_bool_int_float_null():
    data, _nodes = yaml_document("a: true\nb: 3\nc: 1.5\nd: null\ne: hello\n")
    assert data == {"a": True, "b": 3, "c": 1.5, "d": None, "e": "hello"}


def test_yaml_document_empty_text_returns_none_and_no_nodes():
    assert yaml_document("") == (None, {})
    assert yaml_document("   \n\t\n") == (None, {})


def test_yaml_document_records_root_and_nested_nodes():
    _data, nodes = yaml_document("metadata:\n  owner: x\n")
    assert () in nodes
    assert ("metadata",) in nodes
    assert ("metadata", "owner") in nodes


def test_document_keys_returns_dotted_paths():
    keys = document_keys("metadata:\n  owner: x\n")
    assert ("metadata", "metadata") in keys
    assert ("owner", "metadata.owner") in keys


def test_document_keys_returns_empty_on_parse_error():
    assert document_keys("a: [1,\n") == []


def test_validate_yaml_empty_text_is_not_an_error():
    assert validate_yaml("", None) == ([], None)
    assert validate_yaml("   \n", None) == ([], None)


def test_validate_yaml_reports_syntax_error_with_mark():
    annotations, message = validate_yaml("a: [1,\n", None)
    assert len(annotations) == 1
    annotation = annotations[0]
    assert annotation["type"] == "error"
    assert annotation["row"] == 1
    assert annotation["column"] == 0
    assert message is not None and message.startswith("YAML line")


def test_validate_yaml_reports_type_violation_on_the_value_line():
    schema = {
        "type": "object",
        "properties": {"active_plugins": {"type": "object", "additionalProperties": {"type": "boolean"}}},
    }
    annotations, message = validate_yaml("active_plugins:\n  a: nope\n", schema)
    assert len(annotations) == 1
    assert annotations[0]["row"] == 1
    assert annotations[0]["type"] == "error"
    assert message is not None and message.startswith("YAML line 2:")


def test_validate_yaml_allows_free_key_under_metadata():
    schema = {"type": "object", "properties": {"metadata": {"type": "object", "additionalProperties": True}}}
    annotations, message = validate_yaml("metadata:\n  owner: x\n", schema, allow_extra=True)
    assert annotations == []
    assert message is None


def test_validate_yaml_allows_free_top_level_category():
    schema = {"type": "object", "additionalProperties": True}
    annotations, message = validate_yaml("custom_category:\n  x: 1\n", schema, allow_extra=True)
    assert annotations == []
    assert message is None


def test_validate_yaml_rejects_free_key_when_extra_not_allowed():
    schema = {"type": "object", "additionalProperties": False}
    annotations, _message = validate_yaml("custom_category:\n  x: 1\n", schema, allow_extra=False)
    assert len(annotations) == 1
    assert annotations[0]["type"] == "error"


def test_validate_yaml_non_mapping_root_against_object_schema():
    schema = {"type": "object"}
    annotations, _message = validate_yaml("- a\n", schema)
    assert len(annotations) == 1
    assert annotations[0]["row"] == 0


def test_validate_yaml_invalid_schema_does_not_raise():
    annotations, message = validate_yaml("a: 1\n", {"type": "not-a-real-type"})
    assert annotations == []
    assert message is not None and message.startswith("Invalid schema:")


# --- JSON validation with line-accurate schema errors -------------------------

from app.code_fields import validate_json  # noqa: E402


def test_validate_json_reports_syntax_error_from_json_decode_error():
    annotations, message = validate_json('{"a": }', None)
    assert len(annotations) == 1
    annotation = annotations[0]
    assert annotation["type"] == "error"
    assert annotation["row"] == 0
    assert annotation["column"] == 6
    assert message is not None and message.startswith("JSON line 1")


def test_validate_json_reports_multiline_syntax_error_on_the_right_row():
    annotations, message = validate_json('{\n  "a": 1,\n  "b": ,\n}', None)
    assert len(annotations) == 1
    assert annotations[0]["row"] == 2
    assert annotations[0]["type"] == "error"
    assert message is not None and message.startswith("JSON line 3")


def test_validate_json_reports_type_violation_on_the_value_line():
    schema = {
        "type": "object",
        "properties": {"active_plugins": {"type": "object", "additionalProperties": {"type": "boolean"}}},
    }
    annotations, message = validate_json('{"active_plugins": "x"}', schema)
    assert len(annotations) == 1
    assert annotations[0]["row"] == 0
    assert annotations[0]["type"] == "error"
    assert message is not None and message.startswith("JSON line 1:")


def test_validate_json_allows_free_key_under_metadata():
    schema = {"type": "object", "properties": {"metadata": {"type": "object", "additionalProperties": True}}}
    annotations, message = validate_json('{"metadata": {"owner": "x"}}', schema, allow_extra=True)
    assert annotations == []
    assert message is None


def test_validate_json_rejects_free_key_when_extra_not_allowed():
    schema = {"type": "object", "additionalProperties": False}
    annotations, _message = validate_json('{"metadata": {"owner": "x"}}', schema, allow_extra=False)
    assert len(annotations) == 1
    assert annotations[0]["type"] == "error"


def test_validate_json_valid_document_returns_no_annotations():
    schema = {"type": "object", "properties": {"a": {"type": "integer"}}}
    assert validate_json('{"a": 1}', schema) == ([], None)


def test_validate_json_empty_text_is_not_an_error():
    assert validate_json("", None) == ([], None)
    assert validate_json("   \n", None) == ([], None)


def test_validate_json_non_object_root_against_object_schema():
    schema = {"type": "object"}
    annotations, _message = validate_json("[1]", schema)
    assert len(annotations) == 1
    assert annotations[0]["row"] == 0


# --- Schema-compiled completions and snippet skeletons ------------------------

from app.code_fields import (  # noqa: E402
    merge_completions,
    normalize_completions,
    schema_to_completions,
    schema_to_snippet,
)

SCHEMA = {
    "type": "object",
    "properties": {
        "metadata": {"type": "object", "description": "Agent metadata"},
        "active_plugins": {"type": "object"},
        "mode": {"type": "string", "enum": ["fast", "slow"]},
    },
}


def test_schema_to_completions_uses_type_label_as_meta():
    items = schema_to_completions(SCHEMA)
    by_caption = {item["caption"]: item for item in items}
    assert by_caption["metadata"] == {
        "caption": "metadata",
        "value": "metadata: ",
        "meta": "dict",
        "score": 1000,
    }
    assert by_caption["active_plugins"] == {
        "caption": "active_plugins",
        "value": "active_plugins: ",
        "meta": "dict",
        "score": 1000,
    }
    assert by_caption["fast"] == {"caption": "fast", "value": "fast", "meta": "enum", "score": 900}
    assert by_caption["slow"] == {"caption": "slow", "value": "slow", "meta": "enum", "score": 900}


def test_schema_to_completions_meta_is_short_type_label_not_description():
    schema = {
        "type": "object",
        "properties": {
            "max_connection_pool_size": {"type": "integer", "description": "Pool size"},
            "connection_acquisition_timeout": {"type": "number"},
            "trust": {"type": "string"},
            "encrypted": {"type": "boolean"},
        },
    }
    by_caption = {item["caption"]: item for item in schema_to_completions(schema)}
    assert by_caption["max_connection_pool_size"]["meta"] == "int"
    assert by_caption["max_connection_pool_size"]["meta"] != "Pool size"
    assert by_caption["connection_acquisition_timeout"]["meta"] == "float"
    assert by_caption["trust"]["meta"] == "str"
    assert by_caption["encrypted"]["meta"] == "bool"


def test_schema_to_completions_merges_existing_and_document_keys():
    items = schema_to_completions(
        SCHEMA, existing_keys=["llm"], document_keys=[("owner", "metadata.owner")]
    )
    by_caption = {item["caption"]: item for item in items}
    assert by_caption["llm"] == {"caption": "llm", "value": "llm: ", "meta": "existing", "score": 800}
    assert by_caption["owner"]["value"] == "owner: "
    assert by_caption["owner"]["score"] == 800
    assert "metadata.owner" in by_caption["owner"]["meta"]


def test_schema_to_completions_dedupes_with_schema_winning():
    items = schema_to_completions(SCHEMA, existing_keys=["active_plugins"])
    matches = [item for item in items if item["caption"] == "active_plugins"]
    assert len(matches) == 1
    assert matches[0]["score"] == 1000


def test_schema_to_completions_prefixes_schema_derived_meta():
    items = schema_to_completions(SCHEMA, existing_keys=["llm"], schema_meta_prefix="schema")
    by_caption = {item["caption"]: item for item in items}
    assert by_caption["metadata"]["meta"] == "schema dict"
    assert by_caption["active_plugins"]["meta"] == "schema dict"
    assert by_caption["fast"]["meta"] == "schema enum"
    assert by_caption["llm"]["meta"] == "existing"


def test_schema_to_completions_empty_schema_returns_empty():
    assert schema_to_completions({}) == []
    assert schema_to_completions(None) == []
    assert schema_to_completions({}, existing_keys=["llm"]) == [
        {"caption": "llm", "value": "llm: ", "meta": "existing", "score": 800}
    ]


def test_schema_to_completions_tolerates_malformed_input():
    assert schema_to_completions({"type": "object"}) == []
    assert schema_to_completions({"properties": []}) == []
    assert schema_to_completions({"properties": {"mode": {"enum": "fast"}}}) == [
        {"caption": "mode", "value": "mode: ", "meta": "value", "score": 1000}
    ]
    assert schema_to_completions(None, existing_keys=None, document_keys=None) == []


def test_schema_to_completions_json_quotes_property_keys():
    schema = {"type": "object", "properties": {"description": {"type": "string"}}}
    assert schema_to_completions(schema, language="json") == [
        {"caption": "description", "value": '"description": ', "meta": "str", "score": 1000}
    ]


def test_schema_to_completions_defaults_to_yaml_unquoted_keys():
    schema = {"type": "object", "properties": {"description": {"type": "string"}}}
    assert schema_to_completions(schema) == [
        {"caption": "description", "value": "description: ", "meta": "str", "score": 1000}
    ]
    assert schema_to_completions(schema, language="yaml")[0]["value"] == "description: "


def test_schema_to_completions_json_quotes_existing_and_document_keys():
    items = schema_to_completions(
        None,
        existing_keys=["owner"],
        document_keys=[("domain", "metadata.domain")],
        language="json",
    )
    by_caption = {item["caption"]: item for item in items}
    assert by_caption["owner"]["value"] == '"owner": '
    assert by_caption["domain"]["value"] == '"domain": '
    assert by_caption["owner"]["meta"] == "existing"
    assert by_caption["domain"]["score"] == 800


def test_schema_to_completions_json_quotes_string_enum_values():
    schema = {"type": "object", "properties": {"mode": {"type": "string", "enum": ["fast", "slow"]}}}
    items = schema_to_completions(schema, language="json")
    by_caption = {item["caption"]: item for item in items}
    assert by_caption["fast"]["value"] == '"fast"'
    assert by_caption["slow"]["value"] == '"slow"'


def test_schema_to_completions_json_keeps_numeric_enum_values_bare():
    schema = {"type": "object", "properties": {"level": {"type": "integer", "enum": [1, 2]}}}
    items = schema_to_completions(schema, language="json")
    by_caption = {item["caption"]: item for item in items}
    assert by_caption["1"]["value"] == "1"
    assert by_caption["2"]["value"] == "2"


def test_schema_to_completions_yaml_keeps_string_enum_values_bare():
    schema = {"type": "object", "properties": {"mode": {"type": "string", "enum": ["fast"]}}}
    items = schema_to_completions(schema, language="yaml")
    by_caption = {item["caption"]: item for item in items}
    assert by_caption["fast"]["value"] == "fast"


def test_normalize_completions_accepts_strings_and_dicts():
    items = normalize_completions(["foo", {"caption": "bar", "value": "bar"}])
    assert items == [
        {"caption": "foo", "value": "foo", "meta": "", "score": 0},
        {"caption": "bar", "value": "bar", "meta": "", "score": 0},
    ]


def test_normalize_completions_never_raises_on_empty_input():
    assert normalize_completions(None) == []
    assert normalize_completions([]) == []
    assert normalize_completions([{"value": "no-caption"}, "", None]) == []


def test_merge_completions_dedupes_first_occurrence_wins():
    merged = merge_completions([{"caption": "a", "value": "a"}], [{"caption": "a", "value": "b"}])
    assert merged == [{"caption": "a", "value": "a", "meta": "", "score": 0}]


def test_schema_to_snippet_yaml_has_one_line_per_required_key():
    schema = {
        "type": "object",
        "required": ["a", "b"],
        "properties": {"a": {"type": "string"}, "b": {"type": "boolean"}},
    }
    items = schema_to_snippet(schema, "skeleton")
    assert len(items) == 1
    assert items[0]["name"] == "skeleton"
    assert "a:" in items[0]["code"]
    assert "b:" in items[0]["code"]
    assert items[0]["code"] == 'a: ""\nb: false'


def test_schema_to_snippet_json_quotes_keys():
    schema = {
        "type": "object",
        "required": ["a", "b"],
        "properties": {"a": {"type": "string"}, "b": {"type": "boolean"}},
    }
    items = schema_to_snippet(schema, "skeleton", language="json")
    assert '"a":' in items[0]["code"]
    assert '"b":' in items[0]["code"]
    assert items[0]["code"] == '"a": ""\n"b": false'


def test_schema_to_snippet_placeholders_by_type():
    schema = {
        "type": "object",
        "required": ["obj", "arr", "str", "int", "float", "bool", "nil", "unknown"],
        "properties": {
            "obj": {"type": "object"},
            "arr": {"type": "array"},
            "str": {"type": "string"},
            "int": {"type": "integer"},
            "float": {"type": "number"},
            "bool": {"type": "boolean"},
            "nil": {"type": "null"},
            "unknown": {},
        },
    }
    code = schema_to_snippet(schema, "skeleton")[0]["code"]
    assert code == 'obj: {}\narr: []\nstr: ""\nint: 0\nfloat: 0\nbool: false\nnil: null\nunknown: ""'


def test_schema_to_snippet_without_required_keys_is_empty():
    assert schema_to_snippet({"type": "object"}, "skeleton") == [{"name": "skeleton", "code": ""}]
    assert schema_to_snippet(None, "skeleton") == [{"name": "skeleton", "code": ""}]


def test_schema_to_snippet_unknown_required_key_gets_empty_string_placeholder():
    schema = {"type": "object", "required": ["ghost"], "properties": {}}
    assert schema_to_snippet(schema, "skeleton")[0]["code"] == 'ghost: ""'


# --- render_syntax_help and render_code_field ---------------------------------


class _FakeExpander:
    def __init__(self, title, icon=None):
        self.title = title
        self.icon = icon

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class FakeStreamlit:
    """Minimal stand-in for the streamlit surface the renderer touches."""

    def __init__(self, text_area_value=""):
        self.session_state = {}
        self.errors = []
        self.captions = []
        self.markdowns = []
        self.expanders = []
        self.text_area_calls = []
        self._text_area_value = text_area_value

    def text_area(self, label, value=None, height=None, key=None, help=None):
        self.text_area_calls.append({"label": label, "value": value, "height": height, "key": key, "help": help})
        return self._text_area_value

    def error(self, message):
        self.errors.append(message)

    def caption(self, message):
        self.captions.append(message)

    def markdown(self, text):
        self.markdowns.append(text)

    def expander(self, title, icon=None):
        expander = _FakeExpander(title, icon)
        self.expanders.append(expander)
        return expander


class FakeComponent:
    """Records code_editor kwargs and replays queued responses."""

    def __init__(self):
        self.calls = []
        self.responses = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0) if self.responses else None


def install_fakes(monkeypatch, *, text_area_value=""):
    fake_st = FakeStreamlit(text_area_value=text_area_value)
    component = FakeComponent()
    module = types.ModuleType("code_editor")
    module.code_editor = component
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)
    monkeypatch.setitem(sys.modules, "code_editor", module)
    return fake_st, component


def event(text, *, type_="debounce", id_="abc"):
    """Build a real component event (non-empty type and id)."""
    return {"type": type_, "id": id_, "text": text}


def test_render_syntax_help_renders_expander_and_cheat_sheet(monkeypatch):
    fake_st = FakeStreamlit()
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)

    render_syntax_help("json")

    assert len(fake_st.expanders) == 1
    assert fake_st.expanders[0].title == "Syntax help: JSON"
    assert fake_st.expanders[0].icon == ":material/help:"
    joined = "\n".join(fake_st.markdowns)
    assert "Start typing to see completions; snippets are available." in joined
    assert "Ctrl-J" not in joined
    assert "Ctrl+Space" not in joined


def test_render_syntax_help_json_drops_the_generic_value_lines(monkeypatch):
    fake_st = FakeStreamlit()
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)

    render_syntax_help("json")

    joined = "\n".join(fake_st.markdowns)
    for generic in ("Objects:", "Arrays:", "Strings:", "Booleans:", "null:"):
        assert generic not in joined


def test_render_syntax_help_yaml_mentions_mappings_and_indentation(monkeypatch):
    fake_st = FakeStreamlit()
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)

    render_syntax_help("yaml")

    assert fake_st.expanders[0].title == "Syntax help: YAML"
    joined = "\n".join(fake_st.markdowns)
    assert "mapping" in joined.lower()
    assert "indentation" in joined.lower()
    assert "Start typing" in joined


def test_render_syntax_help_lists_schema_keys_with_description_or_type(monkeypatch):
    fake_st = FakeStreamlit()
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)
    schema = {
        "type": "object",
        "properties": {
            "max_connection_pool_size": {"type": "integer", "description": "Pool size"},
            "trust": {"type": "string"},
        },
    }

    render_syntax_help("json", schema=schema)

    joined = "\n".join(fake_st.markdowns)
    assert "**Known keys**" in joined
    assert "- `max_connection_pool_size` — int — Pool size" in joined
    assert "- `trust` — str" in joined


def test_render_syntax_help_maps_json_types_to_readable_labels(monkeypatch):
    fake_st = FakeStreamlit()
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)
    schema = {
        "type": "object",
        "properties": {
            "max_connection_pool_size": {"type": "integer", "description": "Pool size"},
            "connection_acquisition_timeout": {"type": "number"},
            "trust": {"type": "string"},
            "encrypted": {"type": "boolean"},
            "hosts": {"type": "array"},
            "extra": {"type": "object"},
            "untyped": {"description": "No type"},
        },
    }

    render_syntax_help("json", schema=schema)

    joined = "\n".join(fake_st.markdowns)
    assert "- `max_connection_pool_size` — int — Pool size" in joined
    assert "- `connection_acquisition_timeout` — float" in joined
    assert "- `trust` — str" in joined
    assert "- `encrypted` — bool" in joined
    assert "- `hosts` — list" in joined
    assert "- `extra` — dict" in joined
    assert "- `untyped` — value — No type" in joined


def test_render_syntax_help_without_schema_has_no_known_keys(monkeypatch):
    fake_st = FakeStreamlit()
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)

    render_syntax_help("json")

    joined = "\n".join(fake_st.markdowns)
    assert "Known keys" not in joined


def test_render_syntax_help_hint_says_start_typing_without_shortcuts(monkeypatch):
    fake_st = FakeStreamlit()
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)

    render_syntax_help("json")

    joined = "\n".join(fake_st.markdowns)
    assert "Start typing" in joined
    assert "Ctrl-J" not in joined
    assert "Ctrl+Space" not in joined


def test_render_code_field_passes_no_keybindings(monkeypatch):
    _fake_st, component = install_fakes(monkeypatch)

    render_code_field("json", "{}", key="qa")

    assert "keybindings" not in component.calls[0]


def test_render_code_field_passes_the_schema_to_the_syntax_help(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    schema = {"type": "object", "properties": {"owner": {"type": "string", "description": "Owner name"}}}
    component.responses = [{"type": "", "id": "", "text": ""}, event('{"owner": "rita"}')]

    render_code_field("json", "{}", key="qa", schema=schema)
    assert "- `owner` — str — Owner name" in "\n".join(fake_st.markdowns)

    render_code_field("json", "{}", key="qa-event", schema=schema)
    assert "- `owner` — str — Owner name" in "\n".join(fake_st.markdowns)


def test_render_code_field_happy_path(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [event("a: 1\n")]
    schema = {"type": "object", "properties": {"owner": {"type": "string"}}}

    result = render_code_field("yaml", "a: 1\n", key="qa", schema=schema, height=[10, 30])

    assert result == "a: 1\n"
    assert fake_st.session_state["qa"] == "a: 1\n"
    assert "qa::editor" not in fake_st.session_state
    call = component.calls[0]
    assert call["lang"] == "yaml"
    assert call["key"] == "qa::editor"
    assert call["height"] == [10, 30]
    assert call["options"]["showLineNumbers"] is True
    assert call["props"]["annotations"] == []
    assert call["snippets"][0]
    captions = {item["caption"] for item in call["completions"]}
    assert "owner" in captions
    assert fake_st.expanders and fake_st.expanders[0].title == "Syntax help: YAML"
    assert any("Start typing" in text for text in fake_st.markdowns)


def test_render_code_field_json_happy_path(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [event('{"owner": "rita"}')]
    schema = {"type": "object", "properties": {"owner": {"type": "string"}}}

    result = render_code_field("json", '{"owner": "rita"}', key="qa", schema=schema)

    assert result == '{"owner": "rita"}'
    assert fake_st.session_state["qa"] == '{"owner": "rita"}'
    assert fake_st.errors == []
    assert component.calls[0]["lang"] == "json"


def test_render_code_field_passes_its_language_to_schema_completions(monkeypatch):
    _fake_st, component = install_fakes(monkeypatch)
    schema = {"type": "object", "properties": {"owner": {"type": "string"}}}

    render_code_field("json", "{}", key="qa", schema=schema)
    json_items = {item["caption"]: item for item in component.calls[0]["completions"]}
    assert json_items["owner"]["value"] == '"owner": '

    render_code_field("yaml", "{}", key="qa-yaml", schema=schema)
    yaml_items = {item["caption"]: item for item in component.calls[1]["completions"]}
    assert yaml_items["owner"]["value"] == "owner: "


def test_render_code_field_first_run_default_is_not_a_clear(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    fake_st.session_state["qa"] = "a: 1\n"
    component.responses = [{"type": "", "id": "", "text": ""}]

    result = render_code_field("yaml", "a: 1\n", key="qa")

    assert result == "a: 1\n"
    assert fake_st.session_state["qa"] == "a: 1\n"


def test_render_code_field_first_run_default_does_not_create_state(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [{"type": "", "id": "", "text": ""}]

    result = render_code_field("yaml", "a: 1\n", key="qa")

    assert result == "a: 1\n"
    assert "qa" not in fake_st.session_state


def test_render_code_field_first_run_renders_syntax_help(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [{"type": "", "id": "", "text": ""}]

    render_code_field("yaml", "a: 1\n", key="qa")

    assert fake_st.expanders and fake_st.expanders[0].title == "Syntax help: YAML"
    assert any("Start typing" in text for text in fake_st.markdowns)


def test_render_code_field_real_event_shows_only_the_new_error(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    current = "a: [\n"
    new_text = "a: 1\n  b: 2\n"
    fake_st.session_state["qa"] = current
    component.responses = [event(new_text)]
    _, old_message = validate_yaml(current, None)
    _, new_message = validate_yaml(new_text, None)
    assert old_message and new_message and old_message != new_message

    result = render_code_field("yaml", "", key="qa")

    assert result == new_text
    assert fake_st.errors == [new_message]


def test_render_code_field_no_change_shows_only_the_old_error(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    current = "a: [\n"
    fake_st.session_state["qa"] = current
    component.responses = [{"type": "", "id": "", "text": ""}]
    _, old_message = validate_yaml(current, None)
    assert old_message

    result = render_code_field("yaml", "", key="qa")

    assert result == current
    assert fake_st.errors == [old_message]


@pytest.mark.parametrize(
    "response",
    [
        {"type": "debounce", "id": "", "text": "a: 2\n"},
        {"type": "", "id": "abc", "text": "a: 2\n"},
    ],
)
def test_render_code_field_requires_both_type_and_id(monkeypatch, response):
    fake_st, component = install_fakes(monkeypatch)
    fake_st.session_state["qa"] = "a: 1\n"
    component.responses = [response]

    result = render_code_field("yaml", "a: 1\n", key="qa")

    assert result == "a: 1\n"
    assert fake_st.session_state["qa"] == "a: 1\n"


def test_render_code_field_real_event_clears_text(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    fake_st.session_state["qa"] = "a: 1\n"
    component.responses = [event("")]

    result = render_code_field("yaml", "a: 1\n", key="qa")

    assert result == ""
    assert fake_st.session_state["qa"] == ""


@pytest.mark.parametrize(
    "response",
    [
        None,
        "text",
        42,
        ["x"],
        {"text": None},
        {"text": 7},
        {"type": "debounce", "id": "abc", "text": None},
        {"type": "debounce", "id": "abc", "text": 7},
    ],
)
def test_render_code_field_ignores_non_dict_or_non_text_response(monkeypatch, response):
    fake_st, component = install_fakes(monkeypatch)
    fake_st.session_state["qa"] = "a: 1\n"
    component.responses = [response]

    result = render_code_field("yaml", "a: 1\n", key="qa")

    assert result == "a: 1\n"
    assert fake_st.session_state["qa"] == "a: 1\n"


@pytest.mark.parametrize("response", [None, {"type": "", "id": "", "text": ""}])
def test_render_code_field_invalid_initial_text_shows_error_on_first_render(monkeypatch, response):
    fake_st, component = install_fakes(monkeypatch)
    fake_st.session_state["qa"] = "a: [\n"
    component.responses = [response]

    result = render_code_field("yaml", "", key="qa")

    assert result == "a: [\n"
    assert fake_st.session_state["qa"] == "a: [\n"
    assert fake_st.errors
    assert component.calls[0]["props"]["annotations"]


def test_render_code_field_no_change_rerun_does_not_duplicate_error(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    fake_st.session_state["qa"] = "a: [\n"
    component.responses = [{"type": "", "id": "", "text": ""}, {"type": "", "id": "", "text": ""}]

    first = render_code_field("yaml", "", key="qa")
    assert first == "a: [\n"
    assert len(fake_st.errors) == 1

    second = render_code_field("yaml", "", key="qa")
    assert second == "a: [\n"
    assert len(fake_st.errors) == 2  # one per render, never two in the same render
    assert fake_st.session_state["qa"] == "a: [\n"


def test_render_code_field_yaml_without_schema_still_reports_syntax(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [event("a: [\n")]

    result = render_code_field("yaml", "", key="qa", schema=None)

    assert result == "a: [\n"
    assert fake_st.errors
    assert fake_st.session_state["qa::annotations"]
    assert fake_st.session_state["qa"] == "a: [\n"


def test_render_code_field_invalid_yaml_with_schema_keeps_text(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [event("active_plugins: foo\n")]
    schema = {"type": "object", "properties": {"active_plugins": {"type": "object"}}}

    result = render_code_field("yaml", "", key="qa", schema=schema)

    assert result == "active_plugins: foo\n"
    assert fake_st.session_state["qa"] == "active_plugins: foo\n"
    assert fake_st.errors
    assert fake_st.session_state["qa::annotations"]


def test_render_code_field_invalid_json_with_schema_keeps_text(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [event('{"a": }')]
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}

    result = render_code_field("json", "", key="qa", schema=schema)

    assert result == '{"a": }'
    assert fake_st.session_state["qa"] == '{"a": }'
    assert fake_st.errors
    assert fake_st.session_state["qa::annotations"]


def test_render_code_field_falls_back_when_component_is_missing(monkeypatch):
    fake_st = FakeStreamlit(text_area_value="fallback text")
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)
    monkeypatch.setitem(sys.modules, "code_editor", None)

    result = render_code_field("yaml", "a: 1\n", key="qa", label="Patch", help="patch help")

    assert result == "fallback text"
    assert fake_st.text_area_calls == [
        {"label": "Patch", "value": "a: 1\n", "height": 150, "key": "qa", "help": "patch help"}
    ]
    assert fake_st.captions == ["Plain text editor: the code editor component is unavailable."]


def test_render_code_field_falls_back_when_component_raises(monkeypatch):
    fake_st, _component = install_fakes(monkeypatch, text_area_value="fallback text")

    def boom(**_kwargs):
        raise RuntimeError("component exploded")

    sys.modules["code_editor"].code_editor = boom

    result = render_code_field("json", "{}", key="qa")

    assert result == "fallback text"
    assert fake_st.text_area_calls[0]["key"] == "qa"
    assert fake_st.captions


def test_render_code_field_uses_fresh_annotations_not_stale_state(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    fake_st.session_state["qa"] = "a: 1\n"
    fake_st.session_state["qa::annotations"] = [{"row": 9, "column": 9, "text": "stale", "type": "error"}]
    component.responses = [{"type": "", "id": "", "text": ""}]

    render_code_field("yaml", "a: 1\n", key="qa")

    assert component.calls[0]["props"]["annotations"] == []


def test_render_code_field_merges_caller_completions(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [event("a: 1\n")]

    render_code_field("yaml", "a: 1\n", key="qa", completions=["custom_key"])

    captions = {item["caption"] for item in component.calls[0]["completions"]}
    assert "custom_key" in captions
    assert "true" in captions


# --- label and help rendering -------------------------------------------------


def test_render_code_field_renders_label_and_help_above_the_editor(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [event("a: 1\n")]

    render_code_field("yaml", "a: 1\n", key="qa", label="Patch", help="patch help")

    assert "**Patch**" in fake_st.markdowns
    assert "patch help" in fake_st.captions
    assert fake_st.text_area_calls == []


def test_render_code_field_without_label_renders_no_markdown_label(monkeypatch):
    fake_st, component = install_fakes(monkeypatch)
    component.responses = [event("a: 1\n")]

    render_code_field("yaml", "a: 1\n", key="qa")

    assert not any(text.startswith("**") for text in fake_st.markdowns)


def test_render_code_field_fallback_keeps_the_text_area_label_only(monkeypatch):
    fake_st = FakeStreamlit(text_area_value="fallback text")
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)
    monkeypatch.setitem(sys.modules, "code_editor", None)

    render_code_field("yaml", "a: 1\n", key="qa", label="Patch", help="patch help")

    assert fake_st.text_area_calls[0]["label"] == "Patch"
    assert "**Patch**" not in fake_st.markdowns
    assert fake_st.captions == ["Plain text editor: the code editor component is unavailable."]
