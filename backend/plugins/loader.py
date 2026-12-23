"""
Auto-discovers and imports every plugin in backend/plugins/ so their
@tool-decorated functions register themselves into the shared registry.

A plugin can be either:
    - plugins/<name>/__init__.py   (a folder per plugin - the standard shape)
    - plugins/<name>.py             (a flat module - also supported)

Adding a plugin = adding a folder (or file) here. Nothing else to wire up.

PLUGIN METADATA / GUIDES
-------------------------
Two optional files per plugin folder, both read from disk (never imported,
so they carry no code-execution risk and don't affect tool registration):

    plugin.json   - {"name": ..., "description": ...} (may have more keys,
                     only these two are used here). Powers the one-line
                     catalog entry for this plugin.
    GUIDE.md       - Free-form usage instructions for the model: exact
                     argument conventions, gotchas, examples, ordering
                     requirements between this plugin's tools, etc.

Neither the system prompt in Scarlett.py nor this loader hard-codes
anything about a specific plugin's usage. Instead:
    - get_plugin_catalog() builds a short "installed plugins" summary,
      sent once at session start, so the model always knows what exists.
    - a generic `read_plugin_guide` tool (registered below, only if at
      least one plugin ships a GUIDE.md) lets the model pull in a
      specific plugin's full guide on demand - lazily, only when it's
      about to use that plugin and isn't already sure how.

This means adding/removing a plugin, or expanding its instructions, never
touches Scarlett.py's system prompt again.
"""

import importlib
import json
import pkgutil
import sys
from pathlib import Path

from .base import registry, ui_registry

_LOADED = False


def _plugin_dirs(package) -> dict:
    """plugin id -> folder. Earlier entries of __path__ (user plugins) win."""
    found = {}
    for base in package.__path__:
        for _, module_name, _is_pkg in pkgutil.iter_modules([base]):
            if module_name not in ("base", "loader", "__init__"):
                found.setdefault(module_name, Path(base) / module_name)
    return found


def load_plugins(package_name: str = "plugins"):
    global _LOADED

    package = importlib.import_module(package_name)

    plugin_dirs = {}
    for module_name, plugin_dir in _plugin_dirs(package).items():
        # One broken plugin must not stop Scarlett. Drop whatever it managed
        # to register before failing.
        before = set(registry._tools), set(ui_registry.all())
        try:
            importlib.import_module(f"{package_name}.{module_name}")
        except Exception as exc:
            for name in set(registry._tools) - before[0]:
                del registry._tools[name]
            for name in set(ui_registry.all()) - before[1]:
                del ui_registry.all()[name]
            print(f"[plugins] Could not load '{module_name}', skipped: {type(exc).__name__}: {exc}")
            continue
        plugin_dirs[module_name] = plugin_dir

    if not _LOADED:
        _register_guide_tool(plugin_dirs)
        _LOADED = True

    return registry


def _read_plugin_meta(plugin_dir: Path) -> dict:
    """Best-effort read of plugin.json. Missing/invalid file -> {}."""
    meta_path = plugin_dir / "plugin.json"
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[plugins] Failed to parse {meta_path}: {e}")
        return {}


def get_plugin_catalog(package_name: str = "plugins") -> str:
    """
    One line per installed plugin (id, display name, one-line description,
    and whether a full GUIDE.md is available). Meant to be sent to the
    model once at session start via notify_model - cheap enough to always
    include, unlike each plugin's full GUIDE.md.
    """
    package = importlib.import_module(package_name)

    lines = []
    for module_name, plugin_dir in sorted(_plugin_dirs(package).items()):
        if f"{package_name}.{module_name}" not in sys.modules:
            continue  # failed to load
        meta = _read_plugin_meta(plugin_dir)
        display_name = meta.get("name", module_name)
        description = meta.get("description", "").strip()
        has_guide = (plugin_dir / "GUIDE.md").exists()

        line = f"- {module_name} ({display_name})"
        if description:
            line += f": {description}"
        if has_guide:
            line += f' — call read_plugin_guide("{module_name}") for full usage details'
        lines.append(line)

    return "\n".join(lines)


def _register_guide_tool(plugin_dirs: dict):
    """
    Registers one generic tool, read_plugin_guide, that lazily returns a
    plugin's GUIDE.md on request. Only registered at all if at least one
    plugin actually ships a guide, and its enum only lists plugins that do
    - so the model can't call it with an id that has nothing to return.
    """
    guide_ids = sorted(
        pid for pid, folder in plugin_dirs.items() if (folder / "GUIDE.md").exists()
    )
    if not guide_ids:
        return

    from .base import tool

    @tool(
        name="read_plugin_guide",
        description=(
            "Reads the full usage guide for one installed plugin: exact argument "
            "conventions, ordering requirements between its tools, gotchas, and examples. "
            "You're only given a one-line description of each plugin at session start - call "
            "this the first time in a session you're about to use a plugin's tools and aren't "
            "already confident how they work. No need to call it again for a plugin you've "
            "already read the guide for this session."
        ),
        parameters={
            "type": "OBJECT",
            "properties": {
                "plugin_id": {
                    "type": "STRING",
                    "description": "The plugin id to read the guide for (matches the id shown in the plugin catalog).",
                    "enum": guide_ids,
                }
            },
            "required": ["plugin_id"],
        },
    )
    async def read_plugin_guide(ctx, fc):
        plugin_id = fc.args["plugin_id"]
        if plugin_id not in guide_ids:
            return f"No GUIDE.md found for plugin '{plugin_id}'."
        return (plugin_dirs[plugin_id] / "GUIDE.md").read_text(encoding="utf-8")
