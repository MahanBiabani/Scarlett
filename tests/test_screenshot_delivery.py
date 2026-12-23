from PIL import Image

import plugins.screenshot as screenshot


async def test_image_is_sent_before_the_tool_returns(monkeypatch, tmp_path):
    sent = []

    class Session:
        async def send_realtime_input(self, **kwargs):
            sent.append(kwargs["video"])

    class Ctx:
        session = Session()

    async def directory(ctx):
        return tmp_path

    monkeypatch.setattr(screenshot, "_grab_screen", lambda: Image.new("RGB", (20, 10), "red"))
    monkeypatch.setattr(screenshot, "_screenshot_dir", directory)
    monkeypatch.setattr(screenshot, "_FRAME_SETTLE_SECONDS", 0)

    result = await screenshot.take_screenshot(Ctx(), None)

    assert len(sent) == 1 and sent[0].data.startswith(b"\xff\xd8")
    assert result.startswith("Screenshot captured")
