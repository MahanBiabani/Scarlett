import json
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from plugin_tools import importer  # noqa: E402


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for name, path in {
        "PLUGINS_DIR": "backend/plugins", "USER_DIR": "backend/user_plugins",
        "USER_UI_DIR": "src/user_plugins", "BUILTIN_UI_MANIFEST": "src/plugins.manifest.json",
    }.items():
        monkeypatch.setattr(importer, name, tmp_path / path)
    (tmp_path / "backend" / "plugins").mkdir(parents=True)
    (tmp_path / "src").mkdir()
    return tmp_path


def package(repo, version="1.0.0", files=None, **extra):
    manifest = {"id": "demo", "name": "Demo", "version": version, **extra}
    path = repo / f"demo-{version}.splugin"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("plugin.json", json.dumps(manifest))
        for name, text in {"__init__.py": version, "GUIDE.md": "g", **(files or {})}.items():
            zf.writestr(name, text)
    return path


def install(path, **kwargs):
    return importer.install_plugin(path, confirmed=True, install_deps=False, **kwargs)


UI = {"frontend": [{"ui_id": "demo", "component": "Demo", "file": "Demo.jsx"}]}


def code(plugin_id="demo"):
    return (importer.USER_DIR / plugin_id / "__init__.py").read_text()


@pytest.mark.parametrize("bad", ["../../victim", "/etc", "a/b", "..", "base", "loader", 5])
def test_bad_id_rejected(repo, bad):
    with pytest.raises(importer.PluginImportError):
        install(package(repo, id=bad), overwrite=True)
    with pytest.raises(importer.PluginImportError):
        importer.uninstall_plugin(bad)


@pytest.mark.parametrize("extra", [
    {"frontend": [{"ui_id": "demo", "component": "Demo", "file": "../../x.jsx"}]},
    {"python_dependencies": ["--index-url=http://evil"]},
    {"npm_dependencies": {"x": "file:../x"}},
])
def test_unsafe_manifest_rejected(repo, extra):
    with pytest.raises(importer.PluginImportError):
        install(package(repo, **extra))
    assert not (importer.USER_DIR / "demo").exists()


def test_override_shadows_builtin_and_remove_restores_it(repo):
    builtin = importer.PLUGINS_DIR / "demo"
    builtin.mkdir()
    (builtin / "__init__.py").write_text("builtin")
    with pytest.raises(importer.PluginImportError):
        install(package(repo))
    install(package(repo), overwrite=True)
    assert importer.find_plugin("demo") == importer.USER_DIR / "demo"
    assert (builtin / "__init__.py").read_text() == "builtin"
    importer.uninstall_plugin("demo")
    assert importer.find_plugin("demo") == builtin
    with pytest.raises(importer.PluginImportError):
        importer.uninstall_plugin("demo")


def test_failed_upgrade_keeps_old_version(repo, monkeypatch):
    install(package(repo, files={"frontend/Demo.jsx": "v1"}, **UI))
    real = importer.shutil.copy2

    def fail(src, dst, *a, **k):
        if Path(src).parent.name == "frontend":
            raise OSError("disk full")
        return real(src, dst, *a, **k)

    new = package(repo, "2.0.0", files={"frontend/Demo.jsx": "v2"}, **UI)
    monkeypatch.setattr(importer.shutil, "copy2", fail)
    monkeypatch.setattr(importer.shutil, "copytree", lambda s, d, **k: _copytree(s, d))
    with pytest.raises(OSError):
        install(new, overwrite=True)
    assert code() == "1.0.0"
    assert (importer.USER_UI_DIR / "demo__Demo.jsx").read_text() == "v1"
    assert not list((repo / "backend").glob(".plugin_[bs]*"))


def _copytree(src, dst):
    for item in Path(src).rglob("*"):
        target = Path(dst) / item.relative_to(src)
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(item.read_bytes())


def test_recovers_after_a_killed_install(repo):
    install(package(repo))
    backup = repo / "backend" / ".plugin_backup_x"
    (backup / "ui").mkdir(parents=True)
    (backup / "info.json").write_text(json.dumps({"id": "demo", "had_old": True, "ui_ids": []}))
    (importer.USER_DIR / "demo").rename(backup / "plugin")
    importer.recover()
    assert code() == "1.0.0"


def test_failed_dependencies_keep_old_version(repo, monkeypatch):
    install(package(repo))
    monkeypatch.setattr(importer, "_install_python_dependencies", lambda deps: False)
    with pytest.raises(importer.PluginImportError):
        importer.install_plugin(package(repo, "2.0.0"), confirmed=True, overwrite=True)
    assert code() == "1.0.0"


@pytest.mark.parametrize("new_source, kept", [("one", True), ("two", False)])
def test_data_only_follows_the_same_source(repo, new_source, kept):
    install(package(repo), source={"source": "one"})
    (importer.USER_DIR / "demo" / "token.json").write_text("secret")
    install(package(repo, "2.0.0"), overwrite=True, source={"source": new_source})
    assert (importer.USER_DIR / "demo" / "token.json").exists() is kept


def test_inspect_reports_conflicts(repo):
    install(package(repo))
    assert importer.inspect_plugin(package(repo, "2.0.0"))["installed"]["builtin"] is False
    assert importer.inspect_plugin(package(repo, "3.0.0", id="demo_two"))["name_conflicts"] == ["demo"]
