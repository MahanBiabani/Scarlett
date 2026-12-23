"""
Scarlett plugin manager (Linux and Windows).

    scarlett-cli search [word]
    scarlett-cli list
    scarlett-cli install github                        # verified, by name
    scarlett-cli install https://github.com/user/repo[@ref]
    scarlett-cli install ./folder   |   ./plugin.splugin
    scarlett-cli update [id]
    scarlett-cli remove <id>

A plugin has __init__.py, plugin.json and GUIDE.md at its root.
Installing itself is done by importer.py.
"""

import argparse
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from plugin_tools import importer  # noqa: E402

VERIFIED_REPO = "https://raw.githubusercontent.com/MahanBiabani/scarlett-plugins/main/"
REQUIRED_FILES = ("__init__.py", "plugin.json", "GUIDE.md")
SKIPPED_DIRS = {".git", ".github", "__pycache__", "node_modules"}
MAX_DOWNLOAD = 50 * 1024 * 1024
MAX_UNPACKED = 200 * 1024 * 1024
GITHUB_RE = re.compile(
    r"(?:https://)?github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?(?:(?:@|/tree/)([A-Za-z0-9._/-]+))?"
)


class CliError(Exception):
    pass


# ---------------------------------------------------------------- getting a package

def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "scarlett-cli"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read(MAX_DOWNLOAD + 1)
    except (urllib.error.URLError, OSError) as exc:
        raise CliError(f"Could not download {url}: {exc}")
    if len(data) > MAX_DOWNLOAD:
        raise CliError("Download is larger than 50 MB.")
    return data


def verified_index() -> list:
    try:
        return json.loads(fetch(VERIFIED_REPO + "index.json"))["plugins"]
    except (ValueError, KeyError) as exc:
        raise CliError(f"The verified plugin index is invalid: {exc}")


def check_root_files(package: Path):
    with zipfile.ZipFile(package) as archive:
        missing = [f for f in REQUIRED_FILES if f not in archive.namelist()]
    if missing:
        raise CliError(f"Not a Scarlett plugin, missing at the root: {', '.join(missing)}")


def get_verified(name: str, work: Path):
    entry = next((p for p in verified_index() if p.get("id") == name), None)
    if entry is None:
        raise CliError(f"'{name}' is not a verified plugin. Try 'search', or give the author's repository URL.")
    if not str(entry.get("url", "")).startswith(VERIFIED_REPO + "dist/"):
        raise CliError("The index points outside the verified repository.")
    data = fetch(entry["url"])
    if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
        raise CliError("Checksum mismatch - the download is not the reviewed package. Try again in a few minutes.")
    package = work / "plugin.splugin"
    package.write_bytes(data)
    return package, {"source": "verified", "verified": True}


def unpack_repo(data: bytes, folder: Path) -> str:
    """Unpacks a GitHub zip without its top-level folder. Returns the commit id."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(i.file_size for i in archive.infolist()) > MAX_UNPACKED:
            raise CliError("The repository is too large.")
        for info in archive.infolist():
            parts = PurePosixPath(info.filename).parts[1:]
            if info.is_dir() or not parts:
                continue
            if any(p == ".." or "\\" in p or ":" in p for p in parts):
                raise CliError(f"Unsafe path in the repository: {info.filename}")
            target = folder.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info))
        return archive.comment.decode("ascii", "replace")


def pack(folder: Path, work: Path) -> Path:
    package = work / "plugin.splugin"
    total = 0
    with zipfile.ZipFile(package, "w") as archive:
        for path in sorted(folder.rglob("*")):
            rel = path.relative_to(folder)
            if SKIPPED_DIRS.intersection(rel.parts):
                continue
            if path.is_symlink():
                raise CliError(f"Symlinks are not allowed: {rel}")
            if path.is_file():
                total += path.stat().st_size
                if total > MAX_UNPACKED:
                    raise CliError("The plugin folder is too large.")
                archive.write(path, rel.as_posix())
    return package


def get_repo(source: str, work: Path):
    match = GITHUB_RE.fullmatch(source)
    if not match:
        raise CliError("Give a verified name, a https://github.com/user/repo URL, a folder or a .splugin file.")
    owner, repo, ref = match.groups()
    # codeload needs no API call (so no rate limit); the zip comment is the commit id.
    data = fetch(f"https://codeload.github.com/{owner}/{repo}/zip/{ref or 'HEAD'}")
    folder = work / "repo"
    folder.mkdir()
    commit = unpack_repo(data, folder)
    record = {"source": f"https://github.com/{owner}/{repo}", "verified": False, "ref": ref, "commit": commit}
    return pack(folder, work), record


def get_package(source: str, work: Path):
    """Returns (package file, source record or None for a .splugin file)."""
    local = Path(source).expanduser()
    if importer.ID_RE.fullmatch(source):
        return get_verified(source, work)
    if local.is_dir():
        return pack(local.resolve(), work), {"source": str(local.resolve()), "verified": False}
    if local.is_file() and local.suffix == ".splugin":
        return local, None
    return get_repo(source, work)


# ---------------------------------------------------------------- asking the user

def interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def ask(prompt: str) -> str:
    """There is deliberately no --yes: a program (including the assistant's own
    terminal tool) must not be able to install code without a person."""
    if not interactive():
        raise CliError("This needs your confirmation - run the command yourself in a terminal.")
    return input(prompt).strip()


def require_venv():
    conda = os.environ.get("CONDA_PREFIX")
    if sys.prefix == sys.base_prefix and not (conda and Path(conda) == Path(sys.prefix)):
        raise CliError("No virtual environment. Run install.sh / install.ps1, or activate Scarlett's venv first.")


# ---------------------------------------------------------------- commands

def install_package(package: Path, source, expected_id: str = None):
    info = importer.inspect_plugin(package)
    manifest, old = info["manifest"], info["installed"]
    plugin_id = manifest["id"]
    if expected_id and plugin_id != expected_id:
        raise CliError(f"The package id is '{plugin_id}', not '{expected_id}'.")
    check_root_files(package)
    record = importer._source_record(manifest, source)

    print(f"\n{manifest['name']} v{manifest['version']} ({plugin_id})")
    print(f"  Source: {record['source']} {record.get('commit', '')[:12]}")
    print(f"  Permissions: {', '.join(info['permissions']) or 'none declared'} (not enforced)")
    print(f"  Python dependencies: {', '.join(info['python_dependencies']) or 'none'}")
    print(f"  npm dependencies: {', '.join(info['npm_dependencies']) or 'none'}")
    if info["name_conflicts"]:
        print(f"  WARNING: same name as: {', '.join(info['name_conflicts'])}")
    if old:
        kind = "built-in" if old["builtin"] else "installed"
        print(f"  This OVERRIDES the {kind} plugin '{old['name']}' v{old['version']}.")
        if not old["builtin"] and importer.read_source(importer.USER_DIR / plugin_id).get("source") != record["source"]:
            print("  The source changed: its saved data (tokens, settings) will be deleted.")

    if record["verified"]:
        if ask("Install? [y/N] ").lower() != "y":
            raise CliError("Cancelled. Nothing was changed.")
    else:
        if old and old["builtin"]:
            raise CliError(f"'{plugin_id}' is a built-in plugin. Unverified code cannot replace it.")
        print("\nWARNING: this code is NOT reviewed and gets full access to your computer.")
        if ask(f"Type the plugin id ({plugin_id}) to install it: ") != plugin_id:
            raise CliError("Cancelled. Nothing was changed.")

    importer.install_plugin(package, confirmed=True, overwrite=old is not None, source=source)


def install(source: str, verified: bool = False):
    is_name = importer.ID_RE.fullmatch(source) is not None
    if verified and not is_name:
        raise CliError("--verified takes a plugin name, not a URL or path.")
    if is_name and not verified and Path(source).exists():
        raise CliError(f"'{source}' is also a local path. Use ./{source} for the folder, or add --verified.")
    require_venv()
    with tempfile.TemporaryDirectory(prefix="scarlett_cli_") as tmp:
        package, record = get_package(source, Path(tmp))
        install_package(package, record, source if is_name else None)


def update(plugin_id: str = None):
    require_venv()
    installed = [p for p in importer.list_plugins() if not p["builtin"]]
    if plugin_id:
        installed = [p for p in installed if p["id"] == plugin_id]
        if not installed:
            raise CliError(f"'{plugin_id}' is not a plugin you installed.")
    index = None
    for plugin in installed:
        record, name = plugin["source"], plugin["id"]
        source = record.get("source", "")
        with tempfile.TemporaryDirectory(prefix="scarlett_cli_") as tmp:
            if record.get("verified"):
                index = verified_index() if index is None else index
                latest = next((p.get("version") for p in index if p.get("id") == name), None)
                if latest in (None, plugin["version"]):
                    print(f"{name}: up to date" if latest else f"{name}: no longer in the verified index")
                    continue
                package, new = get_verified(name, Path(tmp))
            elif source.startswith("https://github.com/"):
                ref = record.get("ref")
                package, new = get_repo(source + (f"@{ref}" if ref else ""), Path(tmp))
                if new["commit"] == record.get("commit"):
                    print(f"{name}: up to date")
                    continue
            else:
                print(f"{name}: installed from a file or folder, reinstall it to update")
                continue
            install_package(package, new, name)


def remove(plugin_id: str):
    if ask(f"Remove '{plugin_id}' and its saved data? [y/N] ").lower() != "y":
        raise CliError("Cancelled. Nothing was changed.")
    importer.uninstall_plugin(plugin_id)


def search(word: str):
    found = [
        p for p in verified_index()
        if word.lower() in f"{p.get('id')} {p.get('name')} {p.get('description')}".lower()
    ]
    for p in found:
        print(f"{p['id']}  v{p['version']}  {p.get('description', '')}")
    if not found:
        print("No verified plugin matches.")


def list_installed():
    for p in importer.list_plugins():
        kind = "built-in" if p["builtin"] else p["source"].get("source", "unknown source")
        print(f"{p['id']}  v{p['version']}  [{kind}]")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # old Windows consoles

    parser = argparse.ArgumentParser(
        prog="scarlett-cli",
        description="Manage Scarlett plugins",
        epilog="Installed as a system package: 'scarlett-cli --set-path <folder>' and '--show-path' "
               "choose which Scarlett project to use.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("install", help="verified name, GitHub URL, folder or .splugin")
    add.add_argument("source")
    add.add_argument("--verified", action="store_true", help="require a plugin from the verified repository")
    commands.add_parser("update", help="update installed plugins").add_argument("id", nargs="?")
    commands.add_parser("remove", help="remove a plugin you installed").add_argument("id")
    commands.add_parser("search", help="search verified plugins").add_argument("word", nargs="?", default="")
    commands.add_parser("list", help="list plugins")
    args = parser.parse_args(argv)

    try:
        if args.command == "install":
            install(args.source, args.verified)
        elif args.command == "update":
            update(args.id)
        elif args.command == "remove":
            remove(args.id)
        elif args.command == "search":
            search(args.word)
        else:
            list_installed()
    except (CliError, importer.PluginImportError, zipfile.BadZipFile, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
