"""Single home for the JSON/YAML code-field helpers used by the admin UI.

This module owns the format-to-language registry plus the static snippet and
completion catalogs shared by every code field. It is deliberately import-safe:
no UI-framework or editor-component imports live here, so it can be imported
by tests and by light consumers without pulling the UI stack.
"""

import json
import logging

import jsonschema
import yaml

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


# --- YAML parsing, document keys and line-accurate validation -----------------

_TYPED_SCALAR_TAGS = frozenset(
    {
        "tag:yaml.org,2002:bool",
        "tag:yaml.org,2002:int",
        "tag:yaml.org,2002:float",
        "tag:yaml.org,2002:null",
    }
)


def _scalar_value(node: yaml.ScalarNode) -> object:
    """Return a JSON-compatible value for a scalar node.

    Only bool/int/float/null are typed; every other tag (notably
    ``tag:yaml.org,2002:timestamp``) keeps the raw string so a header such as
    ``created_at: 2026-01-01T00:00:00Z`` round-trips unchanged.
    """
    if node.tag in _TYPED_SCALAR_TAGS:
        try:
            return yaml.safe_load(node.value)
        except yaml.YAMLError:
            return node.value
    return node.value


def _build_document(node: yaml.Node, path: tuple, nodes: dict[tuple, yaml.Node]) -> object:
    nodes[path] = node
    if isinstance(node, yaml.MappingNode):
        result: dict[str, object] = {}
        for key_node, value_node in node.value:
            key = str(key_node.value)
            result[key] = _build_document(value_node, path + (key,), nodes)
        return result
    if isinstance(node, yaml.SequenceNode):
        return [_build_document(item, path + (index,), nodes) for index, item in enumerate(node.value)]
    return _scalar_value(node)


def yaml_document(text: str) -> tuple[object, dict[tuple, yaml.Node]]:
    """Parse ``text`` into JSON-compatible data plus a path -> node map.

    The map records the root (``()``) and every mapping value / sequence item,
    so schema errors can be mapped back to a line and column. Empty or
    whitespace-only text yields ``(None, {})``.
    """
    if not text or not text.strip():
        return None, {}
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if root is None:
        return None, {}
    nodes: dict[tuple, yaml.Node] = {}
    return _build_document(root, (), nodes), nodes


def document_keys(text: str) -> list[tuple[str, str]]:
    """Return ``(key, dotted_path)`` for every mapping key at any depth.

    Order-preserving and deduped; a YAML parse error yields ``[]``.
    """
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return []
    if root is None:
        return []
    result: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def walk(node: yaml.Node, path: tuple) -> None:
        if isinstance(node, yaml.MappingNode):
            for key_node, value_node in node.value:
                key = str(key_node.value)
                key_path = path + (key,)
                item = (key, ".".join(str(part) for part in key_path))
                if item not in seen:
                    seen.add(item)
                    result.append(item)
                walk(value_node, key_path)
        elif isinstance(node, yaml.SequenceNode):
            for index, item in enumerate(node.value):
                walk(item, path + (str(index),))

    walk(root, ())
    return result


def _node_for_path(nodes: dict[tuple, yaml.Node], path: tuple) -> yaml.Node | None:
    """Return the node at ``path``, walking up to the nearest recorded ancestor."""
    current = path
    while True:
        if current in nodes:
            return nodes[current]
        if not current:
            return nodes.get(())
        current = current[:-1]


def validate_yaml(
    text: str, schema: dict | None, *, allow_extra: bool = True
) -> tuple[list[dict], str | None]:
    """Validate YAML ``text`` against ``schema`` with line-accurate annotations.

    Returns ``(annotations, message)`` where each annotation is shaped for the
    editor gutter (``{"row", "column", "text", "type"}``). Empty text is not an
    error; invalid text never raises.
    """
    if not text or not text.strip():
        return [], None
    try:
        data, nodes = yaml_document(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        row = mark.line if mark is not None else 0
        column = mark.column if mark is not None else 0
        problem = getattr(exc, "problem", None) or str(exc)
        annotation = {"row": row, "column": column, "text": problem[:200], "type": "error"}
        return [annotation], f"YAML line {row + 1}: {problem}"
    if schema is None:
        return [], None
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(data))
    except jsonschema.exceptions.SchemaError as exc:
        return [], f"Invalid schema: {exc.message}"
    annotations: list[dict] = []
    message: str | None = None
    for error in errors:
        if allow_extra and error.validator in ("additionalProperties", "unevaluatedProperties"):
            continue
        node = _node_for_path(nodes, tuple(error.absolute_path))
        if node is None:
            row, column = 0, 0
        else:
            row, column = node.start_mark.line, node.start_mark.column
        annotations.append({"row": row, "column": column, "text": error.message[:200], "type": "error"})
        if message is None:
            message = f"YAML line {row + 1}: {error.message}"
    return annotations, message


def validate_json(
    text: str, schema: dict | None, *, allow_extra: bool = True
) -> tuple[list[dict], str | None]:
    """Validate JSON ``text`` against ``schema`` with line-accurate annotations.

    ``json.loads`` is authoritative for syntax; schema errors are mapped back to
    a line/column by composing the same text with ``yaml.compose`` (JSON is a
    YAML subset) and reusing the node marks from :func:`yaml_document`. Empty
    text is not an error; invalid text never raises.
    """
    if not text or not text.strip():
        return [], None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        annotation = {
            "row": exc.lineno - 1,
            "column": exc.colno - 1,
            "text": exc.msg[:200],
            "type": "error",
        }
        return [annotation], f"JSON line {exc.lineno}: {exc.msg}"
    if schema is None:
        return [], None
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(data))
    except jsonschema.exceptions.SchemaError as exc:
        return [], f"Invalid schema: {exc.message}"
    try:
        _data, nodes = yaml_document(text)
    except yaml.YAMLError:
        nodes = {}
    annotations: list[dict] = []
    message: str | None = None
    for error in errors:
        if allow_extra and error.validator in ("additionalProperties", "unevaluatedProperties"):
            continue
        node = _node_for_path(nodes, tuple(error.absolute_path))
        if node is None:
            row, column = 0, 0
        else:
            row, column = node.start_mark.line, node.start_mark.column
        annotations.append({"row": row, "column": column, "text": error.message[:200], "type": "error"})
        if message is None:
            message = f"JSON line {row + 1}: {error.message}"
    return annotations, message


# --- Schema-compiled completions and snippet skeletons -----------------------

_SNIPPET_PLACEHOLDERS: dict[str, str] = {
    "object": "{}",
    "array": "[]",
    "string": '""',
    "integer": "0",
    "number": "0",
    "boolean": "false",
    "null": "null",
}


def normalize_completions(items) -> list[dict]:
    """Normalize a completion catalog to Ace's ``{caption, value, meta, score}``.

    Accepts dicts or bare strings; a bare string becomes a caption/value pair.
    Items without a non-empty caption are skipped, and ``None`` or empty input
    yields ``[]`` instead of raising.
    """
    if not items:
        return []
    result: list[dict] = []
    for item in items:
        if isinstance(item, str):
            caption = item
            value = item
            meta = ""
            score = 0
        elif isinstance(item, dict):
            caption = item.get("caption")
            value = item.get("value")
            if not isinstance(value, str):
                value = caption
            meta = item.get("meta")
            if not isinstance(meta, str):
                meta = ""
            score = item.get("score")
            if not isinstance(score, int):
                score = 0
        else:
            continue
        if not isinstance(caption, str) or not caption:
            continue
        result.append({"caption": caption, "value": value, "meta": meta, "score": score})
    return result


def merge_completions(*groups) -> list[dict]:
    """Concatenate normalized completion groups, deduping by caption.

    The first occurrence wins, so callers pass the highest-priority group (the
    schema) first.
    """
    merged: list[dict] = []
    seen: set[str] = set()
    for group in groups:
        for item in normalize_completions(group):
            if item["caption"] in seen:
                continue
            seen.add(item["caption"])
            merged.append(item)
    return merged


def _schema_property_meta(prop: dict) -> str:
    """Return the property's short JSON type label for the completion popup.

    The full description is too wide for the Ace popup meta column and clips
    the caption, so it stays in the syntax help instead; the popup shows only
    the compact value type (``int``, ``float``, ``str``, ...).
    """
    prop_type = prop.get("type")
    if isinstance(prop_type, str) and prop_type:
        return _JSON_TYPE_LABELS.get(prop_type, "value")
    return "value"


def schema_to_completions(
    schema: dict | None,
    *,
    existing_keys=(),
    document_keys=(),
    schema_meta_prefix: str = "",
    language: str = "yaml",
) -> list[dict]:
    """Compile a JSON schema plus live/document keys into Ace completions.

    Schema-derived items (properties, then enum values) win over existing and
    document keys on a caption collision. ``schema_meta_prefix`` labels the
    schema-derived items so their origin is visible in the completion popup.
    ``language="json"`` quotes the key completions; YAML leaves them bare.
    """
    prefix = f"{schema_meta_prefix} " if schema_meta_prefix else ""

    def key_value(key: str) -> str:
        return f'"{key}": ' if language == "json" else f"{key}: "

    def enum_value(option) -> str:
        if language == "json" and isinstance(option, str):
            return f'"{option}"'
        return str(option)

    property_items: list[dict] = []
    enum_items: list[dict] = []
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if isinstance(properties, dict):
        for key, prop in properties.items():
            if not isinstance(key, str) or not key:
                continue
            prop = prop if isinstance(prop, dict) else {}
            property_items.append(
                {
                    "caption": key,
                    "value": key_value(key),
                    "meta": prefix + _schema_property_meta(prop),
                    "score": 1000,
                }
            )
            enum = prop.get("enum")
            if isinstance(enum, list):
                for option in enum:
                    enum_items.append(
                        {
                            "caption": str(option),
                            "value": enum_value(option),
                            "meta": prefix + "enum",
                            "score": 900,
                        }
                    )
    existing_items = [
        {"caption": key, "value": key_value(key), "meta": "existing", "score": 800}
        for key in existing_keys or ()
        if isinstance(key, str) and key
    ]
    document_items: list[dict] = []
    for entry in document_keys or ():
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            continue
        key, path = entry
        if not isinstance(key, str) or not key:
            continue
        document_items.append(
            {"caption": key, "value": key_value(key), "meta": f"existing ({path})", "score": 800}
        )
    return merge_completions(property_items, enum_items, existing_items, document_items)


def schema_to_snippet(schema: dict | None, name: str, *, language: str = "yaml") -> list[dict]:
    """Build a one-item snippet skeleton with a line per required key.

    The placeholder follows the property's JSON type; unknown or missing types
    fall back to an empty string. ``language="json"`` quotes the keys.
    """
    required = schema.get("required") if isinstance(schema, dict) else None
    properties = schema.get("properties") if isinstance(schema, dict) else None
    properties = properties if isinstance(properties, dict) else {}
    lines: list[str] = []
    if isinstance(required, list):
        for key in required:
            if not isinstance(key, str) or not key:
                continue
            prop = properties.get(key)
            prop = prop if isinstance(prop, dict) else {}
            prop_type = prop.get("type")
            placeholder = _SNIPPET_PLACEHOLDERS.get(prop_type, '""') if isinstance(prop_type, str) else '""'
            if language == "json":
                lines.append(f'"{key}": {placeholder}')
            else:
                lines.append(f"{key}: {placeholder}")
    return [{"name": name, "code": "\n".join(lines)}]


# --- Streamlit rendering ------------------------------------------------------

_SYNTAX_HELP: dict[str, str] = {
    "json": "",
    "yaml": (
        "- Mappings: `key: value`\n"
        "- Sequences: `- item`\n"
        "- Indentation defines nesting (2 spaces, never tabs)\n"
        "- Comments: `# comment`"
    ),
}


_JSON_TYPE_LABELS: dict[str, str] = {
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "string": "str",
    "array": "list",
    "object": "dict",
}


def render_syntax_help(language: str, schema: dict | None = None) -> None:
    """Render a collapsible per-language cheat-sheet under the editor.

    When ``schema`` carries ``properties``, a ``Known keys`` section lists each
    key with its readable JSON type and, when present, its description, so the
    field's accepted keys and value types are visible without opening the
    completion popup.
    """
    import streamlit as st

    with st.expander(f"Syntax help: {language.upper()}", icon=":material/help:"):
        st.markdown(_SYNTAX_HELP.get(language, ""))
        properties = schema.get("properties") if isinstance(schema, dict) else None
        if isinstance(properties, dict):
            bullets: list[str] = []
            for key, prop in properties.items():
                if not isinstance(key, str) or not key:
                    continue
                prop = prop if isinstance(prop, dict) else {}
                prop_type = prop.get("type")
                type_label = _JSON_TYPE_LABELS.get(prop_type, "value") if isinstance(prop_type, str) else "value"
                bullet = f"- `{key}` — {type_label}"
                description = prop.get("description")
                if isinstance(description, str) and description:
                    bullet += f" — {description}"
                bullets.append(bullet)
            if bullets:
                st.markdown("\n".join(["**Known keys**", *bullets]))
        st.markdown("Start typing to see completions; snippets are available.")


def render_code_field(
    language: str,
    value,
    *,
    key: str,
    label: str = "",
    help: str | None = None,
    schema: dict | None = None,
    completions=None,
    height: list = [8, 20],
    allow_extra: bool = True,
) -> str:
    """Render a JSON/YAML code editor and return the text to save.

    ``value`` is the text to edit (callers serialize dict/list values). The
    current text lives in ``st.session_state[key]`` so a form rerun keeps the
    user's edits. The current text is validated before rendering, so an invalid
    document is diagnosed on the first run. The component returns a default
    ``{"type": "", "id": "", "text": ""}`` before the frontend has sent
    anything: a response without a real event (non-dict, or empty ``type`` or
    ``id``) is "no change" and never overwrites the state. Only a real event
    updates the text; ``""`` from a real event is a deliberate clear. Exactly
    one error is shown per render: the current-text error on a no-change run,
    the new-text error on a real event. The syntax help renders on every run.
    When the component cannot be imported or raises, a plain ``st.text_area``
    keeps the field usable.
    """
    import streamlit as st

    current = st.session_state.get(key, "" if value is None else str(value))
    if language == "yaml":
        annotations, message = validate_yaml(current, schema, allow_extra=allow_extra)
    elif language == "json":
        annotations, message = validate_json(current, schema, allow_extra=allow_extra)
    else:
        annotations, message = [], None
    merged = merge_completions(
        schema_to_completions(schema, document_keys=document_keys(current), language=language),
        STATIC_COMPLETIONS[language],
        normalize_completions(completions),
    )

    def fallback() -> str:
        text = st.text_area(label or key, value=current, height=150, key=key, help=help)
        st.caption("Plain text editor: the code editor component is unavailable.")
        return text

    try:
        from code_editor import code_editor
    except Exception as exc:
        logging.getLogger(__name__).warning("code editor unavailable: %s", exc)
        return fallback()

    # The editor has no label of its own: render it above the widget. The
    # fallback text_area keeps its native label, so this must stay on the
    # editor path only (never render the label twice).
    if label:
        st.markdown(f"**{label}**")
    if help:
        st.caption(help)
    try:
        response = code_editor(
            code=current,
            lang=language,
            theme="default",
            key=f"{key}::editor",
            height=height,
            shortcuts="vscode",
            response_mode=["blur", "debounce"],
            allow_reset=True,
            options={"showLineNumbers": True, "wrap": True},
            props={"annotations": annotations},
            snippets=[SNIPPETS[language], ""],
            completions=merged,
        )
    except Exception as exc:
        logging.getLogger(__name__).warning("code editor unavailable: %s", exc)
        return fallback()
    no_change = (
        not isinstance(response, dict)
        or not response.get("type")
        or not response.get("id")
    )
    text = response.get("text") if isinstance(response, dict) else None
    if no_change or not isinstance(text, str):
        if message:
            st.error(message)
        render_syntax_help(language, schema=schema)
        return current
    if language == "yaml":
        annotations, message = validate_yaml(text, schema, allow_extra=allow_extra)
    elif language == "json":
        annotations, message = validate_json(text, schema, allow_extra=allow_extra)
    else:
        annotations, message = [], None
    st.session_state[f"{key}::annotations"] = annotations
    if message:
        st.error(message)
    st.session_state[key] = text
    render_syntax_help(language, schema=schema)
    return text


def render_multiselect_field(
    value,
    *,
    key: str,
    label: str,
    help: str | None = None,
    options=(),
    key_map=None,
) -> dict:
    """Render a declared option catalog as a multiselect and return ``{key: option}``.

    ``value`` is the saved ``{key: option}`` mapping. The options are the
    declared catalog plus every option already saved, so an unknown current
    value is never silently dropped. The multiselect key is the field path, so
    the widget state survives form reruns. ``key_map`` maps each option to the
    key it is stored under (an option missing from the map maps to itself).
    When two selected options map to the same key, the last one wins and a
    warning says so.
    """
    import streamlit as st

    current = value or {}
    options = sorted(set(options) | set(current.values()))
    selected = [option for option in current.values() if option in options]
    chosen = st.multiselect(label, options=options, default=selected, key=key, help=help)
    result = {}
    for option in chosen:
        mapped = (key_map or {}).get(option, option)
        if mapped in result:
            st.warning(f"One value per key: keeping {option} for '{mapped}'")
        result[mapped] = option
    return result


def render_lines_field(
    value,
    *,
    key: str,
    label: str,
    help: str | None = None,
) -> list[str]:
    """Render a list of strings as a text area, one entry per line.

    ``value`` is the saved list: it is joined with newlines for the widget. The
    returned list strips each line, drops blank lines, and preserves order. The
    text area key is the field path, so the widget state survives form reruns.
    """
    import streamlit as st

    current = "\n".join(value or []) if isinstance(value, (list, tuple)) else str(value or "")
    text = st.text_area(label, value=current, height=150, key=key, help=help)
    return [line.strip() for line in text.splitlines() if line.strip()]
