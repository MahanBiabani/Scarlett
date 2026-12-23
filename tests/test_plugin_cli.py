import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_plugin_importer import ROOT, repo  # noqa: E402,F401
from plugin_tools import cli, importer  # noqa: E402

SHA = "a" * 40
URL = "https://github.com/someone/demo-plugin"


@pytest.fixture
def env(repo, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cli, "require_venv", lambda: None)
    monkeypatch.setattr(importer, "_install_python_dependencies", lambda d: True)
    monkeypatch.setattr(importer, "_install_npm_dependencies", lambda d: True)
    return repo


def files(plugin_id="demo", version="1.0.0"):
    return {
        "plugin.json": json.dumps({"id": plugin_id, "name": "Demo", "version": version}),
        "__init__.py": "from .lib import x",
        "GUIDE.md": "guide",
        "lib/x.py": "x = 1",
    }


def zipped(content, prefix="", comment=b""):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, text in content.items():
            zf.writestr(prefix + name, text)
        zf.comment = comment
    return buffer.getvalue()


def answers(monkeypatch, *values):
    replies = iter(values)
    monkeypatch.setattr(cli, "ask", lambda prompt: next(replies))


def serve_github(monkeypatch, content, sha=SHA):
    data = zipped(content, "repo-main/", sha.encode())
    monkeypatch.setattr(cli, "fetch", lambda url: data)


def test_repo_install_update_remove(env, monkeypatch):
    serve_github(monkeypatch, files())
    answers(monkeypatch, "demo", "demo", "y")
    assert cli.main(["install", URL]) == 0
    assert (importer.USER_DIR / "demo" / "lib" / "x.py").is_file()
    serve_github(monkeypatch, files(version="2.0.0"), "b" * 40)
    assert cli.main(["update"]) == 0
    assert importer.list_plugins()[0]["version"] == "2.0.0"
    assert cli.main(["remove", "demo"]) == 0
    assert importer.list_plugins() == []


@pytest.mark.parametrize("missing", cli.REQUIRED_FILES)
def test_required_files(env, monkeypatch, missing):
    content = files()
    del content[missing]
    serve_github(monkeypatch, content)
    assert cli.main(["install", URL]) == 1
    assert not (importer.USER_DIR / "demo").exists()


def test_needs_a_terminal(env, monkeypatch):
    serve_github(monkeypatch, files())
    monkeypatch.setattr(cli, "interactive", lambda: False)
    assert cli.main(["install", URL]) == 1
    assert not (importer.USER_DIR / "demo").exists()


def test_unverified_cannot_replace_builtin(env, monkeypatch):
    (importer.PLUGINS_DIR / "cmd").mkdir()
    serve_github(monkeypatch, files("cmd"))
    assert cli.main(["install", URL]) == 1
    assert not (importer.USER_DIR / "cmd").exists()


@pytest.mark.parametrize("good", [True, False])
def test_verified_by_name_and_checksum(env, monkeypatch, good):
    data = zipped(files())
    index = {"plugins": [{"id": "demo", "version": "1.0.0", "url": cli.VERIFIED_REPO + "dist/demo.splugin",
                          "sha256": hashlib.sha256(data).hexdigest() if good else "0" * 64}]}
    monkeypatch.setattr(cli, "fetch", lambda u: json.dumps(index).encode() if u.endswith("index.json") else data)
    answers(monkeypatch, "y")
    assert cli.main(["install", "demo", "--verified"]) == (0 if good else 1)
    assert (importer.USER_DIR / "demo").exists() is good


def test_aur_checksum_matches_the_launcher():
    aur = ROOT / "packaging" / "aur"
    digest = hashlib.sha256((aur / "scarlett-cli").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    for name in ("PKGBUILD", ".SRCINFO"):
        assert re.search(digest, (aur / name).read_text())
