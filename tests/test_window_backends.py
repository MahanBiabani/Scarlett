import pytest

from plugins.apps import window_control


@pytest.mark.parametrize("env, expected", [
    ({"HYPRLAND_INSTANCE_SIGNATURE": "x"}, "hyprland"),
    ({"XDG_CURRENT_DESKTOP": "GNOME"}, "gnome"),
    ({"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}, "gnome"),
    ({"XDG_CURRENT_DESKTOP": "KDE"}, "kde"),
])
def test_backend_detection(monkeypatch, env, expected):
    monkeypatch.setattr(window_control, "IS_WINDOWS", False)
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert window_control._backend() == expected


def test_unknown_desktop(monkeypatch):
    monkeypatch.setattr(window_control, "IS_WINDOWS", False)
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "XFCE")
    with pytest.raises(window_control.WindowError):
        window_control._backend()
