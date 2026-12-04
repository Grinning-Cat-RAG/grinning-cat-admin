"""Tests for the generic multiselect field.

The widget edits a ``{key: option}`` mapping declared by a plugin through
``x-widget: multiselect`` + ``x-options`` + ``x-key-map``. The multiselect
offers the declared options plus any value already saved (so an unknown
current value is never dropped), and the returned dict keeps one option per
mapped key.
"""

import sys
from pathlib import Path

from app.code_fields import render_multiselect_field

CATALOG = ["en_core_web_lg", "en_core_web_sm", "it_core_news_lg"]
KEY_MAP = {
    "en_core_web_lg": "en",
    "en_core_web_sm": "en",
    "it_core_news_lg": "it",
}


class FakeStreamlit:
    """Minimal stand-in for the streamlit surface the widget touches."""

    def __init__(self, chosen):
        self.chosen = chosen
        self.multiselect_calls = []
        self.warnings = []

    def multiselect(self, label, options=None, default=None, key=None, help=None):
        self.multiselect_calls.append(
            {"label": label, "options": options, "default": default, "key": key, "help": help}
        )
        return self.chosen

    def warning(self, message):
        self.warnings.append(message)


def install(monkeypatch, chosen):
    fake = FakeStreamlit(chosen)
    monkeypatch.setitem(sys.modules, "streamlit", fake)
    return fake


def test_preselects_the_current_values(monkeypatch):
    fake = install(monkeypatch, ["en_core_web_lg"])

    render_multiselect_field(
        {"en": "en_core_web_lg"},
        key="spacy_models",
        label="spacy_models",
        help="models",
        options=CATALOG,
        key_map=KEY_MAP,
    )

    call = fake.multiselect_calls[0]
    assert call["label"] == "spacy_models"
    assert call["key"] == "spacy_models"
    assert call["help"] == "models"
    assert call["default"] == ["en_core_web_lg"]
    assert call["options"] == sorted(CATALOG)


def test_builds_the_mapped_dict_from_two_selections(monkeypatch):
    install(monkeypatch, ["en_core_web_lg", "it_core_news_lg"])

    result = render_multiselect_field(
        {"en": "en_core_web_lg"},
        key="spacy_models",
        label="spacy_models",
        options=CATALOG,
        key_map=KEY_MAP,
    )

    assert result == {"en": "en_core_web_lg", "it": "it_core_news_lg"}


def test_duplicate_mapped_keys_warn_and_keep_the_last(monkeypatch):
    fake = install(monkeypatch, ["en_core_web_sm", "en_core_web_lg"])

    result = render_multiselect_field(
        {}, key="spacy_models", label="spacy_models", options=CATALOG, key_map=KEY_MAP
    )

    assert result == {"en": "en_core_web_lg"}
    assert fake.warnings == ["One value per key: keeping en_core_web_lg for 'en'"]


def test_preserves_an_unknown_current_value_in_the_options(monkeypatch):
    fake = install(monkeypatch, ["en_custom_model"])

    result = render_multiselect_field(
        {"en": "en_custom_model"},
        key="spacy_models",
        label="spacy_models",
        options=CATALOG,
        key_map=KEY_MAP,
    )

    call = fake.multiselect_calls[0]
    assert "en_custom_model" in call["options"]
    assert call["default"] == ["en_custom_model"]
    # The map does not know the custom model: it maps to itself, never dropped.
    assert result == {"en_custom_model": "en_custom_model"}


def test_empty_value_and_no_selection_returns_an_empty_dict(monkeypatch):
    fake = install(monkeypatch, [])

    result = render_multiselect_field(
        None, key="spacy_models", label="spacy_models", options=CATALOG, key_map=KEY_MAP
    )

    assert result == {}
    assert fake.multiselect_calls[0]["default"] == []
    assert fake.warnings == []


def test_missing_key_map_maps_each_option_to_itself(monkeypatch):
    install(monkeypatch, ["en_core_web_lg", "it_core_news_lg"])

    result = render_multiselect_field(
        {}, key="spacy_models", label="spacy_models", options=CATALOG
    )

    assert result == {"en_core_web_lg": "en_core_web_lg", "it_core_news_lg": "it_core_news_lg"}


def test_admin_has_no_spacy_specific_code():
    """The prefix logic lives in the plugin: ADMIN must stay generic."""
    app_dir = Path(__file__).resolve().parents[1] / "app"
    offenders = [
        str(path.relative_to(app_dir))
        for path in app_dir.rglob("*.py")
        if "spacy" in path.read_text(encoding="utf-8").lower()
    ]
    assert offenders == []
