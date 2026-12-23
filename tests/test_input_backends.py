import pytest

from plugins.apps import input_injection, window_control


# ------------------------------------------------------------------ Windows mapping

def test_win_abs_single_monitor():
    # x*65536/width: the middle of each axis.
    assert input_injection.win_abs(500, 300, (0, 0, 1000, 600)) == (32768, 32768)


def test_win_abs_secondary_monitor_origin():
    # A screen to the left of the primary: the virtual desktop starts at -1920.
    assert input_injection.win_abs(-1920, 0, (-1920, 0, 1920, 1080)) == (0, 0)
    # The far right/bottom edge saturates at 65535 (x*65536/width).
    assert input_injection.win_abs(0, 1080, (-1920, 0, 1920, 1080)) == (65535, 65535)


def test_win_abs_clamps():
    assert input_injection.win_abs(-50, -50, (0, 0, 1000, 600)) == (0, 0)
    assert input_injection.win_abs(5000, 5000, (0, 0, 1000, 600)) == (65535, 65535)


def test_utf16_units():
    assert input_injection.utf16_units("A") == [65]
    assert input_injection.utf16_units("م") == [0x645]
    # Emoji live outside the BMP and become a surrogate pair.
    high, low = input_injection.utf16_units("\U0001f600")
    assert 0xD800 <= high <= 0xDBFF and 0xDC00 <= low <= 0xDFFF


# ------------------------------------------------------------------ scroll mapping

def test_direction_to_deltas():
    assert input_injection.direction_to_deltas("up", 3) == (0, -3)
    assert input_injection.direction_to_deltas("down", 2) == (0, 2)
    assert input_injection.direction_to_deltas("left", 1) == (-1, 0)
    assert input_injection.direction_to_deltas("right", 4) == (4, 0)


def test_direction_to_deltas_rejects_unknown():
    with pytest.raises(KeyError):
        input_injection.direction_to_deltas("sideways", 3)


# ------------------------------------------------------------------ screenshot space

def test_rescale_downscaled_screenshot():
    # A 1920x1080 screen is shown to the model at 1280x720.
    x, y = input_injection.rescale(640, 360, 1920, 1080)
    assert (x, y) == (960.0, 540.0)


def test_rescale_small_screenshot_is_identity():
    # The screenshot was never downscaled, so coordinates pass through.
    assert input_injection.rescale(300, 200, 1024, 768) == (300.0, 200.0)


def test_rescale_coordinates_already_real():
    # Coordinates beyond the viewed image are taken to be real pixels.
    assert input_injection.rescale(1500, 900, 1920, 1080) == (1500.0, 900.0)


# ------------------------------------------------------------------ error reporting

def test_aggregate_deduplicates_and_hints():
    message = input_injection.aggregate(
        "click", ["wlrctl (exit 1)", "wlrctl (exit 1)", "ydotool (no daemon)"], input_injection.CLICK_HINTS)
    assert "wlrctl" in message and message.count("wlrctl (exit 1)") == 1
    assert "ydotool" in message
    assert message.startswith("Could not click.")


def test_needs_clipboard():
    assert not input_injection.needs_clipboard("hello world\n\t")
    assert input_injection.needs_clipboard("سلام")
    assert input_injection.needs_clipboard("naïve é") is False


# ------------------------------------------------------------------ tool registry

def test_input_tools_are_registered():
    import plugins.apps  # noqa: F401 - registering is the import's side effect
    from plugins.base import registry

    for name in ("click_screen", "scroll_screen", "type_text"):
        spec = registry.get(name)
        assert spec is not None
        assert spec.parameters["type"] == "OBJECT"


def test_backend_detection_still_works():
    # input_injection reuses the window backends; keep the coupling honest.
    assert window_control._backend.__module__ == "plugins.apps.window_control"
