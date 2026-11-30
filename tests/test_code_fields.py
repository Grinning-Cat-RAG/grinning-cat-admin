"""Tests for the shared JSON/YAML code-field helpers."""

import pytest

from app.code_fields import CODE_LANGUAGES, SNIPPETS, STATIC_COMPLETIONS, language_for_format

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
