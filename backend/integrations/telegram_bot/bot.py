
import asyncio

from aiogram import Bot, Dispatcher

from .approvals import ApprovalGate
from .config import TelegramConfig
from .handlers import create_router
from .sender import TelegramSender


class TelegramBot:
    def __init__(self, event_dispatcher):
        self.config = TelegramConfig.from_env()

        self.bot = Bot(token=self.config.token)
        self.gate = ApprovalGate(
            self.config.approval_password,
            max_attempts=self.config.approval_max_attempts,
            lockout_seconds=self.config.approval_lockout_seconds,
            ttl=self.config.approval_ttl,
        )
        self.sender = TelegramSender(self.bot, self.gate)
        self.dispatcher = Dispatcher()

        self.dispatcher.include_router(
            create_router(event_dispatcher, self.config, self.gate)
        )

        self._polling_task = None

    async def start(self):
        if self._polling_task is not None:
            raise RuntimeError("Telegram bot is already started.")

        if not self.config.allowed_user_ids:
            print(
                "[Telegram] WARNING: TELEGRAM_ALLOWED_USER_IDS is empty, so every "
                "message will be ignored. Message the bot once, read your user_id "
                "from the 'Blocked ...' log line and put it in .env."
            )

        if self.gate.enabled:
            print("[Telegram] Tool approvals need the password from TELEGRAM_APPROVAL_PASSWORD.")
            if len(self.config.approval_password) < 8:
                print("[Telegram] WARNING: the approval password is shorter than 8 characters.")
        else:
            print("[Telegram] Tool approvals use Approve/Deny buttons "
                  "(set TELEGRAM_APPROVAL_PASSWORD to require a password).")

        self._polling_task = asyncio.create_task(
            self.dispatcher.start_polling(
                self.bot,
                handle_signals=False,
                close_bot_session=False,
            )
        )

        print("[Telegram] Bot polling started.")

    async def stop(self):
        if self._polling_task is None:
            return

        if not self._polling_task.done():
            await self.dispatcher.stop_polling()

        try:
            await self._polling_task
        finally:
            await self.bot.session.close()
            self._polling_task = None

        print("[Telegram] Bot polling stopped.")
