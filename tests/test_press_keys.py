import pytest

from plugins.apps import input_injection, keys


def test_parse_aliases_and_order():
    assert keys.parse("T + Control+Shift") == ["ctrl", "shift", "t"]
    assert keys.parse("win+1") == ["super", "1"]


@pytest.mark.parametrize("combo", ["", "ctrl+banana"])
def test_parse_rejects(combo):
    with pytest.raises(ValueError):
        keys.parse(combo)


def test_commands():
    names = keys.parse("ctrl+c")
    assert input_injection.wtype_command(names)[3:] == ["-M", "ctrl", "-k", "c", "-m", "ctrl"]
    assert input_injection.ydotool_command(names) == ["ydotool", "key", "29:1", "46:1", "46:0", "29:0"]
