"""
Screenshot + OCR plugin.

`take_screenshot` captures the whole desktop, saves a PNG into the active
project, and pushes a JPEG copy into the Live session as a video frame so
the model can actually *look* at it.

`read_screen_text` runs Tesseract over the capture and returns the text -
useful when the model needs exact wording (error messages, code, receipts)
rather than a visual impression. Tesseract is a system binary: install
`tesseract-ocr` (and any language packs) for OCR to work.

Capture strategy matters on Wayland: `mss` reads the X11 root window, and
on compositors like Hyprland that root is a black rectangle even though the
screenshot call succeeds. So (a) on Wayland we try native tools first, and
(b) every frame is checked for being blank before it's accepted - a black
"successful" capture falls through to the next backend instead of being
shown to the model.
"""

import asyncio
import base64
import io
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from google.genai import types
from PIL import Image

from plugins.apps import geometry
from plugins.base import tool

_MAX_TEXT_CHARS = 6000
_MAX_IMAGE_EDGE = 1280
_CAPTURE_TIMEOUT = 40
# The Live API takes realtime video in asynchronously and does not acknowledge
# it, so give a frame this long to arrive before the tool result is returned.
_FRAME_SETTLE_SECONDS = 1.5

# A frame counts as blank when almost none of its pixels are above this
# luminance (catches an all-black X11 root, including one with a cursor).
_BRIGHT_LEVEL = 24
_BLANK_RATIO = 0.004


def _image_is_blank(image: Image.Image) -> bool:
    """True for an all-black (or flat-white) frame that carries no content."""
    try:
        small = image.convert("L").resize((64, 64), Image.BILINEAR)
        histogram = small.histogram()
        total = sum(histogram)
        if not total:
            return True

        visible = sum(histogram[_BRIGHT_LEVEL:])
        if visible / total < _BLANK_RATIO:
            return True

        low, high = small.getextrema()
        if high - low <= 2 and low >= 247:  # uniform white
            return True
    except Exception:
        return False
    return False


def _grab_with_mss() -> Image.Image:
    import mss  # imported lazily so a headless box can still load the plugin

    with mss.mss() as sct:
        monitor = sct.monitors[0]  # full virtual desktop (all monitors)
        shot = sct.grab(monitor)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def _grab_with_stdout(command) -> Image.Image:
    result = subprocess.run(command, capture_output=True, timeout=25)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or b"").decode("utf-8", "ignore").strip()[:300] or "command failed")
    if not result.stdout:
        raise RuntimeError("command returned no image")
    return Image.open(io.BytesIO(result.stdout)).convert("RGB")


def _make_file_grabber(name: str, template):
    """Wraps a CLI tool that writes a PNG to a path given by {path}."""
    def grab() -> Image.Image:
        handle, path = tempfile.mkstemp(prefix=f"scarlett-{name}-", suffix=".png")
        os.close(handle)
        try:
            result = subprocess.run(
                [part.replace("{path}", path) for part in template],
                capture_output=True,
                timeout=25,
            )
            if result.returncode != 0:
                raise RuntimeError(
                    (result.stderr or b"").decode("utf-8", "ignore").strip()[:300] or "command failed"
                )
            if not os.path.exists(path) or os.path.getsize(path) == 0:
                raise RuntimeError("tool produced no file")
            image = Image.open(path)
            image.load()
            return image.convert("RGB")
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
    return grab


def _capture_backends():
    wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get(
        "XDG_SESSION_TYPE", ""
    ).lower() == "wayland"

    backends = [
        ("grim", lambda: _grab_with_stdout(["grim", "-t", "png", "-"])),
        ("gnome-screenshot", _make_file_grabber("gnome", ["gnome-screenshot", "-f", "{path}"])),
        ("spectacle", _make_file_grabber("spectacle", ["spectacle", "-b", "-n", "-o", "{path}"])),
        ("scrot", _make_file_grabber("scrot", ["scrot", "-o", "{path}"])),
        ("import", _make_file_grabber("import", ["import", "-window", "root", "{path}"])),
        ("mss", _grab_with_mss),
    ]

    if wayland:
        # Native compositor tools first; mss would read a black XWayland root.
        order = ["grim", "gnome-screenshot", "spectacle", "scrot", "import", "mss"]
    else:
        order = ["mss", "grim", "gnome-screenshot", "spectacle", "scrot", "import"]

    forced = (os.getenv("SCREENSHOT_BACKEND") or "auto").strip().lower()
    if forced and forced != "auto":
        order = [name for name in order if name == forced]

    by_name = {name: grab for name, grab in backends}
    return [(name, by_name[name]) for name in order if name in by_name]


def _grab_screen() -> Image.Image:
    """Captures the full screen. Blocking - call via to_thread().

    Every backend is tried until one returns a non-blank frame. The chosen
    backend is logged, which makes "why is my screenshot black?" trivial to
    diagnose from the backend console.
    """
    errors = []
    for name, grab in _capture_backends():
        if name in ("grim", "gnome-screenshot", "spectacle", "scrot", "import") and not shutil.which(name):
            continue
        try:
            image = grab()
        except Exception as exc:
            errors.append(f"{name}: {exc}")
            continue

        if _image_is_blank(image):
            errors.append(f"{name}: returned a blank/black frame")
            continue

        print(f"[screenshot] Captured {image.width}x{image.height} via {name}")
        return image

    detail = " | ".join(errors) if errors else "no capture backend installed"
    raise RuntimeError(
        "Could not capture a usable screenshot (" + detail + "). "
        "On Wayland install grim (Hyprland/wlroots) or check SCREENSHOT_BACKEND."
    )


def _as_jpeg_b64(image: Image.Image) -> str:
    copy = image.copy()
    copy.thumbnail([_MAX_IMAGE_EDGE, _MAX_IMAGE_EDGE])
    buffer = io.BytesIO()
    copy.save(buffer, format="JPEG", quality=80)
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


async def _screenshot_dir(ctx) -> Path:
    # Screenshots are project artifacts, so make sure we're not in 'temp'.
    await ctx.ensure_project("screenshot")
    target = Path(ctx.project_manager.get_current_project_path()) / "screenshots"
    target.mkdir(parents=True, exist_ok=True)
    return target


async def _capture_and_show(ctx):
    """Capture, save, and feed the image to the model. Returns (image, path)."""
    image = await asyncio.wait_for(asyncio.to_thread(_grab_screen), timeout=_CAPTURE_TIMEOUT)
    await asyncio.to_thread(geometry.remember, image.size)
    directory = await _screenshot_dir(ctx)
    path = directory / f"shot_{time.strftime('%Y%m%d_%H%M%S')}.png"
    await asyncio.to_thread(image.save, path, "PNG")

    # Sent straight to the session, not through out_queue: the queue is shared
    # with mic audio, so the tool result could overtake the image (or the image
    # was dropped when the queue was full).
    if ctx.session is None:
        raise RuntimeError("there is no live session to show the image to")
    data = base64.b64decode(_as_jpeg_b64(image))
    await ctx.session.send_realtime_input(video=types.Blob(data=data, mime_type="image/jpeg"))
    await asyncio.sleep(_FRAME_SETTLE_SECONDS)

    return image, path


@tool(
    name="take_screenshot",
    description=(
        "Captures the user's screen (all monitors) and shows it to you as an image. "
        "Use when the user asks 'what's on my screen?', 'look at this', or when you need "
        "visual context about an app or error. Also saves a PNG in the active project "
        "under screenshots/."
    ),
    parameters={"type": "OBJECT", "properties": {}},
)
async def take_screenshot(ctx, fc):
    try:
        image, path = await _capture_and_show(ctx)
    except Exception as exc:
        return f"I couldn't capture the screen: {exc}"

    return (
        "Screenshot captured and sent to you as an image. Positions on it use a 0-1000 "
        "grid (0,0 top-left, 1000,1000 bottom-right). "
        f"Saved in the project at '{path.name}' under screenshots/. "
        "Describe only what is visible in this newest image, not earlier screenshots "
        "or memory. If you cannot see it, say so instead of guessing."
    )


@tool(
    name="read_screen_text",
    description=(
        "Reads the exact text currently visible on the user's screen using OCR (Tesseract). "
        "Use when precise wording matters: error messages, stack traces, code, forms, receipts. "
        "Returns the recognised text, not a description of the screen."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "language": {
                "type": "STRING",
                "description": "Tesseract language code, e.g. 'eng' (default), 'fas', 'eng+fas'. Only installed language packs work.",
            }
        },
    },
)
async def read_screen_text(ctx, fc):
    if not shutil.which("tesseract"):
        return (
            "OCR isn't available: the 'tesseract' binary is not installed. "
            "Install tesseract-ocr to enable read_screen_text (take_screenshot still works)."
        )

    language = (fc.args.get("language") or "eng").strip() or "eng"
    try:
        _, path = await _capture_and_show(ctx)

        def _ocr():
            return subprocess.run(
                ["tesseract", str(path), "stdout", "-l", language],
                capture_output=True,
                text=True,
                timeout=45,
            )

        result = await asyncio.to_thread(_ocr)
    except Exception as exc:
        return f"I couldn't read the screen: {exc}"

    if result.returncode != 0:
        return f"OCR failed: {(result.stderr or 'unknown tesseract error').strip()[:400]}"

    text = (result.stdout or "").strip()
    if not text:
        return "No readable text was found on the screen. The image was still sent to you, so describe what you see instead."

    if len(text) > _MAX_TEXT_CHARS:
        text = text[:_MAX_TEXT_CHARS] + "\n...[truncated]"
    return f"Text found on screen:\n\n{text}"
