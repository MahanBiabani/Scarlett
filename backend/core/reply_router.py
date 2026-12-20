"""
Reply routing for turns that did NOT start with the laptop microphone.

Scarlett normally talks over one Gemini Live session whose output is AUDIO.
A message that arrives from another channel (Telegram) goes into that same
session, so without help the answer would be spoken on the laptop speakers
and never reach the sender.  The ReplyRouter fixes that in four ways:

1. SERIALISES   - channel messages go through one queue; a message is only
                  sent to the model when the previous turn has finished, so
                  two turns can never mix their transcripts.
2. SILENCES     - while a channel turn is active, audio chunks are dropped
                  (not queued for playback, not emitted to the frontend) and
                  the laptop mic is not streamed to the model.
3. COLLECTS     - the model's output transcription for that turn is gathered
                  and, when the turn completes, delivered to the channel as
                  text (the origin decides how: chunking, API calls, ...).
4. FOLLOWS UP   - tools that return later (run_cmd, CAD, web agent) make the
                  model speak in a *new* turn.  If the tool was started from a
                  channel turn, that follow-up turn is adopted by the same
                  channel for ROUTER_ASYNC_TTL seconds instead of being read
                  out loud to an empty room.

This module deliberately imports nothing audio/Gemini related, so it can be
unit-tested on its own.
"""

import asyncio
import os
import re
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


# Seconds without any model output / tool activity before a turn is abandoned.
IDLE_TIMEOUT = _env_float("ROUTER_IDLE_TIMEOUT", 90.0)
# Output transcription can arrive slightly after turn_complete; wait a moment.
TRANSCRIPT_GRACE = _env_float("ROUTER_TRANSCRIPT_GRACE", 1.0)
# How long after a channel turn started an async tool its late results are
# still sent to that channel.
ASYNC_ROUTE_TTL = _env_float("ROUTER_ASYNC_TTL", 300.0)
# How long a queued message waits for the session / for local speech to end.
SESSION_WAIT = _env_float("ROUTER_SESSION_WAIT", 60.0)
LOCAL_BUSY_WAIT = _env_float("ROUTER_LOCAL_BUSY_WAIT", 8.0)
MAX_QUEUE = 10


@dataclass(frozen=True)
class TurnOrigin:
    """Where a turn came from and how to talk back to it."""

    channel: str                                              # e.g. "telegram"
    send_text: Callable[[str], Awaitable[None]]               # deliver a reply
    typing: Optional[Callable[[], Awaitable[None]]] = None    # "is typing..."
    # Ask the human to approve a tool; must show request_id so the answer can
    # be routed back to AudioLoop.resolve_tool_confirmation().
    ask_confirmation: Optional[Callable[[str, str, dict], Awaitable[None]]] = None


@dataclass
class _Turn:
    origin: TurnOrigin
    adopted: bool = False
    buffer: list = field(default_factory=list)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    last_activity: float = field(default_factory=time.monotonic)
    completing: bool = False
    finalized: bool = False
    async_tools: int = 0


@dataclass
class _Item:
    origin: TurnOrigin
    text: str
    sender_name: str


def _clean_name(name: str) -> str:
    name = re.sub(r"[\[\]\r\n]+", " ", name or "").strip()
    return name[:40] or "the owner"


def frame_message(origin: TurnOrigin, sender_name: str, text: str) -> str:
    """What the model sees.  The matching rules live in Scarlett's system
    prompt (CHANNELS section)."""
    return (
        f"[{origin.channel.title()} message from {_clean_name(sender_name)}, "
        f"verified owner. Your reply is delivered as a text message; "
        f"nothing is played aloud.]\n{text}"
    )


class ReplyRouter:
    def __init__(self, audio_loop):
        self._loop_ref = audio_loop
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=MAX_QUEUE)
        self._worker: Optional[asyncio.Task] = None
        self.current: Optional[_Turn] = None
        self._sticky = None            # (origin, expires_at) for async follow-ups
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
            await self._finalize(
                turn, reason="⚠️ Scarlett was stopped before the reply finished."
            )

        while not self._queue.empty():
            item = self._queue.get_nowait()
            await self._safe_send(
                item.origin, "⚠️ Scarlett was stopped; your message was not processed."
            )

    def status(self) -> dict:
        return {
            "running": self._worker is not None and not self._worker.done(),
            "busy": self.current is not None,
            "queued": self._queue.qsize(),
        }

    # ------------------------------------------------------ public: inbound

    def submit(self, origin: TurnOrigin, text: str, sender_name: str = "") -> bool:
        """Queue a channel message.  False if the router isn't running or the
        queue is full."""
        if self._worker is None or self._worker.done():
            return False
        try:
            self._queue.put_nowait(_Item(origin, text, sender_name))
            return True
        except asyncio.QueueFull:
            return False

    # ---------------------------------------- public: hooks for the audio loop

    @property
    def mic_blocked(self) -> bool:
        """True while a channel turn is active: don't stream the laptop mic
        (ambient noise would interrupt the reply, and nobody is talking)."""
        return self.current is not None

    def should_play_audio(self) -> bool:
        """Called for every audio chunk from the model."""
        turn = self._turn_for_output()
        if turn is None:
            self._local_active = True
            return True
        turn.last_activity = time.monotonic()
        return False

    def collect(self, delta: str):
        """Called for every output-transcription delta."""
        turn = self._turn_for_output()
        if turn is not None and delta:
            turn.buffer.append(delta)
            turn.last_activity = time.monotonic()

    def on_local_speech(self):
        """The person at the laptop is talking: replies are local again."""
        if self.current is None:
            self._sticky = None
            self._local_active = True

    def on_turn_complete(self):
        """Safe to call more than once per turn."""
        turn = self.current
        if turn is None:
            self._local_active = False
            return
        if turn.completing:
            return
        turn.completing = True
        asyncio.create_task(self._finalize(turn))

    def abort(self, reason: str):
        """Connection lost / session stopped: tell the channel, free the mic."""
        turn = self.current
        if turn is not None and not turn.finalized:
            asyncio.create_task(self._finalize(turn, reason=reason))

    # ------------------------------------- public: hooks for the dispatcher

    def tool_started(self):
        self._tool_busy += 1
        if self.current is not None:
            self.current.last_activity = time.monotonic()

    def tool_finished(self):
        self._tool_busy = max(0, self._tool_busy - 1)
        if self.current is not None:
            self.current.last_activity = time.monotonic()

    def note_async_tool(self):
        """A tool returned None (it will report back later).  Remember which
        channel asked for it."""
        turn = self.current
        if turn is None:
            return
        turn.async_tools += 1
        self._sticky = (turn.origin, time.monotonic() + ASYNC_ROUTE_TTL)

    def active_origin(self) -> Optional[TurnOrigin]:
        """Channel that a tool confirmation prompt should go to (None = the
        laptop UI)."""
        if self.current is not None:
            return self.current.origin
        if self._sticky and time.monotonic() < self._sticky[1]:
            return self._sticky[0]
        return None

    # ------------------------------------------------------------ internals

    def _turn_for_output(self) -> Optional[_Turn]:
        if self.current is not None:
            return self.current
        sticky = self._sticky
        if sticky and time.monotonic() < sticky[1]:
            origin = sticky[0]
            turn = _Turn(origin=origin, adopted=True)
            self.current = turn
            self._sticky = (origin, time.monotonic() + ASYNC_ROUTE_TTL)
            asyncio.create_task(self._monitor_adopted(turn))
            return turn
        self._sticky = None
        return None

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
        self._sticky = None

        # Make the exchange visible everywhere a voice turn would be.
        try:
            loop.flush_chat()
            loop._record_chat("User", item.text)
            loop.emit("transcription", {"sender": "User", "text": f"[Telegram] {item.text}"})
        except Exception as exc:
            print(f"[ROUTER] Could not log channel message: {exc}")

        typing = asyncio.create_task(self._typing_loop(turn))
        try:
            try:
                await loop.session.send(
                    input=frame_message(origin, item.sender_name, item.text),
                    end_of_turn=True,
                )
            except Exception as exc:
                await self._finalize(turn, reason=f"⚠️ Could not reach Gemini: {exc}")
                return
            await self._wait_turn(turn)
        finally:
            typing.cancel()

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

        if reason is None:
            # Late output-transcription chunks may still arrive; current stays
            # set during the grace period so they are collected, not spoken.
            await asyncio.sleep(TRANSCRIPT_GRACE)
            text = "".join(turn.buffer).strip()
            if text:
                message = text
            elif turn.async_tools:
                message = "⏳ Working on it - I'll message you when it's done."
            else:
                message = (
                    "(Scarlett ended the turn without a text reply - it may have "
                    "been interrupted. Please try again.)"
                )
        else:
            partial = "".join(turn.buffer).strip()
            message = f"{partial}\n\n{reason}" if partial else reason

        if self.current is turn:
            self.current = None
        self._local_active = False

        await self._safe_send(turn.origin, message)
        turn.done.set()

    async def _safe_send(self, origin: TurnOrigin, text: str):
        try:
            await asyncio.wait_for(origin.send_text(text), 30)
        except Exception as exc:
            print(f"[ROUTER] Could not deliver reply to {origin.channel}: {exc}")
