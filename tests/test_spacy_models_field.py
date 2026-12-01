"""Tests for the spaCy models multiselect field.

The widget edits a ``{language: model}`` mapping: the multiselect offers the
curated catalog plus any model already saved (so an unknown current model is
never dropped), and the returned dict keeps one model per language.
"""

import sys

from app.code_fields import render_spacy_models_field

CATALOG = ["en_core_web_lg", "en_core_web_sm", "it_core_news_lg"]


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


def test_preselects_the_current_models(monkeypatch):
    fake = install(monkeypatch, ["en_core_web_lg"])

    render_spacy_models_field(
        {"en": "en_core_web_lg"}, key="spacy_models", label="spacy_models", help="models", options=CATALOG
    )

    call = fake.multiselect_calls[0]
    assert call["label"] == "spacy_models"
    assert call["key"] == "spacy_models"
    assert call["help"] == "models"
    assert call["default"] == ["en_core_web_lg"]
    assert call["options"] == sorted(CATALOG)


def test_builds_the_language_dict_from_two_selections(monkeypatch):
    install(monkeypatch, ["en_core_web_lg", "it_core_news_lg"])

    result = render_spacy_models_field(
        {"en": "en_core_web_lg"}, key="spacy_models", label="spacy_models", options=CATALOG
    )

    assert result == {"en": "en_core_web_lg", "it": "it_core_news_lg"}


def test_duplicate_language_warns_and_keeps_the_last(monkeypatch):
    fake = install(monkeypatch, ["en_core_web_sm", "en_core_web_lg"])

    result = render_spacy_models_field({}, key="spacy_models", label="spacy_models", options=CATALOG)

    assert result == {"en": "en_core_web_lg"}
    assert fake.warnings == ["One model per language: keeping en_core_web_lg for 'en'"]


def test_preserves_an_unknown_current_model_in_the_options(monkeypatch):
    fake = install(monkeypatch, ["en_custom_model"])

    result = render_spacy_models_field(
        {"en": "en_custom_model"}, key="spacy_models", label="spacy_models", options=CATALOG
    )

    call = fake.multiselect_calls[0]
    assert "en_custom_model" in call["options"]
    assert call["default"] == ["en_custom_model"]
    assert result == {"en": "en_custom_model"}


def test_empty_value_and_no_selection_returns_an_empty_dict(monkeypatch):
    fake = install(monkeypatch, [])

    result = render_spacy_models_field(None, key="spacy_models", label="spacy_models", options=CATALOG)

    assert result == {}
    assert fake.multiselect_calls[0]["default"] == []
    assert fake.warnings == []
