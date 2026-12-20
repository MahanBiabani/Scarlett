"""Password approvals + file sending for the Telegram bridge (no network)."""
import datetime
import os

import pytest
from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendPhoto
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from integrations.telegram_bot import approvals
from integrations.telegram_bot.approvals import ApprovalGate
from integrations.telegram_bot.handlers import create_router
from integrations.telegram_bot.sender import ApprovalsLocked, TelegramSender

OWNER = 7
TOKEN = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcd"


class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


# ----------------------------------------------------------------- the gate

def test_gate_disabled_without_password():
    gate = ApprovalGate("")
    assert not gate.enabled
    assert gate.verify(1, "x").status == approvals.NO_PENDING


def test_correct_password_approves_oldest_request():
    gate = ApprovalGate("s3cret pass")
    assert gate.begin(1, "r1") and gate.begin(1, "r2")
    v = gate.verify(1, "  s3cret pass ")
    assert v.status == approvals.OK and v.target.request_id == "r1"
    assert gate.pending(1).request_id == "r2"


def test_wrong_passwords_lock_out_and_deny_everything():
    clock = Clock()
    gate = ApprovalGate("right", max_attempts=3, lockout_seconds=60, clock=clock)
    gate.begin(1, "r1"); gate.begin(1, "r2")
    assert gate.verify(1, "a").status == approvals.WRONG
    assert gate.verify(1, "b").attempts_left == 1
    v = gate.verify(1, "c")
    assert v.status == approvals.LOCKED
    assert [p.request_id for p in v.dropped] == ["r1", "r2"]
    assert gate.pending(1) is None
    assert not gate.begin(1, "r3")                 # locked
    clock.t += 61
    assert gate.begin(1, "r3")                     # lock expired
    assert gate.verify(1, "right").status == approvals.OK


def test_requests_expire_and_other_chats_are_separate():
    clock = Clock()
    gate = ApprovalGate("pw", ttl=10, clock=clock)
    gate.begin(1, "r1")
    assert gate.pending(2) is None
    clock.t += 11
    assert gate.pending(1) is None
    assert gate.verify(1, "pw").status == approvals.NO_PENDING


def test_drop_and_clear():
    gate = ApprovalGate("pw")
    gate.begin(1, "r1"); gate.begin(1, "r2")
    gate.drop("r1")
    assert gate.pending(1).request_id == "r2"
    gate.clear(1)
    assert gate.pending(1) is None


# ------------------------------------------------------- handlers end to end

class Cfg:
    allowed_user_ids = frozenset({OWNER})
    max_file_mb = 20
    inbox_dir = "/tmp"


class Recorder:
    def __init__(self, resolved=True):
        self.events, self.resolved = [], resolved
    async def dispatch(self, name, ev):
        self.events.append((name, dict(ev)))
        if name == "telegram.confirmation":
            ev["resolved"] = self.resolved
    def names(self):
        return [n for n, _ in self.events]


@pytest.fixture
def chat(monkeypatch):
    calls = {"deleted": [], "answers": [], "edits": []}

    async def delete(self, *a, **k): calls["deleted"].append(self.text); return True
    async def answer(self, text, *a, **k): calls["answers"].append(text)
    async def edit(self, text=None, chat_id=None, message_id=None, **k): calls["edits"].append((message_id, text))

    monkeypatch.setattr(Message, "delete", delete)
    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr(Bot, "edit_message_text", edit)

    async def feed(rec, gate, text=None, callback=None, user_id=OWNER):
        dp = Dispatcher()
        dp.include_router(create_router(rec, Cfg(), gate))
        bot = Bot(token=TOKEN)
        try:
            user = User(id=user_id, is_bot=False, first_name="T")
            msg = Message(message_id=5, date=datetime.datetime.now(),
                          chat=Chat(id=OWNER, type="private"), from_user=user, text=text)
            if callback is not None:
                cb = CallbackQuery(id="1", from_user=user, chat_instance="x", data=callback, message=msg)
                async def cb_answer(self, *a, **k): calls["answers"].append(("cb", a, k)); return True
                monkeypatch.setattr(CallbackQuery, "answer", cb_answer)
                await dp.feed_update(bot, Update(update_id=1, callback_query=cb))
            else:
                await dp.feed_update(bot, Update(update_id=1, message=msg))
        finally:
            await bot.session.close()
    return calls, feed


async def test_password_approves_and_never_reaches_the_model(chat):
    calls, feed = chat
    gate, rec = ApprovalGate("open sesame"), Recorder()
    gate.begin(OWNER, "r1"); gate.attach_prompt("r1", 99, "prompt")
    await feed(rec, gate, text="open sesame")
    assert rec.names() == ["telegram.confirmation"]          # no telegram.message!
    assert rec.events[0][1]["request_id"] == "r1" and rec.events[0][1]["confirmed"] is True
    assert calls["deleted"] == ["open sesame"]                # removed from the chat
    assert calls["edits"] and "Approved" in calls["edits"][0][1]
    assert gate.pending(OWNER) is None


async def test_wrong_password_then_lockout_denies(chat):
    calls, feed = chat
    gate, rec = ApprovalGate("right", max_attempts=2), Recorder()
    gate.begin(OWNER, "r1")
    await feed(rec, gate, text="nope")
    assert rec.events == [] and any("Wrong password" in a for a in calls["answers"] if isinstance(a, str))
    await feed(rec, gate, text="nope again")
    assert rec.names() == ["telegram.confirmation"] and rec.events[0][1]["confirmed"] is False
    assert any("locked" in a for a in calls["answers"] if isinstance(a, str))
    assert calls["deleted"] == ["nope", "nope again"]         # even wrong attempts are wiped


async def test_text_is_a_normal_message_when_nothing_is_pending(chat):
    _, feed = chat
    gate, rec = ApprovalGate("pw"), Recorder()
    await feed(rec, gate, text="what's the weather?")
    assert rec.names() == ["telegram.message"]


async def test_approve_button_is_refused_when_a_password_is_set(chat):
    calls, feed = chat
    gate, rec = ApprovalGate("pw"), Recorder()
    gate.begin(OWNER, "r1")
    await feed(rec, gate, callback="tc:y:r1")
    assert rec.events == [] and gate.pending(OWNER) is not None
    await feed(rec, gate, callback="tc:n:r1")                 # Deny still works
    assert rec.names() == ["telegram.confirmation"] and rec.events[0][1]["confirmed"] is False
    assert gate.pending(OWNER) is None


async def test_buttons_still_work_without_a_password(chat):
    _, feed = chat
    rec = Recorder()
    await feed(rec, ApprovalGate(""), callback="tc:y:r9")
    assert rec.events[0][1]["confirmed"] is True


async def test_strangers_cannot_answer_a_prompt(chat):
    _, feed = chat
    gate, rec = ApprovalGate("pw"), Recorder()
    gate.begin(OWNER, "r1")
    await feed(rec, gate, text="pw", user_id=999)
    assert rec.events == [] and gate.pending(OWNER) is not None


# ------------------------------------------------------------------- sender

class FakeBot:
    def __init__(self, photo_fails=False):
        self.calls, self.photo_fails = [], photo_fails
    async def send_message(self, chat_id, text, reply_markup=None, **k):
        self.calls.append(("message", text, reply_markup))
        return type("M", (), {"message_id": 42})()
    async def send_chat_action(self, *a, **k): pass
    async def send_photo(self, chat_id, photo=None, **k):
        if self.photo_fails:
            raise TelegramBadRequest(method=SendPhoto(chat_id=1, photo="x"), message="not a photo")
        self.calls.append(("photo", k))
    async def send_document(self, chat_id, document=None, **k): self.calls.append(("document", k))
    async def send_audio(self, chat_id, audio=None, **k): self.calls.append(("audio", k))
    async def send_video(self, chat_id, video=None, **k): self.calls.append(("video", k))


async def test_password_prompt_has_only_a_deny_button():
    gate, bot = ApprovalGate("pw"), FakeBot()
    await TelegramSender(bot, gate).send_confirmation(OWNER, "r1", "run_cmd", {"command": "ls"})
    _, text, markup = bot.calls[0]
    buttons = [b for row in markup.inline_keyboard for b in row]
    assert [b.callback_data for b in buttons] == ["tc:n:r1"]
    assert "password" in text and gate.pending(OWNER).message_id == 42


async def test_locked_chat_denies_without_asking():
    gate, bot = ApprovalGate("pw", max_attempts=1), FakeBot()
    gate.begin(OWNER, "r0"); gate.verify(OWNER, "bad")
    with pytest.raises(ApprovalsLocked):
        await TelegramSender(bot, gate).send_confirmation(OWNER, "r1", "run_cmd", {})
    assert "locked" in bot.calls[0][1]


async def test_buttons_without_password_have_approve_and_deny():
    bot = FakeBot()
    await TelegramSender(bot, ApprovalGate("")).send_confirmation(OWNER, "r1", "run_cmd", {})
    buttons = [b.callback_data for row in bot.calls[0][2].inline_keyboard for b in row]
    assert buttons == ["tc:y:r1", "tc:n:r1"]


@pytest.fixture
def files(tmp_path):
    def make(name, size):
        p = tmp_path / name
        p.write_bytes(b"x" * size)
        return str(p)
    return make


async def test_send_file_as_document_and_native_types(files):
    bot = FakeBot()
    s = TelegramSender(bot)
    assert await s.send_file(1, files("a.pdf", 100), "cap") == "document"
    assert await s.send_file(1, files("a.mp3", 100), "", "audio") == "audio"
    assert await s.send_file(1, files("a.mp4", 100), "", "video") == "video"
    assert [c[0] for c in bot.calls] == ["document", "audio", "video"]
    assert bot.calls[0][1]["caption"] == "cap"


async def test_photo_falls_back_to_document(files):
    bot = FakeBot(photo_fails=True)
    assert await TelegramSender(bot).send_file(1, files("x.png", 50), "", "photo") == "document"
    assert [c[0] for c in bot.calls] == ["document"]
    bot = FakeBot()
    assert await TelegramSender(bot).send_file(1, files("big.png", 11 * 1024 * 1024), "", "photo") == "document"


async def test_send_file_limits_and_long_caption(files):
    s = TelegramSender(FakeBot())
    with pytest.raises(ValueError, match="empty"):
        await s.send_file(1, files("e.txt", 0))
    with pytest.raises(ValueError, match="at most"):
        await s.send_file(1, files("b.bin", 3 * 1024 * 1024), max_mb=2)
    with pytest.raises(FileNotFoundError):
        await s.send_file(1, "/nonexistent/file.bin")
    bot = FakeBot()
    await TelegramSender(bot).send_file(1, files("c.txt", 10), "y" * 2000)
    assert bot.calls[0][1]["caption"] is None and bot.calls[1][0] == "message"   # long caption sent as text
