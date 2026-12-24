import asyncio
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"


def _linux_apps():
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    extra = [
        "/var/lib/flatpak/exports/share",
        str(Path.home() / ".local/share/flatpak/exports/share"),
        "/var/lib/snapd/desktop",
    ]
    seen = set()
    for base in [home, *system.split(":"), *extra]:
        for path in Path(base, "applications").glob("**/*.desktop"):
            if path.name in seen:
                continue
            seen.add(path.name)

            entry, in_main = {}, False
            try:
                lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for line in lines:
                if line.startswith("["):
                    in_main = line.strip() == "[Desktop Entry]"
                elif in_main and "=" in line:
                    key, value = line.split("=", 1)
                    entry[key.strip()] = value.strip()

            if "true" in (entry.get("Hidden"), entry.get("NoDisplay"), entry.get("Terminal")):
                continue
            if "Name" not in entry or "Exec" not in entry:
                continue
            try:
                argv = [a for a in shlex.split(entry["Exec"]) if not a.startswith("%")]
            except ValueError:
                continue
            if argv:
                yield entry["Name"], path.stem, argv


def _windows_apps():
    command = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "Get-StartApps | ConvertTo-Json -Compress"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        capture_output=True,
        encoding="utf-8",
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=True,
    )
    data = json.loads(result.stdout or "[]")
    for app in data if isinstance(data, list) else [data]:
        yield app["Name"], app["Name"], ["explorer.exe", f"shell:AppsFolder\\{app['AppID']}"]


def _normalize(text):
    return " ".join(text.casefold().replace("-", " ").replace("_", " ").replace(".", " ").split())


def _aliases(app):
    name, app_id, argv = app
    aliases = [name, app_id]
    executable = Path(argv[0]).name
    if executable not in ("env", "flatpak", "snap", "sh", "bash", "explorer.exe"):
        aliases.append(executable)
    return [_normalize(a) for a in aliases]


def _find_app(query):
    query = _normalize(query)
    if not query:
        return None, []
    words = set(query.split())
    apps = [
        a for a in (_windows_apps() if IS_WINDOWS else _linux_apps())
        if "uninstall" not in a[0].casefold()
    ]

    rules = (
        lambda alias: alias == query,
        lambda alias: words <= set(alias.split()),
        lambda alias: query in alias,
    )
    for index, rule in enumerate(rules):
        matches = [a for a in apps if any(rule(alias) for alias in _aliases(a))]
        if matches:
            if index == 0 or len(matches) == 1:
                return matches[0], []
            return None, sorted((a[0] for a in matches), key=len)[:8]

    return None, sorted({a[0] for a in apps}, key=str.casefold)


def _spawn(argv):
    options = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "cwd": str(Path.home()),
    }
    if not IS_WINDOWS:
        options["start_new_session"] = True
    return subprocess.Popen(argv, **options)


async def open_app(query):
    try:
        app, suggestions = await asyncio.to_thread(_find_app, query)
        if app is None:
            if not suggestions:
                return "Error: no installed applications were found."
            return (
                f"No single app matches '{query}'. Candidates: {', '.join(suggestions)}. "
                "If one is clearly what the user meant, call open_application again "
                "with that exact name. Otherwise ask the user, or say it is not installed."
            )
        name, _, argv = app
        process = await asyncio.to_thread(_spawn, argv)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return f"Error: could not open '{query}': {e}"

    await asyncio.sleep(1)
    code = process.poll()
    if not IS_WINDOWS and code not in (None, 0):
        return f"Error: {name} exited immediately with code {code}."
    return f"Launched {name}."
