"""Everything that goes OUT to Telegram: chunking, typing indicator, approval buttons."""

import asyncio
import json
import os

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import BufferedInputFile, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup

# Telegram rejects messages over 4096 characters; stay a little under.
CHUNK = 4000

# callback_data format: "tc:<y|n>:<request_id>"  (uuid4 -> well under the 64 byte limit)
CONFIRM_PREFIX = "tc"

# Bot API limits for files WE upload.
PHOTO_MAX_BYTES = 10 * 1024 * 1024
UPLOAD_TIMEOUT = 900          # seconds; aiogram's default (60 s) is too short for big files
SEND_AS = ("document", "photo", "audio", "video")


def split_message(text: str, limit: int = CHUNK):
    """Split text into <= limit chunks, preferring paragraph/line/space breaks."""
    text = (text or "").strip()
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts


class ApprovalsLocked(PermissionError):
    """Too many wrong passwords: the request is denied without being shown."""


class TelegramSender:
    def __init__(self, bot: Bot, gate=None):
        self.bot = bot
        self.gate = gate              # ApprovalGate or None (= Approve / Deny buttons)

    async def send_text(self, chat_id: int, text: str, reply_markup=None):
        parts = split_message(text)
        for i, part in enumerate(parts):
            markup = reply_markup if i == len(parts) - 1 else None
            for attempt in range(2):
                try:
                    await self.bot.send_message(chat_id, part, reply_markup=markup)
                    break
                except TelegramRetryAfter as exc:
                    await asyncio.sleep(exc.retry_after)
                except TelegramAPIError as exc:
                    print(f"[Telegram] send_message failed: {exc}")
                    break

    async def typing(self, chat_id: int, voice: bool = False):
        try:
            await self.bot.send_chat_action(
                chat_id, ChatAction.RECORD_VOICE if voice else ChatAction.TYPING
            )
        except TelegramAPIError:
            pass

    async def send_voice(self, chat_id: int, data: bytes, filename: str, duration: int,
                         as_voice: bool = True, caption: str = ""):
        """Send an audio reply.  Raises on failure so the caller can fall back to text."""
        file = BufferedInputFile(data, filename=filename)
        caption = caption if caption and len(caption) <= 1024 else None
        if as_voice:
            await self.bot.send_voice(chat_id, voice=file, duration=duration, caption=caption)
        else:
            await self.bot.send_document(chat_id, document=file, caption=caption)

    async def send_confirmation(self, chat_id: int, request_id: str, tool: str, args: dict):
        try:
            shown = json.dumps(args, ensure_ascii=False, indent=2, default=str)
        except Exception:
            shown = str(args)
        if len(shown) > 1500:
            shown = shown[:1500] + "\n... (truncated)"

        gate = self.gate
        if gate is not None and gate.enabled:
            await self._send_password_prompt(gate, chat_id, request_id, tool, shown)
            return

        markup = InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(text="✅ Approve", callback_data=f"{CONFIRM_PREFIX}:y:{request_id}"),
                InlineKeyboardButton(text="⛔ Deny", callback_data=f"{CONFIRM_PREFIX}:n:{request_id}"),
            ]]
        )
        # Raise on failure (unlike send_text): if the question could not be
        # shown, the tool must NOT run.
        await self.bot.send_message(
            chat_id,
            f"🔐 Scarlett wants to use: {tool}\n\n{shown}\n\nApprove?",
            reply_markup=markup,
        )

    async def _send_password_prompt(self, gate, chat_id, request_id, tool, shown):
        """Approval by password: only a Deny button, the owner types the password."""
        if not gate.begin(chat_id, request_id):
            minutes = int(gate.locked_for(chat_id) // 60) + 1
            await self.send_text(
                chat_id,
                f"🔒 Approvals are locked for about {minutes} more min after too many wrong "
                f"passwords. '{tool}' was denied.",
            )
            raise ApprovalsLocked("approvals are locked")

        text = (
            f"🔐 Scarlett wants to use: {tool}\n\n{shown}\n\n"
            "Type the password to approve, or press Deny.\n"
            "Whatever you type next is treated as the password and deleted."
        )
        markup = InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(text="⛔ Deny", callback_data=f"{CONFIRM_PREFIX}:n:{request_id}"),
            ]]
        )
        try:
            message = await self.bot.send_message(chat_id, text, reply_markup=markup)
        except Exception:
            gate.drop(request_id)        # could not even ask: the tool must not run
            raise
        gate.attach_prompt(request_id, message.message_id, text)

    # ------------------------------------------------------------ files out

    async def send_file(self, chat_id: int, path: str, caption: str = "",
                        send_as: str = "document", max_mb: float = 50.0) -> str:
        """Upload a file from the laptop.  Returns how it was sent
        ('document', 'photo', 'audio' or 'video').  Raises on failure."""
        size = os.path.getsize(path)           # FileNotFoundError / PermissionError surface here
        if size == 0:
            raise ValueError("the file is empty (Telegram rejects empty files)")
        if size > max_mb * 1024 * 1024:
            raise ValueError(
                f"the file is {size / 1048576:.1f} MB; Telegram bots can upload at most {max_mb:g} MB"
            )

        send_as = (send_as or "document").lower()
        if send_as not in SEND_AS:
            send_as = "document"
        if send_as == "photo" and size > PHOTO_MAX_BYTES:
            send_as = "document"               # Telegram refuses photos over 10 MB

        caption = (caption or "").strip()
        inline_caption = caption if 0 < len(caption) <= 1024 else None
        file = FSInputFile(path, filename=os.path.basename(path))

        try:
            await self.bot.send_chat_action(chat_id, ChatAction.UPLOAD_DOCUMENT)
        except TelegramAPIError:
            pass

        async def call(method, **kwargs):
            for attempt in range(2):
                try:
                    return await method(chat_id, request_timeout=UPLOAD_TIMEOUT,
                                        caption=inline_caption, **kwargs)
                except TelegramRetryAfter as exc:
                    if attempt == 1:
                        raise
                    await asyncio.sleep(exc.retry_after)

        sent_as = "document"
        if send_as == "photo":
            attempt = lambda: call(self.bot.send_photo, photo=file)
        elif send_as == "audio":
            attempt = lambda: call(self.bot.send_audio, audio=file)
        elif send_as == "video":
            attempt = lambda: call(self.bot.send_video, video=file, supports_streaming=True)
        else:
            attempt = None

        if attempt is not None:
            try:
                await attempt()
                sent_as = send_as
            except TelegramBadRequest as exc:
                # e.g. not a real photo / unsupported audio codec: keep the
                # original bytes and send it as a plain file instead.
                print(f"[Telegram] Could not send {os.path.basename(path)} as {send_as} ({exc}); sending as a document.")
                attempt = None
        if attempt is None and sent_as == "document":
            await call(self.bot.send_document, document=file)

        if caption and inline_caption is None:
            await self.send_text(chat_id, caption)
        return sent_as
