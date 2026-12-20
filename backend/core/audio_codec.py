"""
Audio conversion for the Telegram bridge.  No pyaudio / Gemini imports.

  Telegram voice note (OGG/Opus)  --decode_to_pcm16k-->  raw PCM for the Live API
  Live API audio (PCM 16-bit, 24 kHz, mono) --encode_voice--> OGG/Opus voice note

Per the Live API docs, input audio is raw little-endian 16-bit PCM (16 kHz is
native; other rates are resampled if the MIME type says so) and output audio
is always 24 kHz.

Both directions use ffmpeg.  It is looked up, in order, at:
  1. the FFMPEG_PATH environment variable
  2. `ffmpeg` on PATH
  3. the static binary shipped by the `imageio-ffmpeg` package
     (pip install imageio-ffmpeg  - the easiest option on Windows)
"""

import asyncio
import io
import os
import shutil
import subprocess
import wave
from dataclasses import dataclass
from typing import Optional

INPUT_RATE = 16000      # what we feed the Live API
OUTPUT_RATE = 24000     # what the Live API sends back

_MAX_PCM_IN = 64 * 1024 * 1024


class CodecUnavailable(RuntimeError):
    """ffmpeg could not be found."""


class CodecError(RuntimeError):
    """ffmpeg ran but failed (corrupt file, unsupported codec, ...)."""


FFMPEG_HELP = (
    "ffmpeg was not found. Install it (https://ffmpeg.org) and add it to PATH, "
    "or simply run:  pip install imageio-ffmpeg"
)


def find_ffmpeg() -> Optional[str]:
    env = os.getenv("FFMPEG_PATH")
    if env and os.path.exists(env):
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return None


def _run_ffmpeg_blocking(args, data: bytes, timeout: float) -> bytes:
    exe = find_ffmpeg()
    if exe is None:
        raise CodecUnavailable(FFMPEG_HELP)
    kwargs = {}
    if os.name == "nt":  # don't flash a console window
        kwargs["creationflags"] = 0x08000000
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-loglevel", "error", *args],
            input=data, capture_output=True, timeout=timeout, **kwargs,
        )
    except subprocess.TimeoutExpired as exc:
        raise CodecError("ffmpeg timed out") from exc
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", "replace").strip()[-300:]
        raise CodecError(f"ffmpeg failed: {err or 'no output'}")
    return proc.stdout


async def decode_to_pcm16k(data: bytes, timeout: float = 60.0) -> bytes:
    """Any audio container ffmpeg understands -> mono s16le PCM at 16 kHz."""
    pcm = await asyncio.to_thread(
        _run_ffmpeg_blocking,
        ["-i", "pipe:0", "-vn", "-f", "s16le", "-acodec", "pcm_s16le",
         "-ac", "1", "-ar", str(INPUT_RATE), "pipe:1"],
        data, timeout,
    )
    if len(pcm) > _MAX_PCM_IN:
        raise CodecError("audio is too long")
    return pcm


@dataclass
class VoiceFile:
    data: bytes
    filename: str
    duration: int          # seconds, rounded up
    as_voice: bool         # True: OGG/Opus voice note.  False: plain file (WAV)


def pcm_duration_seconds(pcm: bytes, rate: int = OUTPUT_RATE) -> int:
    return max(1, -(-len(pcm) // (2 * rate)))


def _pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


async def encode_voice(pcm24k: bytes, basename: str = "scarlett", timeout: float = 60.0) -> VoiceFile:
    """PCM (16-bit, 24 kHz, mono) -> Telegram voice note.

    Telegram only shows a playable voice message for OGG/Opus.  If ffmpeg is
    missing we still return something usable: a WAV file (sent as a document)."""
    duration = pcm_duration_seconds(pcm24k)
    try:
        ogg = await asyncio.to_thread(
            _run_ffmpeg_blocking,
            ["-f", "s16le", "-ar", str(OUTPUT_RATE), "-ac", "1", "-i", "pipe:0",
             "-c:a", "libopus", "-b:a", "32k", "-application", "voip", "-f", "ogg", "pipe:1"],
            pcm24k, timeout,
        )
        return VoiceFile(ogg, f"{basename}.ogg", duration, as_voice=True)
    except (CodecUnavailable, CodecError) as exc:
        print(f"[codec] Could not make an OGG/Opus voice note ({exc}); falling back to WAV.")
        return VoiceFile(_pcm_to_wav(pcm24k, OUTPUT_RATE), f"{basename}.wav", duration, as_voice=False)
