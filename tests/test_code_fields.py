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
