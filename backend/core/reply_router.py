"""
Reply routing for turns that did NOT start with the laptop microphone.

Scarlett normally talks over one Gemini Live session whose output is AUDIO.
A message that arrives from another channel (Telegram) goes into that same
session, so without help the answer would be spoken on the laptop speakers
and never reach the sender.  The ReplyRouter fixes that:

1. SERIALISES   - channel messages go through one queue; a message is only
                  sent to the model when the previous turn has finished.
2. SILENCES     - while a channel turn is active, model audio is NOT played
                  and NOT streamed to the frontend, and the laptop mic is not
                  streamed to the model.
3. COLLECTS     - the output transcription (text) and, for voice replies, the
                  raw audio of the turn are gathered and delivered to the
                  channel when the turn is over.
4. FOLLOWS UP   - on gemini-4-live, function calls are NON_BLOCKING by default
                  (see the Live API "Tool use" docs): the model does not wait
                  for a tool, the turn that made the call ends, and the answer
                  to the tool result comes in a NEW turn.  Every input that is
                  sent to the model on behalf of a channel (a tool response, a
                  notification from a timer / CAD / web agent) therefore
                  "arms" a route, and the next unsolicited model turn is
                  adopted by that channel instead of being spoken aloud.

How "on behalf of a channel" is known: ToolDispatcher stores the turn's origin
in the CURRENT_ORIGIN context variable while a tool handler runs.  asyncio
copies the context into every task the handler creates, so a background task
that talks to the model minutes later (timer, run_cmd, web agent) still carries
the origin.  RoutedSession wraps the Live session and reads that variable.

This module imports nothing audio/Gemini related so it can be unit-tested alone.
"""

import asyncio
import contextvars
import os
import re
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, List, Optional, Tuple


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


# Seconds without any model output / tool activity before a turn is abandoned.
IDLE_TIMEOUT = _env_float("ROUTER_IDLE_TIMEOUT", 90.0)
# After the last turn_complete wait this long for late transcript chunks.
TRANSCRIPT_GRACE = _env_float("ROUTER_TRANSCRIPT_GRACE", 1.0)
# When the model still owes a follow-up turn (we sent it a tool response),
# wait this long for it to start before giving up and sending what we have.
TOOL_SETTLE = _env_float("ROUTER_TOOL_SETTLE", 6.0)
# How long after an input sent on behalf of a channel the model's next
# unsolicited turn still belongs to that channel.
FOLLOWUP_WINDOW = _env_float("ROUTER_FOLLOWUP_WINDOW", 180.0)
# How long a queued message waits for the session / for local speech to end.
SESSION_WAIT = _env_float("ROUTER_SESSION_WAIT", 60.0)
LOCAL_BUSY_WAIT = _env_float("ROUTER_LOCAL_BUSY_WAIT", 8.0)
MAX_QUEUE = 10
# Safety cap for audio kept for a voice reply (24 kHz, 16-bit mono ~ 48 KB/s).
MAX_REPLY_AUDIO_BYTES = 24 * 1024 * 1024

INPUT_CHUNK_BYTES = 64 * 1024


@dataclass(frozen=True, eq=False)
class TurnOrigin:
    """Where a turn came from and how to talk back to it.  One object is made
    per incoming message (identity is used to match turns and tool calls)."""

    channel: str                                              # e.g. "telegram"
    send_text: Callable[[str], Awaitable[None]]               # deliver a text reply
    typing: Optional[Callable[[], Awaitable[None]]] = None    # "is typing..." indicator
    # Ask the human to approve a tool; request_id must be routed back to
    # AudioLoop.resolve_tool_confirmation().
    ask_confirmation: Optional[Callable[[str, str, dict], Awaitable[None]]] = None
    # Voice replies: called with (pcm_24khz_16bit_mono, transcript).  Raise to
    # make the router fall back to a text reply.
    send_voice: Optional[Callable[[bytes, str], Awaitable[None]]] = None
    reply_voice: bool = False
    # Deliver a file from the laptop to the human: (path, caption, send_as).
    # Raise to report a failure to the tool that asked.
    send_file: Optional[Callable[[str, str, str], Awaitable[None]]] = None


# The origin on whose behalf the current code is running (None = the laptop).
CURRENT_ORIGIN: contextvars.ContextVar = contextvars.ContextVar("scarlett_reply_origin", default=None)


@dataclass
class _Turn:
    origin: TurnOrigin
    adopted: bool = False
    buffer: list = field(default_factory=list)
    audio: list = field(default_factory=list)
    audio_bytes: int = 0
    done: asyncio.Event = field(default_factory=asyncio.Event)
    last_activity: float = field(default_factory=time.monotonic)
    last_output_at: float = 0.0
    last_complete_at: float = 0.0
    completes: int = 0
    expected_completes: int = 1     # +1 for every tool response sent (NON_BLOCKING follow-up turn)
    settling: bool = False
    finalized: bool = False
    async_tools: int = 0


@dataclass
class _Item:
    origin: TurnOrigin
    text: str
    sender_name: str
    kind: str = "text"                              # text | voice | file
    audio_pcm: Optional[bytes] = None               # 16 kHz s16le, for kind == voice
    images: Tuple = ()                              # ((bytes, mime), ...)


def _clean_name(name: str) -> str:
    name = re.sub(r"[\[\]\r\n]+", " ", name or "").strip()
    return name[:40] or "the owner"


def frame_message(origin: TurnOrigin, sender_name: str, text: str, kind: str = "text") -> str:
    """What the model sees.  The matching rules live in Scarlett's system
    prompt (CHANNELS section)."""
    who = _clean_name(sender_name)
    chan = origin.channel.title()
    if origin.reply_voice:
        reply = "Your reply is sent back as a voice message (your speech is recorded); nothing is played on the laptop."
    else:
        reply = "Your reply is delivered as a text message; nothing is played aloud."
    if kind == "voice":
        head = f"[{chan} voice message from {who}, verified owner. Their message is the audio that follows. {reply}]"
    elif kind == "file":
        head = f"[{chan} message from {who}, verified owner, with an attachment. {reply}]"
    else:
        head = f"[{chan} message from {who}, verified owner. {reply}]"
    return f"{head}\n{text}" if text else head


class ReplyRouter:
    def __init__(self, audio_loop):
        self._loop_ref = audio_loop
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=MAX_QUEUE)
        self._worker: Optional[asyncio.Task] = None
        self.current: Optional[_Turn] = None
        self._armed = None             # (origin, expires_at): who owns the next unsolicited turn
        self._tool_busy = 0
        self._local_active = False     # a voice (local) turn seems to be running

    # ------------------------------------------------------------ lifecycle

    def start(self):
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._worker_loop())

    async def stop(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.cancel()
            try:
                await worker
            except (asyncio.CancelledError, Exception):
                pass

        turn = self.current
        if turn is not None and not turn.finalized:
            await self._finalize(turn, reason="⚠️ Scarlett was stopped before the reply finished.")

        while not self._queue.empty():
            item = self._queue.get_nowait()
            await self._safe_send(item.origin, "⚠️ Scarlett was stopped; your message was not processed.")

    def status(self) -> dict:
        return {
            "running": self._worker is not None and not self._worker.done(),
            "busy": self.current is not None,
            "queued": self._queue.qsize(),
        }

    # ------------------------------------------------------ public: inbound

    def submit(self, origin: TurnOrigin, text: str, sender_name: str = "", *,
               kind: str = "text", audio_pcm: Optional[bytes] = None, images=()) -> bool:
        """Queue a channel message.  False if the router isn't running or the
        queue is full."""
        if self._worker is None or self._worker.done():
            return False
        try:
            self._queue.put_nowait(_Item(origin, text, sender_name, kind, audio_pcm, tuple(images)))
            return True
        except asyncio.QueueFull:
            return False

    # ---------------------------------------- public: hooks for the audio loop

    @property
    def mic_blocked(self) -> bool:
        """True while a channel turn is active: don't stream the laptop mic."""
        return self.current is not None

    def should_play_audio(self, data: Optional[bytes] = None) -> bool:
        """Called for every audio chunk from the model.  True = play it on the
        laptop.  For a channel turn the chunk is dropped (and kept for a voice
        reply when the sender asked for one)."""
        turn = self._turn_for_output()
        if turn is None:
            self._local_active = True
            return True
        now = time.monotonic()
        turn.last_activity = turn.last_output_at = now
        if data and turn.origin.reply_voice and turn.audio_bytes < MAX_REPLY_AUDIO_BYTES:
            turn.audio.append(data)
            turn.audio_bytes += len(data)
        return False

    def collect(self, delta: str):
        """Called for every output-transcription delta."""
        turn = self._turn_for_output()
        if turn is not None and delta:
            turn.buffer.append(delta)
            turn.last_activity = turn.last_output_at = time.monotonic()

    def on_local_speech(self):
        """The person at the laptop is talking: replies are local again."""
        if self.current is None:
            self._armed = None
            self._local_active = True

    def on_turn_complete(self):
        """Call exactly once per server turn_complete."""
        turn = self.current
        if turn is None:
            self._local_active = False
            return
        now = time.monotonic()
        turn.completes += 1
        turn.last_complete_at = now
        turn.last_activity = now
        if not turn.settling:
            turn.settling = True
            asyncio.create_task(self._settle(turn))

    def abort(self, reason: str):
        """Connection lost / session stopped: tell the channel, free the mic."""
        turn = self.current
        if turn is not None and not turn.finalized:
            asyncio.create_task(self._finalize(turn, reason=reason))

    # ----------------------------------- public: hooks for dispatcher/session

    def tool_started(self):
        self._tool_busy += 1
        if self.current is not None:
            self.current.last_activity = time.monotonic()

    def tool_finished(self):
        self._tool_busy = max(0, self._tool_busy - 1)
        if self.current is not None:
            self.current.last_activity = time.monotonic()

    def note_async_tool(self):
        """A tool returned None (it reports back later)."""
        if self.current is not None:
            self.current.async_tools += 1

    def active_origin(self) -> Optional[TurnOrigin]:
        """Channel a tool confirmation prompt should go to (None = laptop UI)."""
        if self.current is not None:
            return self.current.origin
        return self._armed_origin()

    def arm_from_context(self):
        """An input is being sent to the model by code that carries a channel
        origin: the model's next unsolicited turn belongs to that channel."""
        origin = CURRENT_ORIGIN.get()
        if origin is not None:
            self._arm(origin)

    def on_tool_response_sent(self):
        """A FunctionResponse is being sent to the model."""
        origin = CURRENT_ORIGIN.get()
        cur = self.current
        if origin is None and cur is not None:
            origin = cur.origin          # sent by the receive loop for this very turn
        if origin is None:
            return
        if cur is not None and cur.origin is origin:
            cur.expected_completes += 1  # NON_BLOCKING: the response starts a new turn
        self._arm(origin)

    # ------------------------------------------------------------ internals

    def _arm(self, origin: TurnOrigin):
        self._armed = (origin, time.monotonic() + FOLLOWUP_WINDOW)

    def _armed_origin(self) -> Optional[TurnOrigin]:
        if self._armed and time.monotonic() < self._armed[1]:
            return self._armed[0]
        self._armed = None
        return None

    def _turn_for_output(self) -> Optional[_Turn]:
        if self.current is not None:
            return self.current
        origin = self._armed_origin()
        if origin is None:
            return None
        turn = _Turn(origin=origin, adopted=True)
        self.current = turn
        self._armed = None                      # consumed; a new tool/notify re-arms
        asyncio.create_task(self._monitor_adopted(turn))
        return turn

    async def _monitor_adopted(self, turn: _Turn):
        typing = asyncio.create_task(self._typing_loop(turn))
        try:
            await self._wait_turn(turn)
        finally:
            typing.cancel()

    async def _worker_loop(self):
        while True:
            item = await self._queue.get()
            try:
                await self._run_item(item)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # never let one bad message kill the worker
                print(f"[ROUTER] Error while handling a message: {exc}")
                await self._safe_send(item.origin, f"⚠️ Internal error: {exc}")

    async def _wait_ready(self) -> bool:
        loop = self._loop_ref
        started = time.monotonic()
        while True:
            waited = time.monotonic() - started
            session_ok = getattr(loop, "session", None) is not None
            idle = self.current is None
            local_ok = (not self._local_active) or waited > LOCAL_BUSY_WAIT
            if session_ok and idle and local_ok:
                return True
            if waited > SESSION_WAIT:
                return session_ok and idle
            await asyncio.sleep(0.2)

    async def _run_item(self, item: _Item):
        loop = self._loop_ref
        origin = item.origin

        if not await self._wait_ready():
            await self._safe_send(
                origin,
                "⚠️ Scarlett's session isn't ready (still connecting, or busy). "
                "Please try again in a moment.",
            )
            return

        turn = _Turn(origin=origin)
        self.current = turn
        self._armed = None

        # Make the exchange visible everywhere a voice turn would be.
        try:
            loop.flush_chat()
            if item.kind == "voice":
                # The model's input transcription logs what was actually said.
                loop.emit("transcription", {"sender": "User", "text": "[Telegram voice message] "})
            else:
                loop._record_chat("User", item.text)
                loop.emit("transcription", {"sender": "User", "text": f"[Telegram] {item.text}"})
        except Exception as exc:
            print(f"[ROUTER] Could not log channel message: {exc}")

        typing = asyncio.create_task(self._typing_loop(turn))
        try:
            try:
                await self._send_to_model(item)
            except Exception as exc:
                await self._finalize(turn, reason=f"⚠️ Could not reach Gemini: {exc}")
                return
            await self._wait_turn(turn)
        finally:
            typing.cancel()

    async def _send_to_model(self, item: _Item):
        session = self._loop_ref.session
        framed = frame_message(item.origin, item.sender_name, item.text, item.kind)

        # Images go in first so the text that follows can refer to them.
        for data, mime in item.images:
            await session.send_realtime_input(video={"data": data, "mime_type": mime})

        if item.kind == "voice" and item.audio_pcm:
            # Context first (not a complete turn), then the recorded audio, then
            # audio_stream_end so the model answers right away instead of waiting
            # for server-side silence detection (Live API "Hybrid VAD").
            await session.send(input=framed, end_of_turn=False)
            pcm = item.audio_pcm
            for i in range(0, len(pcm), INPUT_CHUNK_BYTES):
                await session.send_realtime_input(
                    audio={"data": pcm[i:i + INPUT_CHUNK_BYTES], "mime_type": "audio/pcm;rate=16000"}
                )
            await session.send_realtime_input(audio_stream_end=True)
        else:
            await session.send(input=framed, end_of_turn=True)

    async def _wait_turn(self, turn: _Turn):
        while not turn.done.is_set():
            try:
                await asyncio.wait_for(turn.done.wait(), 1.0)
            except asyncio.TimeoutError:
                pass
            idle_for = time.monotonic() - turn.last_activity
            if self._tool_busy == 0 and idle_for > IDLE_TIMEOUT:
                await self._finalize(turn, reason="⚠️ Timed out waiting for Scarlett's reply.")
                return

    async def _settle(self, turn: _Turn):
        """After a turn_complete, decide when the reply is really finished.

        - normal turn:            quiet for TRANSCRIPT_GRACE (late transcript chunks)
        - tool response pending:  the model still owes a follow-up turn
                                  (NON_BLOCKING), so wait up to TOOL_SETTLE for it
        - output after the last turn_complete: wait for that turn to complete
        """
        while not turn.finalized:
            now = time.monotonic()
            if self._tool_busy > 0:
                await asyncio.sleep(0.1)
                continue
            if turn.last_output_at > turn.last_complete_at:       # a turn is still streaming
                if now - turn.last_activity > IDLE_TIMEOUT:
                    break
            else:
                quiet = now - max(turn.last_output_at, turn.last_complete_at)
                needed = TRANSCRIPT_GRACE if turn.completes >= turn.expected_completes else TOOL_SETTLE
                if quiet >= needed:
                    break
            await asyncio.sleep(0.1)
        await self._finalize(turn)

    async def _typing_loop(self, turn: _Turn):
        if turn.origin.typing is None:
            return
        try:
            while not turn.done.is_set():
                try:
                    await turn.origin.typing()
                except Exception:
                    pass
                await asyncio.sleep(4)
        except asyncio.CancelledError:
            pass

    async def _finalize(self, turn: _Turn, reason: Optional[str] = None):
        if turn.finalized:
            return
        turn.finalized = True

        text = "".join(turn.buffer).strip()
        pcm = b"".join(turn.audio)

        if reason is None:
            if text or pcm:
                message = text
            elif turn.async_tools:
                message = "⏳ Working on it - I'll message you when it's done."
                pcm = b""
            else:
                message = ("(Scarlett ended the turn without a reply - it may have "
                           "been interrupted. Please try again.)")
        else:
            message = f"{text}\n\n{reason}" if text else reason
            pcm = b""                                  # errors are always text

        if self.current is turn:
            self.current = None
        self._local_active = False

        try:
            delivered = False
            if pcm and turn.origin.reply_voice and turn.origin.send_voice is not None:
                try:
                    await asyncio.wait_for(turn.origin.send_voice(pcm, text), 120)
                    delivered = True
                except Exception as exc:
                    print(f"[ROUTER] Voice reply failed ({exc}); falling back to text.")
            if not delivered:
                await self._safe_send(turn.origin, message or "(empty reply)")
        finally:
            turn.done.set()

    async def _safe_send(self, origin: TurnOrigin, text: str):
        try:
            await asyncio.wait_for(origin.send_text(text), 30)
        except Exception as exc:
            print(f"[ROUTER] Could not deliver reply to {origin.channel}: {exc}")


class RoutedSession:
    """Thin proxy around the Live API session object.

    It forwards everything unchanged, but tells the router when an input that
    can start a model turn is sent on behalf of a channel, so that the model's
    answer is routed back to that channel instead of the laptop speakers."""

    def __init__(self, inner, router: ReplyRouter):
        self._inner = inner
        self._router = router

    def __getattr__(self, name):
        return getattr(self._inner, name)

    async def send(self, *args, **kwargs):
        self._router.arm_from_context()
        return await self._inner.send(*args, **kwargs)

    async def send_client_content(self, *args, **kwargs):
        self._router.arm_from_context()
        return await self._inner.send_client_content(*args, **kwargs)

    async def send_tool_response(self, *args, **kwargs):
        self._router.on_tool_response_sent()
        return await self._inner.send_tool_response(*args, **kwargs)

    async def send_realtime_input(self, *args, **kwargs):
        if kwargs.get("text") is not None:
            self._router.arm_from_context()
        return await self._inner.send_realtime_input(*args, **kwargs)
