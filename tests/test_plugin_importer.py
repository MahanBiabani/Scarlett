import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from plugin_tools import importer, registry_sync  # noqa: E402


@pytest.fixture
def repo(tmp_path, monkeypatch):
    plugins = tmp_path / "backend" / "plugins"
    components = tmp_path / "src" / "components"
    plugins.mkdir(parents=True)
    components.mkdir(parents=True)
    monkeypatch.setattr(importer, "PLUGINS_DIR", plugins)
    monkeypatch.setattr(importer, "COMPONENTS_DIR", components)
    monkeypatch.setattr(registry_sync, "MANIFEST_PATH", tmp_path / "src" / "plugins.manifest.json")
    monkeypatch.setattr(registry_sync, "REGISTRY_PATH", tmp_path / "src" / "pluginRegistry.jsx")
    return tmp_path


def package(repo, version="1.0.0", files=None, **extra):
    manifest = {"id": "demo", "name": "Demo", "version": version, **extra}
    path = repo / f"demo-{version}.splugin"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("plugin.json", json.dumps(manifest))
        for name, text in {"__init__.py": version, **(files or {})}.items():
            zf.writestr(name, text)
    return path


def install(path, **kwargs):
    return importer.install_plugin(path, confirmed=True, install_deps=False, **kwargs)


UI = {"frontend": [{"ui_id": "demo", "component": "Demo", "file": "Demo.jsx"}]}


@pytest.mark.parametrize("bad", ["../../victim", "/etc", "a/b", "..", "base", "loader", 5])
def test_bad_id_rejected(repo, bad):
    (repo / "victim").mkdir()
    with pytest.raises(importer.PluginImportError):
        install(package(repo, id=bad), overwrite=True)
    assert (repo / "victim").exists()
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
    assert not (importer.PLUGINS_DIR / "demo").exists()


def test_cannot_overwrite_foreign_component(repo):
    (importer.COMPONENTS_DIR / "Demo.jsx").write_text("core")
    with pytest.raises(importer.PluginImportError):
        install(package(repo, files={"frontend/Demo.jsx": "evil"}, **UI))
    assert (importer.COMPONENTS_DIR / "Demo.jsx").read_text() == "core"


def test_failed_upgrade_keeps_old_version(repo, monkeypatch):
    install(package(repo, files={"frontend/Demo.jsx": "v1"}, **UI))
    registry = registry_sync.REGISTRY_PATH.read_text()
    calls = []
    real = importer.regenerate_registry

    def fail_once():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("disk full")
        return real()

    monkeypatch.setattr(importer, "regenerate_registry", fail_once)
    with pytest.raises(OSError):
        install(package(repo, "2.0.0", files={"frontend/Demo.jsx": "v2"}, **UI), overwrite=True)

    assert (importer.PLUGINS_DIR / "demo" / "__init__.py").read_text() == "1.0.0"
    assert (importer.COMPONENTS_DIR / "Demo.jsx").read_text() == "v1"
    assert registry_sync.REGISTRY_PATH.read_text() == registry
    assert not list((repo / "backend").glob(".plugin_*"))


def test_failed_dependencies_keep_old_version(repo, monkeypatch):
    install(package(repo))
    monkeypatch.setattr(importer, "_install_python_dependencies", lambda deps: False)
    with pytest.raises(importer.PluginImportError):
        importer.install_plugin(package(repo, "2.0.0"), confirmed=True, overwrite=True)
    assert (importer.PLUGINS_DIR / "demo" / "__init__.py").read_text() == "1.0.0"


def test_upgrade_keeps_data_and_drops_old_files(repo):
    install(package(repo, files={"old.py": "", "frontend/Demo.jsx": "v1"}, **UI))
    (importer.PLUGINS_DIR / "demo" / "token.json").write_text("secret")
    install(package(repo, "2.0.0"), overwrite=True)
    dest = importer.PLUGINS_DIR / "demo"
    assert (dest / "token.json").read_text() == "secret"
    assert not (dest / "old.py").exists()
    assert not (importer.COMPONENTS_DIR / "Demo.jsx").exists()
    assert registry_sync.load_manifest() == []


def test_inspect_reports_id_and_name_conflicts(repo):
    install(package(repo))
    info = importer.inspect_plugin(package(repo, "2.0.0"))
    assert info["installed"] == {"name": "Demo", "version": "1.0.0", "builtin": False}
    assert info["name_conflicts"] == []
    info = importer.inspect_plugin(package(repo, "3.0.0", id="demo_two"))
    assert info["installed"] is None
    assert info["name_conflicts"] == ["demo"]


def test_existing_id_needs_explicit_overwrite(repo):
    install(package(repo))
    with pytest.raises(importer.PluginImportError):
        install(package(repo, "2.0.0"))
    assert (importer.PLUGINS_DIR / "demo" / "__init__.py").read_text() == "1.0.0"
