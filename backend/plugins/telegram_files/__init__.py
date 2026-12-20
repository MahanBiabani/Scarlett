"""
Telegram files plugin - lets Scarlett send a file from the laptop to the
owner's Telegram chat.

The path is validated FIRST and only then is the owner asked to approve, so a
mistyped or refused path never costs them a password.  The approval prompt
shows the real (symlink-resolved) path and the size.
"""

import asyncio
import os
from pathlib import Path
from typing import Optional, Tuple

from google.genai import types

from core.reply_router import CURRENT_ORIGIN
from integrations.telegram_bot import events as telegram_events
from plugins.base import tool

SEND_AS = ["document", "photo", "audio", "video"]

_SENSITIVE_NAMES = {
    ".netrc", ".pgpass", "token.json", "credentials.json", "client_secret.json",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "authorized_keys",
    "login data", "cookies", "key4.db", "logins.json",
}
_SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".kdbx"}
_SENSITIVE_DIRS = {".ssh", ".gnupg", ".aws", ".kube"}
_ENV_SAFE = {".env.example", ".env.sample", ".env.template"}


def sensitive_reason(path: Path) -> Optional[str]:
    """Why this file should not leave the machine, or None."""
    name = path.name.lower()
    if name == ".env" or (name.startswith(".env.") and name not in _ENV_SAFE):
        return "an environment file that holds secrets"
    if name in _SENSITIVE_NAMES or path.suffix.lower() in _SENSITIVE_SUFFIXES:
        return "a file that normally holds keys, tokens or passwords"
    if any(part.lower() in _SENSITIVE_DIRS for part in path.parts):
        return "inside a folder of private keys or credentials"
    return None


def resolve_path(raw) -> Tuple[Optional[Path], str]:
    """-> (resolved path, "") or (None, reason the model can act on)."""
    raw = (raw or "").strip().strip('"').strip("'")
    if not raw:
        return None, "The path is empty."
    path = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not path.is_absolute():
        return None, (
            f"'{raw}' is not an absolute path. Find the file's full path first "
            "(run_cmd with find/ls, or read_directory) and call again."
        )
    try:
        resolved = path.resolve(strict=True)     # follows symlinks, so a link into ~/.ssh is caught
    except (FileNotFoundError, NotADirectoryError):
        return None, f"'{raw}' does not exist. Do not guess paths - look for the file first."
    except OSError as exc:
        return None, f"Cannot access '{raw}': {exc}"
    if resolved.is_dir():
        return None, (
            f"'{raw}' is a folder. Only single files can be sent; zip it first with run_cmd "
            "if the owner wants the whole folder."
        )
    if not resolved.is_file():
        return None, f"'{raw}' is not a regular file."
    return resolved, ""


def _human(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


@tool(
    name="send_file_to_telegram",
    description=(
        "Sends one file from this computer to the owner on Telegram (any file type, up to 50 MB). "
        "Give the file's full absolute path; find it first if you don't know it. The owner must "
        "approve each send."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "path": {"type": "STRING", "description": "Absolute path of the file to send (or starting with ~)."},
            "caption": {"type": "STRING", "description": "Optional short text sent with the file."},
            "send_as": {
                "type": "STRING",
                "description": "How Telegram should show it. 'document' (default) keeps the original file.",
                "enum": SEND_AS,
            },
        },
        "required": ["path"],
    },
    # No requires_confirmation here on purpose: the handler asks AFTER it has
    # validated the path, so a wrong path never costs the owner a password.
)
async def send_file_to_telegram(ctx, fc):
    args = fc.args or {}
    max_mb, allow_sensitive = telegram_events.send_policy()

    path, error = resolve_path(args.get("path"))
    if path is None:
        return error

    reason = None if allow_sensitive else sensitive_reason(path)
    if reason:
        return (
            f"Refused: '{path.name}' looks like {reason}. It will not be sent "
            "(the owner can allow this with TELEGRAM_SEND_ALLOW_SENSITIVE=1)."
        )

    try:
        size = path.stat().st_size
    except OSError as exc:
        return f"Cannot read '{path}': {exc}"
    if size == 0:
        return f"'{path.name}' is empty; Telegram does not accept empty files."
    if size > max_mb * 1024 * 1024:
        return (
            f"'{path.name}' is {_human(size)}, over the {max_mb:g} MB Telegram limit. "
            "Split or compress it first (for example with run_cmd), then send the parts."
        )

    caption = str(args.get("caption") or "").strip()
    send_as = str(args.get("send_as") or "document").lower()
    if send_as not in SEND_AS:
        send_as = "document"

    origin = CURRENT_ORIGIN.get()
    if origin is not None and origin.send_file is not None:
        deliver = origin.send_file
    else:
        deliver = telegram_events.owner_send_file
    if deliver is None:
        return "Telegram is not connected, so the file cannot be sent."

    dispatcher = getattr(ctx, "tool_dispatcher", None)
    if dispatcher is None:
        return "Cannot ask for approval right now, so nothing was sent."
    approved = await dispatcher.confirm(
        fc.name,
        {"file": str(path), "size": _human(size), "send_as": send_as, "caption": caption},
    )
    if not approved:
        return "User denied the request to use this tool (or did not answer in time). Do not retry it."

    # Large uploads take a while: do it in the background and report when done
    # (the same pattern run_cmd uses), so the voice session is not blocked.
    session_ref = ctx.session
    fc_id, fc_name = fc.id, fc.name

    async def _upload():
        try:
            how = await deliver(str(path), caption, send_as)
            result = f"Sent '{path.name}' ({_human(size)}) to the owner on Telegram"
            if how and how != send_as:
                result += f" (as a {how}; Telegram would not take it as a {send_as})"
            result += "."
        except Exception as exc:
            print(f"[TOOL] send_file_to_telegram failed: {exc}")
            result = f"Could not send '{path.name}' to Telegram: {exc}"
        try:
            await session_ref.send_tool_response(
                function_responses=[types.FunctionResponse(id=fc_id, name=fc_name, response={"result": result})]
            )
        except Exception as exc:
            print(f"[TOOL] send_file_to_telegram response failed: {exc}")

    asyncio.create_task(_upload())
    return None
