"""Contract tests for ``app.plugins_ui.manifest``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.plugins_ui.manifest import (
    MAX_ADMIN_MODULE_BYTES,
    MAX_MANIFEST_BYTES,
    PluginUiError,
    load_manifest,
)


def _component(manifest: dict[str, Any], component_id: str) -> dict[str, Any]:
    return next(
        component
        for component in manifest["components"]
        if component["id"] == component_id
    )


def test_load_manifest_accepts_canonical_example(plugin_root: Path) -> None:
    manifest = load_manifest(plugin_root)

    assert manifest.plugin_id == "cat_batch"
    assert manifest.schema_version == 1
    assert sorted(component.destination for component in manifest.components) == [
        "admin_agent",
        "admin_system",
    ]


def test_load_manifest_accepts_core_examples_file(
    tmp_path: Path, core_example_path: Path
) -> None:
    data = json.loads(core_example_path.read_text(encoding="utf-8"))
    plugin_dir = tmp_path / data["plugin_id"]
    plugin_dir.mkdir()
    (plugin_dir / "ui.json").write_bytes(core_example_path.read_bytes())
    for component in data["components"]:  # the modules the example declares
        path = plugin_dir / component["module"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def render(ctx):\n    return None\n", encoding="utf-8")

    manifest = load_manifest(plugin_dir)

    assert manifest.plugin_id == data["plugin_id"]
    assert [c.id for c in manifest.components] == [c["id"] for c in data["components"]]


def test_load_manifest_rejects_traversal_module(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    _component(canonical_manifest, "batch-update")["module"] = "../../etc/passwd"
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="must not contain"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_absolute_module(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    _component(canonical_manifest, "batch-update")["module"] = "/etc/passwd"
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="must be relative"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_plugin_id_mismatch(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    make_plugin(tmp_path, name="other_name", manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="does not match the directory name"):
        load_manifest(tmp_path / "other_name")


def test_load_manifest_rejects_unknown_top_level_key(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    canonical_manifest["unexpected"] = 1
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="unexpected"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_unknown_component_key(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    _component(canonical_manifest, "batch-update")["unexpected"] = 1
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="unexpected"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_ignores_the_components_of_other_hosts(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    """A manifest shared with another host keeps its ADMIN pages: the other host's components are skipped unchecked."""
    canonical_manifest["components"] += [
        {"id": "teacher-panel", "destination": "instructor", "module": "web/dist/panel.js", "slot": "instructor.tab",
         "launch": {"label": "Open"}, "rita": {"read": ["lti.context"]}},
        {"id": "batch-update", "destination": "widget", "anything": {"nested": True}},  # same id, another host
    ]
    make_plugin(tmp_path, manifest=canonical_manifest)

    manifest = load_manifest(tmp_path / "cat_batch")

    assert [(c.id, c.destination) for c in manifest.components] == [
        ("batch-update", "admin_system"), ("agent-tools", "admin_agent"),
    ]


@pytest.mark.parametrize("component", [
    {"id": "no-destination", "title": "T", "module": "admin/pages/batch_update.py"},
    {"id": "not-a-string", "destination": 42},
    "not an object",
])
def test_load_manifest_rejects_a_component_whose_host_is_unknown(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any], component: Any
) -> None:
    canonical_manifest["components"].append(component)
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_admin_with_js_module(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    _component(canonical_manifest, "batch-update")["module"] = "admin/pages/batch_update.js"
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match=r"\.py file"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_oversized_manifest(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    plugin_dir = make_plugin(tmp_path, manifest=canonical_manifest)
    payload = json.dumps(canonical_manifest, ensure_ascii=False)
    (plugin_dir / "ui.json").write_text(
        payload + " " * (MAX_MANIFEST_BYTES + 1), encoding="utf-8"
    )

    with pytest.raises(PluginUiError, match="limit is"):
        load_manifest(plugin_dir)


def test_load_manifest_rejects_oversized_admin_module(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    plugin_dir = make_plugin(tmp_path, manifest=canonical_manifest)
    (plugin_dir / "admin/pages/batch_update.py").write_text(
        "#" * (MAX_ADMIN_MODULE_BYTES + 1), encoding="utf-8"
    )

    with pytest.raises(PluginUiError, match="admin module is"):
        load_manifest(plugin_dir)


def test_load_manifest_rejects_missing_admin_module(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    make_plugin(tmp_path, manifest=canonical_manifest, admin_modules=())

    with pytest.raises(PluginUiError, match="admin module not found"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_duplicate_component_ids(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    canonical_manifest["components"][1]["id"] = "batch-update"
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="duplicate component id"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_too_many_components(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    template = canonical_manifest["components"][0]
    canonical_manifest["components"] = [
        {**template, "id": f"page-{index}"} for index in range(21)
    ]
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="at most 20"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_admin_without_permission(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    del _component(canonical_manifest, "batch-update")["permission"]
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="permission"):
        load_manifest(tmp_path / "cat_batch")


@pytest.mark.parametrize("key, value", [
    ("slot", "instructor.tab"),
    ("cat_endpoints", []),
    ("launch", {"label": "Open", "icon": "🧪", "mode": "panel"}),
    ("rita", {"read": ["lti.context"]}),
])
def test_load_manifest_rejects_keys_of_other_hosts_on_an_admin_component(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any], key: str, value: Any
) -> None:
    """An ADMIN component is validated strictly: a key the ADMIN contract does not define is rejected."""
    _component(canonical_manifest, "batch-update")[key] = value
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match=key):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_missing_ui_json(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "cat_batch"
    plugin_dir.mkdir()

    with pytest.raises(PluginUiError, match="ui.json not found"):
        load_manifest(plugin_dir)


def test_load_manifest_rejects_invalid_json(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "cat_batch"
    plugin_dir.mkdir()
    (plugin_dir / "ui.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(PluginUiError, match="not valid UTF-8 JSON"):
        load_manifest(plugin_dir)


def test_load_manifest_rejects_wrong_schema(
    tmp_path: Path, make_plugin, canonical_manifest: dict[str, Any]
) -> None:
    canonical_manifest["schema"] = 2
    make_plugin(tmp_path, manifest=canonical_manifest)

    with pytest.raises(PluginUiError, match="schema"):
        load_manifest(tmp_path / "cat_batch")


def test_load_manifest_rejects_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(PluginUiError, match="plugin directory not found"):
        load_manifest(tmp_path / "missing")
