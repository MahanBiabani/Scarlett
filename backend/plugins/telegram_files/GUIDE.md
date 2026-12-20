# Telegram files plugin

Tool: `send_file_to_telegram(path, caption?, send_as?)` - sends ONE file from this computer to the
owner's Telegram chat.

- `path` must be an absolute path (or start with `~`). Never guess it: find the real path first
  (for example with `run_cmd` and `find` / `ls`, or `read_directory`), and ask the owner if several
  files match.
- Any file type works. `send_as` is "document" by default, which keeps the original bytes. Use
  "photo", "audio" or "video" only when the owner asks for a preview/player; if Telegram refuses
  that form the file is sent as a document instead.
- Limit: 50 MB per file. For a folder, or something bigger, make a zip (and split it if needed)
  with `run_cmd` first, then send the zip.
- The owner has to approve every send (on Telegram that means typing their password). If it was
  denied or timed out, say so and do not retry.
- Files that normally hold secrets (.env, SSH/GPG keys, token files, ...) are refused.
- The result arrives a moment after the call (large uploads take time); tell the owner the
  outcome when it does.
