"""Everything that goes OUT to Telegram: chunking, typing indicator, approval buttons."""

import asyncio
import json

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

# Telegram rejects messages over 4096 characters; stay a little under.
CHUNK = 4000

# callback_data format: "tc:<y|n>:<request_id>"  (uuid4 -> well under the 64 byte limit)
CONFIRM_PREFIX = "tc"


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


class TelegramSender:
    def __init__(self, bot: Bot):
        self.bot = bot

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
