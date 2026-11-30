"""Single home for the JSON/YAML code-field helpers used by the admin UI.

This module owns the format-to-language registry plus the static snippet and
completion catalogs shared by every code field. It is deliberately import-safe:
no UI-framework or editor-component imports live here, so it can be imported
by tests and by light consumers without pulling the UI stack.
"""

CODE_LANGUAGES: dict[str, str] = {
    "json": "json",
    "application/json": "json",
    "text/json": "json",
    "yaml": "yaml",
    "yml": "yaml",
    "application/yaml": "yaml",
    "text/yaml": "yaml",
    "application/x-yaml": "yaml",
}


def language_for_format(value: str | None) -> str | None:
    """Map a declared ``format`` value to a supported editor language.

    The lookup is exact after lowercasing and stripping: no substring matching,
    so unrelated formats (``password``, ``api-key``, ...) never turn into a code
    field.
    """
    if not isinstance(value, str):
        return None
    return CODE_LANGUAGES.get(value.strip().lower())


SNIPPETS: dict[str, list[dict[str, str]]] = {
    "json": [
        {"name": "object", "code": '{\n  "key": "value"\n}'},
        {"name": "array", "code": '[\n  "item"\n]'},
        {"name": "nested", "code": '{\n  "outer": {\n    "inner": "value"\n  }\n}'},
        {"name": "scalar", "code": '"value"'},
    ],
    "yaml": [
        {"name": "mapping", "code": "key: value"},
        {"name": "sequence", "code": "- item"},
        {"name": "nested", "code": "outer:\n  inner: value"},
        {"name": "multi-document", "code": "---\nkey: value\n---\nkey: other"},
        {"name": "anchor", "code": "defaults: &defaults\n  key: value\ncopy: *defaults"},
    ],
}

STATIC_COMPLETIONS: dict[str, list[dict[str, str | int]]] = {
    "json": [
        {"caption": "true", "value": "true", "meta": "literal", "score": 1000},
        {"caption": "false", "value": "false", "meta": "literal", "score": 1000},
        {"caption": "null", "value": "null", "meta": "literal", "score": 1000},
    ],
    "yaml": [
        {"caption": "true", "value": "true", "meta": "literal", "score": 1000},
        {"caption": "false", "value": "false", "meta": "literal", "score": 1000},
        {"caption": "null", "value": "null", "meta": "literal", "score": 1000},
        {"caption": "~", "value": "~", "meta": "literal", "score": 1000},
    ],
}
