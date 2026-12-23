"""
Installs a .splugin package into this project.

Two-step API, deliberately:

    info = inspect_plugin("chess-1.0.0.splugin")
    # -> show info["manifest"], info["python_dependencies"],
    #    info["npm_dependencies"], info["permissions"] to the user
    install_plugin("chess-1.0.0.splugin", confirmed=True)

install_plugin() refuses to run unless confirmed=True, on purpose - a
plugin's dependency list can run arbitrary code at install time (that's how
pip/npm packages work), so nothing should install silently without a human
having seen what's about to happen.

Usage from the command line:
    python backend/plugin_tools/importer.py chess-1.0.0.splugin
    python backend/plugin_tools/importer.py chess-1.0.0.splugin --overwrite --no-deps
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
import platform

try:
    from .registry_sync import add_plugin_entry, remove_plugin_entry, regenerate_registry, load_manifest, save_manifest
except ImportError:
    # Running as a standalone script (python backend/plugin_tools/importer.py)
    # rather than as part of a package - fall back to a path-based import.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from registry_sync import add_plugin_entry, remove_plugin_entry, regenerate_registry, load_manifest, save_manifest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PLUGINS_DIR = REPO_ROOT / "backend" / "plugins"
COMPONENTS_DIR = REPO_ROOT / "src" / "components"

REQUIRED_MANIFEST_FIELDS = ("id", "name", "version")

# Same rules as scarlett-plugins/scripts/build.py. They must be enforced here
# too: a .splugin can come from anywhere, not only from that repository.
ID_RE = re.compile(r"[a-z][a-z0-9_]{1,39}")
IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
FRONTEND_FILE_RE = re.compile(r"[A-Za-z0-9_-]+\.jsx")
PYTHON_DEP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,_-]+\])?([<>=!~]=?[0-9][0-9A-Za-z.*]*,?)*")
NPM_NAME_RE = re.compile(r"(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*")
NPM_VERSION_RE = re.compile(r"[\^~]?\d+(\.\d+){0,2}")
RESERVED_IDS = {"base", "loader"}  # core modules inside backend/plugins/
# Plugins that ship with Scarlett. Replacing one is allowed, but the user is told.
BUILTIN_IDS = {
    "apps", "cad", "calendar", "chess", "cmd", "code_viewer", "email", "files", "keyboard",
    "memory", "misc", "music", "printer", "project", "routines", "screenshot", "search",
    "smarthome", "system", "telegram_files", "timer", "weather", "web",
}


class PluginImportError(Exception):
    pass


# --------------------------------------------------------------------------
# Extraction / validation
# --------------------------------------------------------------------------

def _extract_to_temp(splugin_path: Path) -> Path:
    tmp_dir = Path(tempfile.mkdtemp(prefix="splugin_"))
    try:
        with zipfile.ZipFile(splugin_path, "r") as zf:
            zf.extractall(tmp_dir)
    except zipfile.BadZipFile:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise PluginImportError(f"'{splugin_path}' is not a valid .splugin file (corrupt, or not a zip).")
    return tmp_dir


def _load_manifest(extracted_dir: Path) -> dict:
    manifest_path = extracted_dir / "plugin.json"
    if not manifest_path.exists():
        raise PluginImportError("Plugin package is missing plugin.json - cannot install.")

    with open(manifest_path, "r", encoding="utf-8") as f:
        try:
            manifest = json.load(f)
        except json.JSONDecodeError as e:
            raise PluginImportError(f"plugin.json is not valid JSON: {e}")

    missing = [field for field in REQUIRED_MANIFEST_FIELDS if not manifest.get(field)]
    if missing:
        raise PluginImportError(f"plugin.json is missing required field(s): {', '.join(missing)}")

    _check_id(manifest["id"])

    for entry in manifest.get("frontend", []):
        if not (
            isinstance(entry, dict)
            and _matches(FRONTEND_FILE_RE, entry.get("file"))
            and _matches(IDENTIFIER_RE, entry.get("ui_id"))
            and _matches(IDENTIFIER_RE, entry.get("component"))
        ):
            raise PluginImportError(f"Invalid 'frontend' entry in plugin.json: {entry!r}")

    for dep in manifest.get("python_dependencies", []):
        if not _matches(PYTHON_DEP_RE, dep):
            raise PluginImportError(f"Unsafe Python dependency: {dep!r}")

    for name, version in manifest.get("npm_dependencies", {}).items():
        if not (_matches(NPM_NAME_RE, name) and _matches(NPM_VERSION_RE, version)):
            raise PluginImportError(f"Unsafe npm dependency: {name!r}@{version!r}")

    return manifest


def _matches(pattern, value) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _check_id(plugin_id):
    if not _matches(ID_RE, plugin_id) or plugin_id in RESERVED_IDS:
        raise PluginImportError(f"Invalid plugin id: {plugin_id!r}")


def _installed_frontend(plugin_dir: Path) -> list[dict]:
    """Frontend entries of the version already on disk (empty if none).
    Entries with unsafe names are ignored so we never delete outside
    src/components/."""
    try:
        with open(plugin_dir / "plugin.json", "r", encoding="utf-8") as f:
            entries = json.load(f).get("frontend", [])
    except (OSError, ValueError):
        return []
    return [
        e for e in entries
        if _matches(FRONTEND_FILE_RE, e.get("file")) and _matches(IDENTIFIER_RE, e.get("ui_id"))
    ]


def _check_package(tmp_dir: Path, manifest: dict, old_frontend: list[dict]):
    """Everything that can be rejected before anything is touched."""
    if not (tmp_dir / "__init__.py").is_file():
        raise PluginImportError("Plugin package is missing __init__.py.")

    own_files = {e["file"] for e in old_frontend}
    own_ids = {e["ui_id"] for e in old_frontend}
    other_ids = {e["id"] for e in load_manifest()} - own_ids

    for entry in manifest.get("frontend", []):
        if not (tmp_dir / "frontend" / entry["file"]).is_file():
            raise PluginImportError(
                f"plugin.json lists frontend file '{entry['file']}' but it isn't inside the package."
            )
        if entry["file"] not in own_files and (COMPONENTS_DIR / entry["file"]).exists():
            raise PluginImportError(f"'{entry['file']}' already exists and belongs to something else.")
        if entry["ui_id"] in other_ids:
            raise PluginImportError(f"ui_id '{entry['ui_id']}' is already used by another plugin.")


def _read_meta(plugin_dir: Path) -> dict:
    try:
        with open(plugin_dir / "plugin.json", "r", encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def _describe_installed(plugin_id: str):
    """What currently owns this id, or None if it is free."""
    plugin_dir = PLUGINS_DIR / plugin_id
    if not plugin_dir.exists():
        return None
    meta = _read_meta(plugin_dir)
    return {
        "name": meta.get("name", plugin_id),
        "version": meta.get("version", "?"),
        "builtin": plugin_id in BUILTIN_IDS,
    }


def _same_name_ids(plugin_id: str, name) -> list[str]:
    """Other installed plugins that show the same display name."""
    wanted = str(name).strip().casefold()
    return sorted(
        d.name for d in PLUGINS_DIR.iterdir()
        if d.is_dir() and d.name != plugin_id
        and str(_read_meta(d).get("name", "")).strip().casefold() == wanted
    )


# --------------------------------------------------------------------------
# Step 1: inspect (read-only, safe to call anytime)
# --------------------------------------------------------------------------

def inspect_plugin(splugin_path) -> dict:
    """Extracts and validates a .splugin WITHOUT installing anything.
    Returns everything a confirmation UI needs to show the user."""
    splugin_path = Path(splugin_path)
    if not splugin_path.exists():
        raise PluginImportError(f"File not found: {splugin_path}")

    tmp_dir = _extract_to_temp(splugin_path)
    try:
        manifest = _load_manifest(tmp_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return {
        "manifest": manifest,
        "already_installed": (PLUGINS_DIR / manifest["id"]).exists(),
        "installed": _describe_installed(manifest["id"]),
        "name_conflicts": _same_name_ids(manifest["id"], manifest["name"]),
        "python_dependencies": manifest.get("python_dependencies", []),
        "npm_dependencies": manifest.get("npm_dependencies", {}),
        "permissions": manifest.get("permissions", []),
    }


# --------------------------------------------------------------------------
# Step 2: install (requires explicit confirmation)
# --------------------------------------------------------------------------

def _build_staging(tmp_dir: Path, staging: Path, old_dir: Path):
    """Assembles the complete new plugin folder away from backend/plugins/."""
    shutil.copytree(tmp_dir, staging, dirs_exist_ok=True)

    # Keep the user's data (credentials.json, token.json, ...) across upgrades.
    # Old code is deliberately not carried over.
    if old_dir.is_dir():
        for item in old_dir.rglob("*"):
            rel = item.relative_to(old_dir)
            if not item.is_file() or "__pycache__" in rel.parts or item.suffix in {".py", ".pyc", ".jsx"}:
                continue
            if not (staging / rel).exists():
                (staging / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, staging / rel)


def _swap_in(plugin_id: str, staging: Path, manifest: dict, old_frontend: list[dict]):
    """Replaces the installed version with the staged one. If anything fails,
    the previous plugin folder, components and registry are restored."""
    dest_dir = PLUGINS_DIR / plugin_id
    new_frontend = manifest.get("frontend", [])
    touched = {e["file"] for e in old_frontend} | {e["file"] for e in new_frontend}

    backup_dir = Path(tempfile.mkdtemp(prefix=".plugin_backup_", dir=PLUGINS_DIR.parent))
    old_components = {
        name: (COMPONENTS_DIR / name).read_bytes() if (COMPONENTS_DIR / name).exists() else None
        for name in touched
    }
    old_entries = load_manifest()
    had_old = dest_dir.exists()

    try:
        if had_old:
            dest_dir.rename(backup_dir / plugin_id)
        staging.rename(dest_dir)

        if old_frontend or new_frontend:
            COMPONENTS_DIR.mkdir(parents=True, exist_ok=True)
            for entry in old_frontend:
                (COMPONENTS_DIR / entry["file"]).unlink(missing_ok=True)
                remove_plugin_entry(entry["ui_id"])
            for entry in new_frontend:
                shutil.copy2(dest_dir / "frontend" / entry["file"], COMPONENTS_DIR / entry["file"])
                add_plugin_entry(entry["ui_id"], entry["component"], entry["file"])
            regenerate_registry()
    except BaseException:
        print(f"[importer] Restoring the previous state of '{plugin_id}'...")
        if (backup_dir / plugin_id).exists():
            shutil.rmtree(dest_dir, ignore_errors=True)
            (backup_dir / plugin_id).rename(dest_dir)
        elif not had_old:
            shutil.rmtree(dest_dir, ignore_errors=True)
        for name, content in old_components.items():
            if content is None:
                (COMPONENTS_DIR / name).unlink(missing_ok=True)
            else:
                (COMPONENTS_DIR / name).write_bytes(content)
        if old_frontend or new_frontend:
            save_manifest(old_entries)
            regenerate_registry()
        raise
    finally:
        # Never delete the backup if it is the only remaining copy.
        if dest_dir.exists() or not had_old:
            shutil.rmtree(backup_dir, ignore_errors=True)


def _install_python_dependencies(deps: list[str]) -> bool:
    if not deps:
        return True
    print(f"[importer] Installing Python dependencies: {', '.join(deps)}")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--break-system-packages", *deps],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        print(f"[importer] pip install FAILED:\n{result.stderr}")
        return False
    return True


def _install_npm_dependencies(deps: dict) -> bool:
    if not deps:
        return True
    packages = [f"{name}@{version}" for name, version in deps.items()]
    print(f"[importer] Installing npm dependencies: {', '.join(packages)}")

    npm_path = shutil.which("npm.cmd") if platform.system() == "Windows" else shutil.which("npm")
    if not npm_path:
        npm_path = shutil.which("npm")  # fallback, just in case
    if not npm_path:
        print("[importer] npm install FAILED: 'npm' was not found on PATH. Is Node.js installed?")
        return False

    result = subprocess.run([npm_path, "install", *packages], cwd=REPO_ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"[importer] npm install FAILED:\n{result.stderr}")
        return False
    return True

def install_plugin(splugin_path, confirmed: bool = False, overwrite: bool = False, install_deps: bool = True) -> dict:
    if not confirmed:
        raise PluginImportError(
            "install_plugin() requires confirmed=True. Call inspect_plugin() first, show the user "
            "the dependencies and permissions it lists, and only proceed once they explicitly agree - "
            "installing dependencies means running code you haven't reviewed."
        )

    splugin_path = Path(splugin_path)
    tmp_dir = _extract_to_temp(splugin_path)
    staging = None

    try:
        manifest = _load_manifest(tmp_dir)
        plugin_id = manifest["id"]
        dest_dir = PLUGINS_DIR / plugin_id

        if dest_dir.exists() and not overwrite:
            raise PluginImportError(
                f"Plugin '{plugin_id}' is already installed. Pass overwrite=True to upgrade/reinstall."
            )

        old_frontend = _installed_frontend(dest_dir)
        _check_package(tmp_dir, manifest, old_frontend)

        # Dependencies first: if they fail, no project file has been replaced.
        if install_deps:
            deps_ok = _install_python_dependencies(manifest.get("python_dependencies", []))
            deps_ok = deps_ok and _install_npm_dependencies(manifest.get("npm_dependencies", {}))
            if not deps_ok:
                raise PluginImportError(
                    f"Dependency installation failed for '{plugin_id}' - plugin not installed. See log above."
                )

        # Same filesystem as PLUGINS_DIR (so rename works), but outside it so
        # the loader can never import a half-built folder.
        staging = Path(tempfile.mkdtemp(prefix=".plugin_staging_", dir=PLUGINS_DIR.parent))
        _build_staging(tmp_dir, staging, dest_dir)
        _swap_in(plugin_id, staging, manifest, old_frontend)

        print(
            f"[importer] Installed '{manifest['name']}' v{manifest['version']} ({plugin_id}).\n"
            f"[importer] Restart the backend (python backend/server.py) to load its tools.\n"
            f"[importer] Refresh the frontend if it doesn't pick up the new window automatically."
        )
        return {"plugin_id": plugin_id, "manifest": manifest}

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


def uninstall_plugin(plugin_id: str, remove_dependencies: bool = False) -> dict:
    """Completely removes a plugin as if it never existed:
    - backend/plugins/<id>/ folder (python code + its own frontend/ copy)
    - src/components/<file> for every frontend entry it registered
    - its entry in src/plugins.manifest.json (+ regenerates pluginRegistry.jsx)
    - optionally, its pip/npm dependencies (off by default - they may be
      shared with other plugins or the app itself, so this is opt-in and
      best-effort only)

    Only works on plugins that ship a plugin.json (i.e. ones installed via
    the Plugin Manager / listed by /api/plugins/list). Built-in, manifest-
    less plugins under backend/plugins/ are never touched by this path.
    """
    _check_id(plugin_id)
    dest_dir = PLUGINS_DIR / plugin_id
    manifest_path = dest_dir / "plugin.json"

    if not dest_dir.is_dir() or not manifest_path.exists():
        raise PluginImportError(f"'{plugin_id}' is not an installed manifest-based plugin.")

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    removed_deps = {"python": [], "npm": [], "failed": []}

    # 1) Frontend: delete the compiled component + drop its manifest entry
    for entry in _installed_frontend(dest_dir):
        (COMPONENTS_DIR / entry["file"]).unlink(missing_ok=True)
        remove_plugin_entry(entry["ui_id"])
    regenerate_registry()

    # 2) Optional: best-effort dependency removal
    if remove_dependencies:
        py_deps = manifest.get("python_dependencies", [])
        if py_deps:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "uninstall", "-y", *py_deps],
                capture_output=True, text=True,
            )
            if result.returncode == 0:
                removed_deps["python"] = py_deps
            else:
                removed_deps["failed"].append({"type": "python", "error": result.stderr})

        npm_deps = manifest.get("npm_dependencies", {})
        if npm_deps:
            npm_path = shutil.which("npm.cmd") if platform.system() == "Windows" else shutil.which("npm")
            if npm_path:
                result = subprocess.run(
                    [npm_path, "uninstall", *npm_deps.keys()],
                    cwd=REPO_ROOT, capture_output=True, text=True,
                )
                if result.returncode == 0:
                    removed_deps["npm"] = list(npm_deps.keys())
                else:
                    removed_deps["failed"].append({"type": "npm", "error": result.stderr})

    # 3) Backend: delete the plugin folder itself (code + its self-contained
    # frontend/ copy) - do this LAST so a failure above still leaves the
    # plugin.json around for a retry.
    shutil.rmtree(dest_dir)

    print(f"[importer] Uninstalled '{manifest['name']}' ({plugin_id}). Restart the backend to unload its tools.")
    return {"plugin_id": plugin_id, "manifest": manifest, "removed_dependencies": removed_deps}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Install a Scarlett .splugin package")
    parser.add_argument("splugin_path", help="Path to the .splugin file")
    parser.add_argument("--overwrite", action="store_true", help="Reinstall even if already installed")
    parser.add_argument("--no-deps", action="store_true", help="Skip pip/npm dependency installation")
    parser.add_argument("--yes", "-y", action="store_true", help="Skip the confirmation prompt (non-interactive)")
    args = parser.parse_args()

    try:
        info = inspect_plugin(args.splugin_path)
    except PluginImportError as e:
        print(f"[importer] ERROR: {e}")
        raise SystemExit(1)

    m = info["manifest"]
    print(f"\nAbout to install: {m['name']} v{m['version']} ({m['id']})")
    print(f"  Description: {m.get('description', '(none)')}")
    print(f"  Already installed: {info['already_installed']}")
    print(f"  Python dependencies: {info['python_dependencies'] or '(none)'}")
    print(f"  npm dependencies: {info['npm_dependencies'] or '(none)'}")
    print(f"  Permissions requested: {info['permissions'] or '(none)'}\n")

    if info["name_conflicts"]:
        print(f"  WARNING: same name as: {', '.join(info['name_conflicts'])}")

    overwrite = args.overwrite
    old = info["installed"]
    if old and not overwrite:
        if args.yes:
            print(f"[importer] ERROR: id '{m['id']}' is taken. Add --overwrite to replace it.")
            raise SystemExit(1)
        kind = "built-in plugin" if old["builtin"] else "installed plugin"
        answer = input(f"Override the {kind} '{old['name']}' v{old['version']}? [y/N] ").strip().lower()
        if answer != "y":
            print("[importer] Cancelled. Nothing was changed.")
            raise SystemExit(0)
        overwrite = True
    elif not args.yes:
        answer = input("Proceed with installation? [y/N] ").strip().lower()
        if answer != "y":
            print("[importer] Cancelled.")
            raise SystemExit(0)

    try:
        install_plugin(
            args.splugin_path,
            confirmed=True,
            overwrite=overwrite,
            install_deps=not args.no_deps,
        )
    except PluginImportError as e:
        print(f"[importer] ERROR: {e}")
        raise SystemExit(1)
