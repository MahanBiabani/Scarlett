from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from .media import FileTooLarge, save_incoming
from .sender import CONFIRM_PREFIX


def create_router(event_dispatcher, config):
    router = Router()

    # Only private chats with an allow-listed user are ever served.
    router.message.filter(F.chat.type == "private")

    def is_allowed(user) -> bool:
        return user is not None and user.id in config.allowed_user_ids

    def reject(user, what: str):
        # Silent for the sender (don't confirm the bot is wired to anything),
        # but logged so the owner can find his own id and add it to .env.
        uid = getattr(user, "id", None)
        uname = getattr(user, "username", None)
        print(f"[Telegram] Blocked {what} from unauthorised user_id={uid} (@{uname}). "
              f"Add the id to TELEGRAM_ALLOWED_USER_IDS if this is you.")

    @router.message(CommandStart())
    async def start_handler(message: Message):
        if not is_allowed(message.from_user):
            reject(message.from_user, "/start")
            return
        await message.answer(
            "Hello! Scarlett Telegram integration is online.\n"
            "Send me a message and I'll answer here (nothing is played on the laptop).\n"
            "/status shows whether Scarlett is running.\n"
            "/stop shuts her down (and turns the laptop microphone off)."
        )

    @router.message(Command("status"))
    async def status_handler(message: Message):
        if not is_allowed(message.from_user):
            reject(message.from_user, "/status")
            return
        await event_dispatcher.dispatch("telegram.status", {"chat_id": message.chat.id})

    @router.message(Command("stop"))
    async def stop_handler(message: Message):
        if not is_allowed(message.from_user):
            reject(message.from_user, "/stop")
            return
        await event_dispatcher.dispatch("telegram.stop", {"chat_id": message.chat.id})

    def base_event(message: Message) -> dict:
        return {
            "message_id": message.message_id,
            "user_id": message.from_user.id,
            "username": message.from_user.username,
            "first_name": message.from_user.first_name,
            "chat_id": message.chat.id,
        }

    @router.message(F.text)
    async def text_handler(message: Message):
        if not is_allowed(message.from_user):
            reject(message.from_user, "message")
            return

        event = base_event(message)
        event.update(kind="text", text=message.text)
        await event_dispatcher.dispatch("telegram.message", event)

    @router.message(F.voice | F.photo | F.document)
    async def media_handler(message: Message):
        if not is_allowed(message.from_user):
            reject(message.from_user, "media message")
            return

        try:
            media = await save_incoming(message.bot, message, config)
        except FileTooLarge as exc:
            await message.answer(f"⚠️ That file is too large for the Telegram Bot API ({exc}).")
            return
        except Exception as exc:
            await message.answer(f"⚠️ Could not download that file: {exc}")
            return

        event = base_event(message)
        event.update(kind=media["kind"], text=media["caption"], media=media)
        await event_dispatcher.dispatch("telegram.message", event)

    @router.message()
    async def unsupported_handler(message: Message):
        if not is_allowed(message.from_user):
            reject(message.from_user, "non-text message")
            return
        await message.answer("I can handle text, voice messages, photos and files for now.")

    @router.callback_query(F.data.startswith(f"{CONFIRM_PREFIX}:"))
    async def confirmation_handler(callback: CallbackQuery):
        if not is_allowed(callback.from_user):
            reject(callback.from_user, "approval button")
            await callback.answer()
            return

        try:
            _, choice, request_id = callback.data.split(":", 2)
        except ValueError:
            await callback.answer()
            return

        event = {
            "request_id": request_id,
            "confirmed": choice == "y",
            "user_id": callback.from_user.id,
            "resolved": False,
        }
        await event_dispatcher.dispatch("telegram.confirmation", event)

        if event["resolved"]:
            verdict = "✅ Approved" if event["confirmed"] else "⛔ Denied"
        else:
            verdict = "⌛ Too late - this request is no longer pending"

        await callback.answer(verdict)

        if isinstance(callback.message, Message):
            try:
                await callback.message.edit_text(
                    f"{callback.message.text or ''}\n\n{verdict}", reply_markup=None
                )
            except Exception:
                pass

    return router
