
import asyncio

from aiogram import Bot, Dispatcher

from .config import TelegramConfig
from .handlers import create_router
from .sender import TelegramSender


class TelegramBot:
    def __init__(self, event_dispatcher):
        self.config = TelegramConfig.from_env()

        self.bot = Bot(token=self.config.token)
        self.sender = TelegramSender(self.bot)
        self.dispatcher = Dispatcher()

        self.dispatcher.include_router(
            create_router(event_dispatcher, self.config)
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
