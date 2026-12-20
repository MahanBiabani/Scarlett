"""Path checks of the send_file_to_telegram tool."""
import os
from pathlib import Path

import pytest

from plugins.telegram_files import resolve_path, sensitive_reason


def test_relative_and_missing_paths_are_rejected(tmp_path):
    assert resolve_path("notes.txt")[0] is None
    assert "absolute" in resolve_path("notes.txt")[1]
    assert resolve_path(str(tmp_path / "nope.txt"))[0] is None
    assert resolve_path("")[0] is None


def test_directory_is_rejected_with_a_zip_hint(tmp_path):
    path, why = resolve_path(str(tmp_path))
    assert path is None and "zip" in why


def test_normal_file_resolves_and_quotes_are_stripped(tmp_path):
    f = tmp_path / "a b.pdf"
    f.write_bytes(b"1")
    assert resolve_path(f'"{f}"')[0] == f.resolve()


def test_home_is_expanded(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "x.txt").write_text("hi")
    assert resolve_path("~/x.txt")[0] == (tmp_path / "x.txt").resolve()


@pytest.mark.parametrize("path", [
    "/home/u/project/.env", "/home/u/project/.env.local", "/home/u/.ssh/config",
    "/home/u/x/id_ed25519", "/home/u/x/server.pem", "/home/u/app/token.json",
    "/home/u/.gnupg/pubring.kbx", "/home/u/db.kdbx",
])
def test_sensitive_files_are_flagged(path):
    assert sensitive_reason(Path(path))


@pytest.mark.parametrize("path", [
    "/home/u/project/.env.example", "/home/u/docs/report.pdf", "/home/u/music/song.mp3",
    "/home/u/Downloads/photo.jpg",
])
def test_ordinary_files_are_fine(path):
    assert sensitive_reason(Path(path)) is None


def test_symlink_into_ssh_is_caught(tmp_path):
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    secret = ssh / "notes.txt"
    secret.write_text("x")
    link = tmp_path / "innocent.txt"
    os.symlink(secret, link)
    resolved, _ = resolve_path(str(link))
    assert resolved == secret.resolve() and sensitive_reason(resolved)


# ------------------------------------------------ the tool handler, end to end

import asyncio
from types import SimpleNamespace

from core.reply_router import CURRENT_ORIGIN, TurnOrigin
from integrations.telegram_bot import events as telegram_events
from plugins.base import registry
from plugins.telegram_files import send_file_to_telegram


class FakeDispatcher:
    def __init__(self, answer): self.answer, self.asked = answer, []
    async def confirm(self, name, args):
        self.asked.append((name, args)); return self.answer


class FakeSession:
    def __init__(self): self.responses = []
    async def send_tool_response(self, function_responses): self.responses.append(function_responses[0].response["result"])


def make_ctx(answer=True):
    return SimpleNamespace(tool_dispatcher=FakeDispatcher(answer), session=FakeSession())


async def run_tool(ctx, **args):
    fc = SimpleNamespace(id="1", name="send_file_to_telegram", args=args)
    result = await send_file_to_telegram(ctx, fc)
    await asyncio.sleep(0.05)                       # let the background upload finish
    return result


def test_tool_is_registered_with_a_valid_schema():
    spec = registry.get("send_file_to_telegram")
    assert spec is not None and not spec.requires_confirmation      # it asks itself, after validating
    assert spec.parameters["required"] == ["path"]


async def test_telegram_turn_uploads_to_its_own_chat_after_approval(tmp_path):
    f = tmp_path / "report.pdf"; f.write_bytes(b"x" * 2048)
    sent = []
    async def deliver(path, caption, send_as): sent.append((path, caption, send_as)); return "document"
    origin = TurnOrigin(channel="telegram", send_text=None, send_file=deliver)
    ctx = make_ctx()
    token = CURRENT_ORIGIN.set(origin)
    try:
        assert await run_tool(ctx, path=str(f), caption="here") is None   # answers later
    finally:
        CURRENT_ORIGIN.reset(token)
    assert sent == [(str(f.resolve()), "here", "document")]
    assert "Sent 'report.pdf'" in ctx.session.responses[0]
    name, shown = ctx.tool_dispatcher.asked[0]
    assert shown["file"] == str(f.resolve()) and shown["size"] == "2.0 KB"


async def test_denied_request_uploads_nothing(tmp_path):
    f = tmp_path / "a.txt"; f.write_text("hi")
    sent = []
    async def deliver(*a): sent.append(a)
    token = CURRENT_ORIGIN.set(TurnOrigin(channel="telegram", send_text=None, send_file=deliver))
    try:
        result = await run_tool(make_ctx(answer=False), path=str(f))
    finally:
        CURRENT_ORIGIN.reset(token)
    assert "denied" in result and sent == []


async def test_bad_paths_never_ask_for_approval(tmp_path):
    ctx = make_ctx()
    for bad in ("relative.txt", str(tmp_path / "missing.bin"), str(tmp_path)):
        assert isinstance(await run_tool(ctx, path=bad), str)
    env = tmp_path / ".env"; env.write_text("KEY=1")
    assert "Refused" in await run_tool(ctx, path=str(env))
    assert ctx.tool_dispatcher.asked == []          # no password wasted on any of these


async def test_voice_request_falls_back_to_the_owner_chat(tmp_path, monkeypatch):
    f = tmp_path / "song.mp3"; f.write_bytes(b"x" * 10)
    sent = []
    async def owner(path, caption, send_as): sent.append(path); return "audio"
    monkeypatch.setattr(telegram_events, "owner_send_file", owner)
    ctx = make_ctx()
    await run_tool(ctx, path=str(f), send_as="audio")
    assert sent == [str(f.resolve())] and "Sent 'song.mp3'" in ctx.session.responses[0]


async def test_upload_failure_is_reported_to_the_model(tmp_path):
    f = tmp_path / "a.txt"; f.write_text("hi")
    async def deliver(*a): raise RuntimeError("network down")
    ctx = make_ctx()
    token = CURRENT_ORIGIN.set(TurnOrigin(channel="telegram", send_text=None, send_file=deliver))
    try:
        await run_tool(ctx, path=str(f))
    finally:
        CURRENT_ORIGIN.reset(token)
    assert "Could not send" in ctx.session.responses[0] and "network down" in ctx.session.responses[0]


async def test_oversized_file_is_refused_before_asking(tmp_path, monkeypatch):
    f = tmp_path / "big.bin"; f.write_bytes(b"x" * (2 * 1024 * 1024))
    monkeypatch.setattr(telegram_events, "send_policy", lambda: (1.0, False))
    ctx = make_ctx()
    assert "over the 1 MB" in await run_tool(ctx, path=str(f)) and ctx.tool_dispatcher.asked == []
