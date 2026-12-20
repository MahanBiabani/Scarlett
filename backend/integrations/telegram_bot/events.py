"""
Glue between the Telegram handlers and Scarlett's AudioLoop.

Flow:  Telegram -> handlers.py -> "telegram.message" event -> here
       -> audio_loop.router.submit(...)  (reply comes back as Telegram text)
"""

from core.reply_router import TurnOrigin


def register_telegram_events(
    event_dispatcher,
    get_audio_loop,
    get_telegram_bot,
    start_audio_loop=None,
):
    """
    get_audio_loop():     the running AudioLoop or None
    get_telegram_bot():   the TelegramBot instance (for sender + config)
    start_audio_loop():   optional coroutine function -> (ok, reason); starts
                          the voice session without the desktop UI
    """

    def _sender():
        bot = get_telegram_bot()
        return bot.sender if bot is not None else None

    def _make_origin(sender, chat_id: int) -> TurnOrigin:
        async def send_text(text: str):
            await sender.send_text(chat_id, text)

        async def typing():
            await sender.typing(chat_id)

        async def ask_confirmation(request_id: str, tool: str, args: dict):
            await sender.send_confirmation(chat_id, request_id, tool, args)

        return TurnOrigin(
            channel="telegram",
            send_text=send_text,
            typing=typing,
            ask_confirmation=ask_confirmation,
        )

    async def handle_telegram_message(event: dict):
        sender = _sender()
        if sender is None:
            print("[Telegram] No bot available to answer with. Message ignored.")
            return

        chat_id = event["chat_id"]
        origin = _make_origin(sender, chat_id)
        audio_loop = get_audio_loop()

        if audio_loop is None:
            bot = get_telegram_bot()
            if bot.config.auto_start and start_audio_loop is not None:
                await sender.typing(chat_id)
                ok, reason = await start_audio_loop()
                audio_loop = get_audio_loop()
                if not ok or audio_loop is None:
                    await origin.send_text(
                        f"⚠️ Scarlett is offline and could not be started: {reason or 'unknown error'}"
                    )
                    return
            else:
                await origin.send_text(
                    "⚠️ Scarlett is offline. Start her from the app on the laptop first."
                )
                return

        accepted = audio_loop.router.submit(
            origin,
            event["text"],
            event.get("first_name") or event.get("username") or "",
        )
        if not accepted:
            await origin.send_text(
                "⚠️ Too many messages are queued (or Scarlett is shutting down). "
                "Try again in a moment."
            )
            return

        print(
            f"[Telegram] Message from user {event.get('user_id')} queued for Scarlett."
        )

    async def handle_telegram_status(event: dict):
        sender = _sender()
        if sender is None:
            return
        audio_loop = get_audio_loop()
        if audio_loop is None:
            text = "🔴 Scarlett is offline."
            if get_telegram_bot().config.auto_start and start_audio_loop is not None:
                text += " Send any message and I'll try to start her."
        else:
            st = audio_loop.router.status()
            conn = "connected" if audio_loop.session is not None else "connecting..."
            text = (
                f"🟢 Scarlett is running (Gemini session: {conn}).\n"
                f"Busy: {'yes' if st['busy'] else 'no'} · queued messages: {st['queued']}"
            )
        await sender.send_text(event["chat_id"], text)

    async def handle_telegram_confirmation(event: dict):
        audio_loop = get_audio_loop()
        event["resolved"] = bool(
            audio_loop
            and audio_loop.resolve_tool_confirmation(
                event["request_id"], event["confirmed"]
            )
        )

    event_dispatcher.register("telegram.message", handle_telegram_message)
    event_dispatcher.register("telegram.status", handle_telegram_status)
    event_dispatcher.register("telegram.confirmation", handle_telegram_confirmation)

    return handle_telegram_message
