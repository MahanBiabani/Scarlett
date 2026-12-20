from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from .approvals import LOCKED, OK, WRONG
from .media import FileTooLarge, save_incoming
from .sender import CONFIRM_PREFIX


def create_router(event_dispatcher, config, gate=None):
    """gate: ApprovalGate.  When it is enabled (a password is configured),
    tool approvals are answered by typing the password instead of a button."""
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
        if gate is not None:
            gate.clear(message.chat.id)
        await event_dispatcher.dispatch("telegram.stop", {"chat_id": message.chat.id})

    def base_event(message: Message) -> dict:
        return {
            "message_id": message.message_id,
            "user_id": message.from_user.id,
            "username": message.from_user.username,
            "first_name": message.from_user.first_name,
            "chat_id": message.chat.id,
        }

    async def finish_prompt(message: Message, entry, note: str):
        """Strip the Deny button from the approval prompt and append the outcome."""
        if entry is None or entry.message_id is None:
            return
        try:
            await message.bot.edit_message_text(
                text=f"{entry.text}\n\n{note}",
                chat_id=message.chat.id,
                message_id=entry.message_id,
                reply_markup=None,
            )
        except Exception:
            pass

    async def resolve(request_id: str, confirmed: bool, user_id: int) -> bool:
        event = {"request_id": request_id, "confirmed": confirmed, "user_id": user_id, "resolved": False}
        await event_dispatcher.dispatch("telegram.confirmation", event)
        return bool(event["resolved"])

    async def password_attempt(message: Message):
        """The owner's next message answers a pending approval.  It is deleted
        and checked here - it never becomes a "telegram.message", so it is
        never sent to Gemini, logged, or seen by the memory plugin."""
        try:
            await message.delete()
        except Exception as exc:
            print(f"[Telegram] Could not delete the password message: {exc}")

        verdict = gate.verify(message.chat.id, message.text or "")
        uid = message.from_user.id

        if verdict.status == OK:
            resolved = await resolve(verdict.target.request_id, True, uid)
            await finish_prompt(
                message, verdict.target,
                "✅ Approved" if resolved else "⌛ Too late - this request is no longer pending",
            )
            if not resolved:
                await message.answer("⌛ Too late - that request is no longer pending.")
        elif verdict.status == WRONG:
            await message.answer(
                f"❌ Wrong password ({verdict.attempts_left} attempt(s) left). "
                "Type it again or press Deny."
            )
        elif verdict.status == LOCKED:
            for entry in verdict.dropped:
                await resolve(entry.request_id, False, uid)
                await finish_prompt(message, entry, "⛔ Denied (too many wrong passwords)")
            minutes = int(gate.locked_for(message.chat.id) // 60) + 1
            print(f"[Telegram] Approvals locked after too many wrong passwords (user_id={uid}).")
            await message.answer(
                f"🔒 Too many wrong passwords. The request was denied and approvals are "
                f"locked for about {minutes} min."
            )

    @router.message(F.text)
    async def text_handler(message: Message):
        if not is_allowed(message.from_user):
            reject(message.from_user, "message")
            return

        if gate is not None and gate.enabled and gate.pending(message.chat.id) is not None:
            await password_attempt(message)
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

        if choice == "y" and gate is not None and gate.enabled:
            # With a password configured an Approve button must never work.
            await callback.answer("A password is required to approve.", show_alert=True)
            return
        if gate is not None:
            gate.drop(request_id)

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
