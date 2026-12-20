"""
Audio input/output for AudioLoop, split out of Scarlett.py.

This is a mixin (not a standalone class) because it's tightly coupled to
AudioLoop's shared runtime state (self.session, self.out_queue,
self.audio_in_queue, self.paused, VAD state, etc). Splitting it into a truly
independent class would mean threading all of that state through a second
object — a bigger, riskier rewrite. This is the pragmatic first step:
same behaviour, physically separate file, one clear responsibility.
"""

import asyncio
import base64
import math
import struct
import sys
import time

from google.genai import types

from .audio_config import FORMAT, CHANNELS, SEND_SAMPLE_RATE, RECEIVE_SAMPLE_RATE, CHUNK_SIZE, pya

# VAD (voice activity detection) tuning
VAD_THRESHOLD = 400        # Adjust based on mic sensitivity (lower = more sensitive)
SILENCE_DURATION = 0.5     # Seconds of silence before considering the user "done speaking"

# How many consecutive read failures we tolerate before giving up and telling the UI.
MAX_CONSECUTIVE_READ_ERRORS = 20


class AudioIOMixin:
    def clear_audio_queue(self):
        """Clears the queue of pending audio chunks to stop playback immediately."""
        try:
            count = 0
            while not self.audio_in_queue.empty():
                self.audio_in_queue.get_nowait()
                count += 1
            if count > 0:
                print(f"[scarlett DEBUG] [AUDIO] Cleared {count} chunks from playback queue due to interruption.")
        except Exception as e:
            print(f"[scarlett DEBUG] [ERR] Failed to clear audio queue: {e}")

    async def send_frame(self, frame_data):
        if isinstance(frame_data, bytes):
            b64_data = base64.b64encode(frame_data).decode('utf-8')
        else:
            b64_data = frame_data

        # Store as the designated "next frame to send"; listen_audio pulls it.
        self._latest_image_payload = {"mime_type": "image/jpeg", "data": b64_data}

    async def send_realtime(self):
        """Streams mic audio / video frames to Gemini Live via send_realtime_input()."""
        while True:
            msg = await self.out_queue.get()
            mime = msg.get("mime_type", "")
            data = msg["data"]

            try:
                if mime.startswith("audio/"):
                    await self.session.send_realtime_input(
                        audio=types.Blob(data=data, mime_type=f"audio/pcm;rate={SEND_SAMPLE_RATE}")
                    )
                elif mime.startswith("image/"):
                    if isinstance(data, str):  # send_frame() stores base64 text
                        data = base64.b64decode(data)
                    await self.session.send_realtime_input(
                        video=types.Blob(data=data, mime_type=mime)
                    )
            except Exception as e:
                print(f"[scarlett] [ERR] Failed to send realtime input: {e}")
                raise

    def _resolve_input_device_index(self):
        """Resolves the mic to use: by name only. The numeric device_index
        coming from the frontend is a browser enumerateDevices() position,
        not a PyAudio device index — the two numbering schemes are unrelated,
        so input_device_index is intentionally never used to open the stream."""
        name = (self.input_device_name or "").strip()

        if name:
            print(f"[scarlett] Attempting to find input device matching: '{name}'")
            count = pya.get_device_count()
            for i in range(count):
                try:
                    info = pya.get_device_info_by_index(i)
                    if info['maxInputChannels'] > 0:
                        dev_name = info.get('name', '')
                        if name.lower() == dev_name.lower():
                            print(f"[scarlett] Resolved input device '{name}' to index {i} ({dev_name})")
                            return i
                except Exception:
                    continue
            print(f"[scarlett] Could not find exact match for '{name}'. Using system default.")
        else:
            print("[scarlett] No usable device name provided. Using system default.")

        return None

    def _candidate_input_indices(self):
        """Ordered list of PyAudio input devices to try opening.

        1. The device the user picked in the UI (exact name match), if any.
        2. On Linux: the sound servers (pipewire, pulse, default). Raw ALSA
           'hw:' devices usually reject 16 kHz ('Invalid sample rate') or are
           busy because Electron already holds the mic; the sound servers
           resample and can be shared.
        3. PortAudio's own default input device.
        """
        candidates = []

        resolved = self._resolve_input_device_index()
        if resolved is not None:
            candidates.append(resolved)

        if sys.platform.startswith("linux"):
            for wanted in ("pipewire", "pulse", "default"):
                for i in range(pya.get_device_count()):
                    try:
                        info = pya.get_device_info_by_index(i)
                    except Exception:
                        continue
                    if info.get("maxInputChannels", 0) > 0 and info.get("name", "").lower() == wanted:
                        candidates.append(i)

        try:
            candidates.append(pya.get_default_input_device_info()["index"])
        except Exception as e:
            print(f"[scarlett] [WARN] No default input device from PortAudio: {e}")

        # De-duplicate while preserving order.
        seen = set()
        ordered = []
        for c in candidates:
            if c not in seen:
                seen.add(c)
                ordered.append(c)
        return ordered

    async def listen_audio(self):
        stream = None

        for idx in self._candidate_input_indices():
            try:
                stream = await asyncio.to_thread(
                    pya.open,
                    format=FORMAT,
                    channels=CHANNELS,
                    rate=SEND_SAMPLE_RATE,
                    input=True,
                    input_device_index=idx,
                    frames_per_buffer=CHUNK_SIZE,
                )
                print(f"[scarlett] Using input device index {idx}")
                break
            except OSError as e:
                print(f"[scarlett] [WARN] Could not open input device {idx}: {e}")

        if stream is None:
            print("[scarlett] [ERR] No usable microphone found. Audio input is disabled.")
            self.emit("error", {"msg": "Microphone could not be opened. Check the server log."})
            return

        self.audio_stream = stream

        kwargs = {"exception_on_overflow": False} if __debug__ else {}
        consecutive_errors = 0

        while True:
            # Also idle while a Telegram turn is being answered: nobody is
            # talking, and room noise would otherwise interrupt the reply.
            router = getattr(self, "router", None)
            if self.paused or (router is not None and router.mic_blocked):
                await asyncio.sleep(0.1)
                continue

            try:
                data = await asyncio.to_thread(self.audio_stream.read, CHUNK_SIZE, **kwargs)
                consecutive_errors = 0

                if self.out_queue:
                    await self.out_queue.put({"data": data, "mime_type": "audio/pcm"})

                await self._run_vad(data)

            except Exception as e:
                consecutive_errors += 1
                print(f"Error reading audio: {e}")
                if consecutive_errors >= MAX_CONSECUTIVE_READ_ERRORS:
                    print("[scarlett] [ERR] Too many consecutive audio read errors. Stopping audio input.")
                    self.emit("error", {"msg": "Microphone stopped responding. Toggle power to restart."})
                    return
                await asyncio.sleep(0.1)

    async def _run_vad(self, data):
        """Simple RMS-based voice activity detection: sends one video frame
        the moment speech starts, and resets state after a period of silence."""
        count = len(data) // 2
        if count > 0:
            shorts = struct.unpack(f"<{count}h", data)
            sum_squares = sum(s ** 2 for s in shorts)
            rms = int(math.sqrt(sum_squares / count))
        else:
            rms = 0

        if rms > VAD_THRESHOLD:
            self._silence_start_time = None

            if not self._is_speaking:
                self._is_speaking = True
                print(f"[scarlett DEBUG] [VAD] Speech Detected (RMS: {rms}). Sending Video Frame.")
                if self._latest_image_payload and self.out_queue:
                    await self.out_queue.put(self._latest_image_payload)
                else:
                    print("[scarlett DEBUG] [VAD] No video frame available to send.")
        else:
            if self._is_speaking:
                if self._silence_start_time is None:
                    self._silence_start_time = time.time()
                elif time.time() - self._silence_start_time > SILENCE_DURATION:
                    print("[scarlett DEBUG] [VAD] Silence detected. Resetting speech state.")
                    self._is_speaking = False
                    self._silence_start_time = None

    async def play_audio(self):
        stream = await asyncio.to_thread(
            pya.open,
            format=FORMAT,
            channels=CHANNELS,
            rate=RECEIVE_SAMPLE_RATE,
            output=True,
            output_device_index=self.output_device_index,
        )
        while True:
            bytestream = await self.audio_in_queue.get()
            self.emit("audio_data", {"data": list(bytestream)})
            await asyncio.to_thread(stream.write, bytestream)