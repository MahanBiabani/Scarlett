import os
from dataclasses import dataclass, field
from typing import FrozenSet

from dotenv import load_dotenv

load_dotenv()


def _parse_ids(raw: str) -> FrozenSet[int]:
    ids = set()
    for part in (raw or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            print(f"[Telegram] Ignoring invalid id in TELEGRAM_ALLOWED_USER_IDS: {part!r}")
    return frozenset(ids)


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class TelegramConfig:
    token: str
    # Numeric Telegram user ids that may talk to Scarlett.  Everyone else is
    # ignored silently.  Empty set = nobody is allowed (fail closed).
    allowed_user_ids: FrozenSet[int] = field(default_factory=frozenset)
    # Start the voice session headlessly if a message arrives while it's off.
    auto_start: bool = True
    # When Telegram starts the session headlessly, also stream the laptop
    # microphone to Gemini?  Off by default: nobody may be at the laptop, and
    # Telegram voice notes do not use the microphone anyway.
    auto_start_mic: bool = False
    # Where files / voice notes sent from Telegram are saved on the laptop.
    inbox_dir: str = ""
    # Telegram's Bot API cannot download files bigger than 20 MB.
    max_file_mb: float = 20.0
    # Also attach the text of a voice reply as its caption.
    voice_caption: bool = False

    @classmethod
    def from_env(cls):
        token = os.getenv("TELEGRAM_BOT_TOKEN")

        if not token:
            raise RuntimeError(
                "TELEGRAM_BOT_TOKEN is not set in environment variables."
            )

        return cls(
            token=token,
            allowed_user_ids=_parse_ids(os.getenv("TELEGRAM_ALLOWED_USER_IDS", "")),
            auto_start=_flag("TELEGRAM_AUTO_START", True),
            auto_start_mic=_flag("TELEGRAM_AUTO_START_MIC", False),
            inbox_dir=os.getenv("TELEGRAM_INBOX_DIR")
            or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "telegram_inbox"),
            max_file_mb=min(20.0, float(os.getenv("TELEGRAM_MAX_FILE_MB", "20") or 20)),
            voice_caption=_flag("TELEGRAM_VOICE_CAPTION", False),
        )
