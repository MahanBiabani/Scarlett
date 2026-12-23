"""
Installs, upgrades and removes Scarlett plugins.

Nothing here writes to a tracked project file, so `git pull` keeps working:
    backend/user_plugins/<id>/     plugin code and data (shadows backend/plugins/<id>)
    src/user_plugins/              plugin windows and their npm packages

    info = inspect_plugin("demo.splugin")        # read-only
    install_plugin("demo.splugin", confirmed=True)
"""

import argparse
import contextlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PLUGINS_DIR = REPO_ROOT / "backend" / "plugins"          # ships with Scarlett
USER_DIR = REPO_ROOT / "backend" / "user_plugins"        # installed by the user
USER_UI_DIR = REPO_ROOT / "src" / "user_plugins"
BUILTIN_UI_MANIFEST = REPO_ROOT / "src" / "plugins.manifest.json"

SOURCE_FILE = ".scarlett-source.json"
REQUIRED_MANIFEST_FIELDS = ("id", "name", "version")
ID_RE = re.compile(r"[a-z][a-z0-9_]{1,39}")
IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
FRONTEND_FILE_RE = re.compile(r"[A-Za-z0-9_-]+\.jsx")
PYTHON_DEP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,_-]+\])?([<>=!~]=?[0-9][0-9A-Za-z.*]*,?)*")
NPM_NAME_RE = re.compile(r"(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*")
NPM_VERSION_RE = re.compile(r"[\^~]?\d+(\.\d+){0,2}")
RESERVED_IDS = {"base", "loader"}
BUILTIN_IDS = {
    "apps", "cad", "calendar", "chess", "cmd", "code_viewer", "email", "files", "keyboard",
    "memory", "misc", "music", "printer", "project", "routines", "screenshot", "search",
    "smarthome", "system", "telegram_files", "timer", "weather", "web",
}


class PluginImportError(Exception):
    pass


def _matches(pattern, value) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _check_id(plugin_id):
    if not _matches(ID_RE, plugin_id) or plugin_id in RESERVED_IDS:
        raise PluginImportError(f"Invalid plugin id: {plugin_id!r}")


def _read_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            value = json.load(f)
    except (OSError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _read_meta(plugin_dir: Path) -> dict:
    return _read_json(plugin_dir / "plugin.json", {})


def read_source(plugin_dir: Path) -> dict:
    return _read_json(plugin_dir / SOURCE_FILE, {})


def find_plugin(plugin_id: str):
    """The folder that is actually loaded for this id, or None."""
    for base in (USER_DIR, PLUGINS_DIR):
        if (base / plugin_id).is_dir():
            return base / plugin_id
    return None


def list_plugins() -> list[dict]:
    found = {}
    for base, builtin in ((PLUGINS_DIR, True), (USER_DIR, False)):
        for folder in sorted(base.iterdir()) if base.is_dir() else []:
            meta = _read_meta(folder)
            if meta:
                found[folder.name] = {
                    "id": folder.name,
                    "name": meta.get("name", folder.name),
                    "version": meta.get("version", "?"),
                    "description": meta.get("description", ""),
                    "builtin": builtin,
                    "source": read_source(folder),
                }
    return [found[key] for key in sorted(found)]


# --------------------------------------------------------------------------
# Lock and crash recovery
# --------------------------------------------------------------------------

@contextlib.contextmanager
def _locked():
    """One install/remove at a time (the CLI and the settings window)."""
    USER_DIR.parent.mkdir(parents=True, exist_ok=True)
    with open(USER_DIR.parent / ".plugin.lock", "a+") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise PluginImportError("Another plugin operation is running. Try again when it finishes.")
        try:
            recover()
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _ui_files(ui_ids):
    return [p for ui_id in ui_ids for p in USER_UI_DIR.glob(f"{ui_id}__*.jsx")]


def _rollback(backup: Path):
    info = _read_json(backup / "info.json", {})
    if info:
        dest = USER_DIR / info["id"]
        saved = backup / "plugin"
        if saved.exists() or not info["had_old"]:
            shutil.rmtree(dest, ignore_errors=True)
        if saved.exists():
            saved.rename(dest)
        for path in _ui_files(info["ui_ids"]):
            path.unlink()
        for path in (backup / "ui").glob("*.jsx"):
            USER_UI_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, USER_UI_DIR / path.name)
    shutil.rmtree(backup, ignore_errors=True)


def recover():
    """Undoes an operation that was killed half way. Call only while locked
    (or from a process that knows nothing else is installing)."""
    for backup in USER_DIR.parent.glob(".plugin_backup_*"):
        _rollback(backup)


@contextlib.contextmanager
def _transaction(plugin_id: str, ui_ids):
    backup = Path(tempfile.mkdtemp(prefix=".plugin_backup_", dir=USER_DIR.parent))
    (backup / "ui").mkdir()
    for path in _ui_files(ui_ids):
        shutil.copy2(path, backup / "ui" / path.name)
    info = {"id": plugin_id, "had_old": (USER_DIR / plugin_id).exists(), "ui_ids": sorted(ui_ids)}
    (backup / "info.json").write_text(json.dumps(info), encoding="utf-8")
    try:
        yield backup
    except BaseException:
        _rollback(backup)
        raise
    (backup / "info.json").unlink()  # commit point
    shutil.rmtree(backup, ignore_errors=True)


# --------------------------------------------------------------------------
# Reading and validating a package
# --------------------------------------------------------------------------

def _extract_to_temp(splugin_path: Path) -> Path:
    tmp_dir = Path(tempfile.mkdtemp(prefix="splugin_"))
    try:
        with zipfile.ZipFile(splugin_path, "r") as zf:
            zf.extractall(tmp_dir)
    except zipfile.BadZipFile:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise PluginImportError(f"'{splugin_path}' is not a valid .splugin file.")
    return tmp_dir


def _load_manifest(folder: Path) -> dict:
    path = folder / "plugin.json"
    if not path.is_file():
        raise PluginImportError("Plugin package is missing plugin.json.")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise PluginImportError(f"plugin.json is not valid JSON: {exc}")
    if not isinstance(manifest, dict):
        raise PluginImportError("plugin.json must be a JSON object.")

    missing = [f for f in REQUIRED_MANIFEST_FIELDS if not manifest.get(f)]
    if missing:
        raise PluginImportError(f"plugin.json is missing: {', '.join(missing)}")
    _check_id(manifest["id"])

    for entry in manifest.get("frontend", []):
        if not (
            isinstance(entry, dict)
            and _matches(FRONTEND_FILE_RE, entry.get("file"))
            and _matches(IDENTIFIER_RE, entry.get("ui_id"))
            and "__" not in entry["ui_id"]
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


def _ui_ids(plugin_dir) -> set:
    if plugin_dir is None:
        return set()
    return {
        e["ui_id"] for e in _read_meta(plugin_dir).get("frontend", [])
        if isinstance(e, dict) and _matches(IDENTIFIER_RE, e.get("ui_id"))
    }


def _check_package(folder: Path, manifest: dict):
    plugin_id = manifest["id"]
    if not (folder / "__init__.py").is_file():
        raise PluginImportError("Plugin package is missing __init__.py.")

    taken = {e.get("id") for e in _read_json(BUILTIN_UI_MANIFEST, [])}
    for other in USER_DIR.iterdir() if USER_DIR.is_dir() else []:
        if other.name != plugin_id:
            taken |= _ui_ids(other)
    taken -= _ui_ids(PLUGINS_DIR / plugin_id) if (PLUGINS_DIR / plugin_id).is_dir() else set()

    for entry in manifest.get("frontend", []):
        if not (folder / "frontend" / entry["file"]).is_file():
            raise PluginImportError(f"Frontend file '{entry['file']}' isn't inside the package.")
        if entry["ui_id"] in taken:
            raise PluginImportError(f"ui_id '{entry['ui_id']}' is already used by another plugin.")


def _source_record(manifest: dict, source) -> dict:
    record = source or {"source": f"file:{manifest.get('author', '?')}", "verified": False}
    return {**record, "version": manifest["version"]}


def inspect_plugin(splugin_path) -> dict:
    """Validates a .splugin WITHOUT installing anything."""
    splugin_path = Path(splugin_path)
    if not splugin_path.is_file():
        raise PluginImportError(f"File not found: {splugin_path}")
    tmp_dir = _extract_to_temp(splugin_path)
    try:
        manifest = _load_manifest(tmp_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    plugin_id = manifest["id"]
    current = find_plugin(plugin_id)
    installed = None
    if current:
        meta = _read_meta(current)
        installed = {
            "name": meta.get("name", plugin_id),
            "version": meta.get("version", "?"),
            "builtin": current.parent == PLUGINS_DIR,
        }
    wanted = str(manifest["name"]).strip().casefold()
    return {
        "manifest": manifest,
        "already_installed": current is not None,
        "installed": installed,
        "name_conflicts": [
            p["id"] for p in list_plugins()
            if p["id"] != plugin_id and str(p["name"]).strip().casefold() == wanted
        ],
        "python_dependencies": manifest.get("python_dependencies", []),
        "npm_dependencies": manifest.get("npm_dependencies", {}),
        "permissions": manifest.get("permissions", []),
    }


# --------------------------------------------------------------------------
# Dependencies
# --------------------------------------------------------------------------

def _run(command, what: str) -> bool:
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        print(f"[importer] {what} FAILED:\n{result.stderr}")
    return result.returncode == 0


def _install_python_dependencies(deps: list) -> bool:
    if not deps:
        return True
    print(f"[importer] Installing Python dependencies: {', '.join(deps)}")
    # Pin what is already installed: a plugin may add packages, but must not
    # up/downgrade the ones Scarlett and other plugins rely on.
    pins = {d.metadata["Name"].lower(): d.version for d in importlib.metadata.distributions() if d.metadata["Name"]}
    with tempfile.TemporaryDirectory() as tmp:
        constraints = Path(tmp) / "constraints.txt"
        constraints.write_text("".join(f"{n}=={v}\n" for n, v in pins.items()), encoding="utf-8")
        return _run(
            [sys.executable, "-m", "pip", "install", "-c", str(constraints), *deps], "pip install"
        )


def _install_npm_dependencies(deps: dict) -> bool:
    if not deps:
        return True
    packages = [f"{name}@{version}" for name, version in deps.items()]
    print(f"[importer] Installing npm dependencies: {', '.join(packages)}")
    npm = shutil.which("npm.cmd" if platform.system() == "Windows" else "npm")
    if not npm:
        print("[importer] npm was not found on PATH. Is Node.js installed?")
        return False
    USER_UI_DIR.mkdir(parents=True, exist_ok=True)
    # Own prefix: the project's package.json stays untouched. React and other
    # peer dependencies keep resolving to Scarlett's own copy.
    return _run(
        [npm, "install", "--prefix", str(USER_UI_DIR), "--legacy-peer-deps", "--no-audit", "--no-fund", *packages],
        "npm install",
    )


# --------------------------------------------------------------------------
# Install / uninstall
# --------------------------------------------------------------------------

def install_plugin(splugin_path, confirmed: bool = False, overwrite: bool = False,
                   install_deps: bool = True, source: dict = None) -> dict:
    if not confirmed:
        raise PluginImportError("install_plugin() requires confirmed=True, after the user has agreed.")

    tmp_dir = _extract_to_temp(Path(splugin_path))
    staging = None
    try:
        manifest = _load_manifest(tmp_dir)
        plugin_id = manifest["id"]
        record = _source_record(manifest, source)

        with _locked():
            current = find_plugin(plugin_id)
            if current and not overwrite:
                raise PluginImportError(f"Plugin '{plugin_id}' is already installed. Pass overwrite=True.")
            _check_package(tmp_dir, manifest)

            if install_deps and not (
                _install_python_dependencies(manifest.get("python_dependencies", []))
                and _install_npm_dependencies(manifest.get("npm_dependencies", {}))
            ):
                raise PluginImportError(f"Dependency installation failed, '{plugin_id}' was not installed.")

            USER_DIR.mkdir(parents=True, exist_ok=True)
            staging = Path(tempfile.mkdtemp(prefix=".plugin_staging_", dir=USER_DIR.parent))
            shutil.copytree(tmp_dir, staging, dirs_exist_ok=True)

            # Data (tokens, credentials) only follows the same author/source.
            dest = USER_DIR / plugin_id
            if dest.is_dir() and read_source(dest).get("source") == record["source"]:
                for item in dest.rglob("*"):
                    rel = item.relative_to(dest)
                    if (item.is_file() and "__pycache__" not in rel.parts
                            and item.suffix not in {".py", ".pyc", ".jsx"}
                            and not (staging / rel).exists()):
                        (staging / rel).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(item, staging / rel)
            (staging / SOURCE_FILE).write_text(json.dumps(record, indent=2), encoding="utf-8")

            ui_ids = _ui_ids(dest if dest.is_dir() else None) | _ui_ids(staging)
            with _transaction(plugin_id, ui_ids) as backup:
                if dest.exists():
                    dest.rename(backup / "plugin")
                staging.rename(dest)
                for path in _ui_files(ui_ids):
                    path.unlink()
                for entry in manifest.get("frontend", []):
                    USER_UI_DIR.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest / "frontend" / entry["file"],
                                 USER_UI_DIR / f"{entry['ui_id']}__{entry['file']}")

        print(f"[importer] Installed '{manifest['name']}' v{manifest['version']} ({plugin_id}).\n"
              f"[importer] Restart the backend to load it.")
        return {"plugin_id": plugin_id, "manifest": manifest}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


def uninstall_plugin(plugin_id: str, remove_dependencies: bool = False) -> dict:
    """Removes a user-installed plugin. If it was overriding a built-in one,
    the built-in comes back. Dependencies are kept: they may be shared."""
    _check_id(plugin_id)
    with _locked():
        dest = USER_DIR / plugin_id
        if not dest.is_dir():
            what = "is built in and cannot be removed" if (PLUGINS_DIR / plugin_id).is_dir() else "is not installed"
            raise PluginImportError(f"'{plugin_id}' {what}.")
        manifest = _read_meta(dest) or {"id": plugin_id, "name": plugin_id}
        ui_ids = _ui_ids(dest)
        with _transaction(plugin_id, ui_ids) as backup:
            dest.rename(backup / "plugin")
            for path in _ui_files(ui_ids):
                path.unlink()
    print(f"[importer] Removed '{plugin_id}'. Restart the backend to unload it.")
    return {"plugin_id": plugin_id, "manifest": manifest,
            "removed_dependencies": {"python": [], "npm": [], "failed": []}}


if __name__ == "__main__":
    argparse.ArgumentParser(description="Use: python backend/plugin_tools/cli.py install <file.splugin>").parse_args()
