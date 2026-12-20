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
        )
