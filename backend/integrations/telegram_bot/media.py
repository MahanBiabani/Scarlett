"""Download what the owner sends (voice notes, photos, documents) to the laptop."""

import asyncio
import io
import os
import re
import time
from typing import Optional

TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".log",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".xml", ".sql", ".sh", ".bat", ".ps1",
    ".c", ".h", ".cpp", ".hpp", ".java", ".rs", ".go", ".rb", ".php", ".gcode", ".scad",
}
INLINE_MAX_BYTES = 100 * 1024       # larger text files are only saved, not pasted into the prompt
INLINE_MAX_CHARS = 20000


class FileTooLarge(Exception):
    pass


def safe_filename(name: str, fallback: str) -> str:
    name = os.path.basename((name or "").replace("\\", "/")) or fallback
    name = re.sub(r"[^\w.\- ()]+", "_", name, flags=re.UNICODE).strip(" .") or fallback
    return name[:120]


def _extract_text(path: str, name: str, mime: str, size: int) -> Optional[str]:
    ext = os.path.splitext(name)[1].lower()
    try:
        if ext == ".pdf" or mime == "application/pdf":
            try:
                from pypdf import PdfReader  # optional
            except ImportError:
                return None
            reader = PdfReader(path)
            text = "\n".join((page.extract_text() or "") for page in reader.pages[:30])
            return text[:INLINE_MAX_CHARS] or None
        if (mime.startswith("text/") or ext in TEXT_EXTENSIONS) and size <= INLINE_MAX_BYTES:
            with open(path, "rb") as fh:
                return fh.read().decode("utf-8", errors="replace")[:INLINE_MAX_CHARS]
    except Exception as exc:
        print(f"[Telegram] Could not read text of {name}: {exc}")
    return None


async def save_incoming(bot, message, config) -> Optional[dict]:
    """Download the voice note / photo / document of `message`.

    Returns a dict with kind (voice|photo|file), path, name, mime, size, caption,
    text (inline text for small text-like files).  None if there is no media."""
    if message.voice:
        obj, kind, name, mime = message.voice, "voice", f"voice_{message.message_id}.ogg", message.voice.mime_type or "audio/ogg"
    elif message.photo:
        obj, kind, name, mime = message.photo[-1], "photo", f"photo_{message.message_id}.jpg", "image/jpeg"
    elif message.document:
        d = message.document
        obj, kind = d, "file"
        name, mime = safe_filename(d.file_name, f"file_{message.message_id}"), d.mime_type or "application/octet-stream"
    else:
        return None

    max_bytes = int(config.max_file_mb * 1024 * 1024)
    if obj.file_size and obj.file_size > max_bytes:
        raise FileTooLarge(f"{obj.file_size / 1048576:.1f} MB > {config.max_file_mb:g} MB")

    buf = io.BytesIO()
    await bot.download(obj, destination=buf)
    data = buf.getvalue()
    if len(data) > max_bytes:
        raise FileTooLarge(f"{len(data) / 1048576:.1f} MB")

    day = time.strftime("%Y%m%d")
    folder = os.path.abspath(os.path.join(config.inbox_dir, day))
    stamp = time.strftime("%H%M%S")
    path = os.path.join(folder, f"{stamp}_{safe_filename(name, 'file')}")

    def _write():
        os.makedirs(folder, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)

    await asyncio.to_thread(_write)

    result = {
        "kind": kind, "path": path, "name": name, "mime": mime, "size": len(data),
        "caption": message.caption or "", "data": data, "text": None,
    }
    if kind == "file":
        result["text"] = await asyncio.to_thread(_extract_text, path, name, mime, len(data))
        if mime in ("image/jpeg", "image/png"):
            result["kind"] = "photo"          # an image sent as a file: show it to the model too
    return result
