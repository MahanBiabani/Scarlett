import pytest

from plugins.apps import a11y, geometry, input_injection, locate
from plugins.apps.errors import WindowError


def test_grid_maps_to_scaled_monitor(monkeypatch):
    rects = geometry.hyprland_rects([{"x": 0, "y": 0, "width": 2880, "height": 1800, "scale": 1.5}])
    monkeypatch.setattr(geometry, "_last", geometry.union(rects))
    assert geometry.to_screen(500, 500) == (960, 600)


def test_negative_origin(monkeypatch):
    monkeypatch.setattr(geometry, "_last", geometry.union([(-1920, 0, 1920, 1080), (0, 0, 1920, 1080)]))
    assert geometry.to_screen(0, 0) == (-1920, 0)
    assert geometry.to_screen(1000, 1000) == (1919, 1079)


def test_pixels_are_rejected(monkeypatch):
    monkeypatch.setattr(geometry, "_last", (0, 0, 1920, 1080))
    with pytest.raises(WindowError):
        geometry.to_screen(1500, 20)


def test_mutter_fractional_scale():
    monitors = [(("eDP-1", "", "", ""), [("m", 2880, 1800, 60.0, 1.5, [], {"is-current": ("b", True)})], {})]
    logical = [(0, 0, 1.5, 0, True, [("eDP-1", "", "", "")], {})]
    assert geometry.mutter_rects(monitors, logical, {}) == [(0, 0, 1920, 1200)]


def test_box_is_y_first():
    assert locate.parse_matches('[{"box_2d": [100, 200, 300, 600]}]') == [(400, 200)]


@pytest.mark.parametrize("probe, expected", [
    ("ok", ("dispatch", "hl.dsp.cursor.move({ x = 10, y = 20 })")),
    ("Invalid dispatcher", ("dispatch", "movecursor", "10", "20")),
])
def test_hyprland_cursor_syntax(monkeypatch, probe, expected):
    calls = []

    def hyprctl(*args):
        calls.append(args)
        return probe if "no_op" in args[-1] else "ok"

    monkeypatch.setattr(input_injection.window_control, "_hyprctl", hyprctl)
    monkeypatch.setattr(input_injection.shutil, "which", lambda name: None)
    assert input_injection._hypr_movecursor(10, 20) == (True, "")
    assert calls[-1] == expected


def test_a11y_needs_one_named_match():
    items = [("Settings", 1022, 1027), ("Close", 1876, 40)]
    assert a11y.match("the settings gear", items) == (1022, 1027)
    assert a11y.match("gear icon", items) is None
    assert a11y.match("close settings", items) is None
