"""
Password approvals for tools that ask for confirmation on Telegram.

Without a password the bot shows Approve / Deny buttons.  With
TELEGRAM_APPROVAL_PASSWORD set, a request is approved only when the owner
types the password in the chat:

    Scarlett wants to use: run_cmd ...        [Deny]
    -> owner types the password
    -> the message is deleted, checked here, and the tool runs (or not)

The password message is consumed in handlers.py BEFORE the normal
"telegram.message" event, so it never reaches Gemini, the chat log or the
memory plugin.  This module holds only the state and the rules; it imports
nothing from aiogram so it can be tested alone.
"""

import hmac
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

OK = "ok"
WRONG = "wrong"
LOCKED = "locked"
NO_PENDING = "no_pending"


@dataclass
class _Pending:
    request_id: str
    expires_at: float
    message_id: Optional[int] = None
    text: str = ""


@dataclass(frozen=True)
class Verdict:
    status: str                              # OK | WRONG | LOCKED | NO_PENDING
    target: Optional[_Pending] = None        # the request this attempt answered
    attempts_left: int = 0
    dropped: Tuple[_Pending, ...] = ()       # requests denied by a lockout


@dataclass
class _ChatState:
    pending: List[_Pending] = field(default_factory=list)
    failures: int = 0
    locked_until: float = 0.0


class ApprovalGate:
    def __init__(self, password: str = "", *, max_attempts: int = 3,
                 lockout_seconds: float = 300.0, ttl: float = 300.0,
                 clock=time.monotonic):
        self._password = (password or "").strip()
        self.max_attempts = max(1, int(max_attempts))
        self.lockout_seconds = float(lockout_seconds)
        self.ttl = float(ttl)
        self._clock = clock
        self._chats: Dict[int, _ChatState] = {}

    # ------------------------------------------------------------- queries

    @property
    def enabled(self) -> bool:
        return bool(self._password)

    def _state(self, chat_id: int) -> _ChatState:
        return self._chats.setdefault(chat_id, _ChatState())

    def _prune(self, state: _ChatState):
        now = self._clock()
        state.pending = [p for p in state.pending if p.expires_at > now]

    def locked_for(self, chat_id: int) -> float:
        """Seconds of lockout left for this chat (0 = not locked)."""
        state = self._chats.get(chat_id)
        if state is None:
            return 0.0
        return max(0.0, state.locked_until - self._clock())

    def pending(self, chat_id: int) -> Optional[_Pending]:
        """The request the next typed message answers (the oldest live one)."""
        state = self._chats.get(chat_id)
        if state is None:
            return None
        self._prune(state)
        return state.pending[0] if state.pending else None

    # ------------------------------------------------------------ mutation

    def begin(self, chat_id: int, request_id: str) -> bool:
        """Register a request that waits for the password.  False while the
        chat is locked out (the caller must then deny the request)."""
        if self.locked_for(chat_id) > 0:
            return False
        state = self._state(chat_id)
        self._prune(state)
        state.pending.append(_Pending(request_id, self._clock() + self.ttl))
        return True

    def attach_prompt(self, request_id: str, message_id: int, text: str):
        """Remember the prompt message so it can be edited once answered."""
        for state in self._chats.values():
            for p in state.pending:
                if p.request_id == request_id:
                    p.message_id, p.text = message_id, text
                    return

    def drop(self, request_id: str):
        """The request was answered some other way (Deny button, timeout)."""
        for state in self._chats.values():
            state.pending = [p for p in state.pending if p.request_id != request_id]

    def clear(self, chat_id: int):
        state = self._chats.get(chat_id)
        if state is not None:
            state.pending.clear()

    def verify(self, chat_id: int, attempt: str) -> Verdict:
        """Check a typed message against the password for the oldest pending
        request of this chat."""
        if not self.enabled:
            return Verdict(NO_PENDING)
        state = self._chats.get(chat_id)
        if state is None:
            return Verdict(NO_PENDING)
        self._prune(state)
        if not state.pending:
            return Verdict(NO_PENDING)

        if self.locked_for(chat_id) > 0:
            dropped = tuple(state.pending)
            state.pending.clear()
            return Verdict(LOCKED, dropped=dropped)

        target = state.pending[0]
        given = (attempt or "").strip().encode("utf-8")
        expected = self._password.encode("utf-8")
        if hmac.compare_digest(given, expected):
            state.pending.pop(0)
            state.failures = 0
            return Verdict(OK, target=target)

        state.failures += 1
        if state.failures >= self.max_attempts:
            dropped = tuple(state.pending)
            state.pending.clear()
            state.failures = 0
            state.locked_until = self._clock() + self.lockout_seconds
            return Verdict(LOCKED, target=target, dropped=dropped)
        return Verdict(
            WRONG, target=target,
            attempts_left=self.max_attempts - state.failures,
        )
